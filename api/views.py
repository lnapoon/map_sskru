import os
import hmac
import json
import threading
from pathlib import Path
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.shortcuts import render, redirect

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_FILE = BASE_DIR / 'data' / 'buildings.json'


def _get_mongo_uris():
    uris = []
    env_uri = os.getenv('MONGODB_URI', '').strip()
    if env_uri:
        uris.append(env_uri)
    if os.getenv('ENABLE_LOCAL_MONGO', 'False').lower() in ('true', '1', 'yes'):
        uris.append('mongodb://localhost:27017/')
    return uris


def sync_remote_stores_background(data):
    """Sync to MongoDB (if MONGODB_URI configured) & Local MySQL in background"""
    for uri in _get_mongo_uris():
        try:
            import pymongo
            from pymongo import ReplaceOne
            client = pymongo.MongoClient(uri, serverSelectionTimeoutMS=1500)
            db = client["sskru_map"]
            collection = db["buildings"]
            reqs = [ReplaceOne({'id': b['id']}, dict(b), upsert=True) for b in data]
            if reqs:
                collection.bulk_write(reqs, ordered=False)
        except Exception:
            pass

    # Sync to MySQL / phpMyAdmin if connected
    try:
        import pymysql
        conn = pymysql.connect(
            host=os.getenv('MYSQL_HOST', 'localhost'),
            port=int(os.getenv('MYSQL_PORT', 3306)),
            user=os.getenv('MYSQL_USER', 'root'),
            password=os.getenv('MYSQL_PASSWORD', ''),
            database=os.getenv('MYSQL_DATABASE', 'sskru_map'),
            charset='utf8mb4',
            connect_timeout=1
        )
        with conn.cursor() as cursor:
            cursor.execute("DELETE FROM buildings;")
            for b in data:
                json_str = json.dumps(b, ensure_ascii=False)
                b_id = b.get('id')
                b_code = str(b.get('code', b_id))
                b_name = b.get('name', '')
                b_name_en = b.get('nameEn', '')
                b_cat = b.get('category', 'facility')
                cy = b.get('coords', [0, 0])[0] if len(b.get('coords', [])) > 0 else 0
                cx = b.get('coords', [0, 0])[1] if len(b.get('coords', [])) > 1 else 0
                lat = b.get('realCoords', [0.0, 0.0])[0] if len(b.get('realCoords', [])) > 0 else 0.0
                lng = b.get('realCoords', [0.0, 0.0])[1] if len(b.get('realCoords', [])) > 1 else 0.0
                desc = b.get('description', '')
                phone = b.get('phone', '')

                sql = """
                INSERT INTO buildings (id, code, name, nameEn, category, coords_y, coords_x, real_lat, real_lng, description, phone, json_data)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                """
                cursor.execute(sql, (b_id, b_code, b_name, b_name_en, b_cat, cy, cx, lat, lng, desc, phone, json_str))
        conn.commit()
        conn.close()
    except Exception:
        pass


def read_buildings():
    # 1. Primary Source of Truth: data/buildings.json
    try:
        if DATA_FILE.exists():
            with open(DATA_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if data and isinstance(data, list) and len(data) > 0:
                    return data
    except Exception:
        pass

    # 2. Fallback to MongoDB (if configured)
    for uri in _get_mongo_uris():
        try:
            import pymongo
            client = pymongo.MongoClient(uri, serverSelectionTimeoutMS=1200)
            client.admin.command('ping')
            db = client["sskru_map"]
            collection = db["buildings"]
            docs = list(collection.find({}, {'_id': False}))
            if docs and len(docs) > 0:
                return docs
        except Exception:
            pass

    # 3. Fallback to MySQL / phpMyAdmin
    try:
        import pymysql
        conn = pymysql.connect(
            host=os.getenv('MYSQL_HOST', 'localhost'),
            port=int(os.getenv('MYSQL_PORT', 3306)),
            user=os.getenv('MYSQL_USER', 'root'),
            password=os.getenv('MYSQL_PASSWORD', ''),
            database=os.getenv('MYSQL_DATABASE', 'sskru_map'),
            charset='utf8mb4',
            connect_timeout=1
        )
        with conn.cursor() as cursor:
            cursor.execute("SELECT json_data FROM buildings ORDER BY id ASC;")
            rows = cursor.fetchall()
            if rows:
                result = [json.loads(row[0]) for row in rows if row[0]]
                conn.close()
                if result:
                    return result
        conn.close()
    except Exception:
        pass

    return []

def write_buildings(data):
    # 1. Write to JSON File immediately (Guarantees fast persistence)
    try:
        DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(DATA_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print("Error writing buildings file database:", e)
        return False

    # 2. Trigger asynchronous background sync to remote databases
    threading.Thread(target=sync_remote_stores_background, args=(data,), daemon=True).start()
    return True

def index_view(request):
    # Allow direct entry to the campus map without forcing login
    index_file = BASE_DIR / 'index.html'
    if index_file.exists():
        with open(index_file, 'r', encoding='utf-8') as f:
            return HttpResponse(f.read(), content_type='text/html')
    return HttpResponse("SSKRU Campus Map Django Server", content_type='text/plain')

def logout_view(request):
    """Clear all session data and redirect to student login"""
    request.session.flush()
    return redirect('/login/')

@csrf_exempt
def health_check(request):
    return JsonResponse({
        'status': 'online',
        'framework': 'Django',
        'env_port': os.getenv('PORT', '8000')
    })

@csrf_exempt
def admin_login(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'Method not allowed'}, status=405)

    from admin_panel.views import (
        check_rate_limit, record_failed_attempt, reset_failed_attempts,
        get_admin_credentials, create_admin_session
    )

    allowed, limit_msg = check_rate_limit(request, action='admin_login', max_attempts=5, lock_minutes=10)
    if not allowed:
        return JsonResponse({'success': False, 'message': limit_msg}, status=429)

    try:
        payload = json.loads(request.body.decode('utf-8'))
        user = payload.get('username', '').strip()
        pass_val = payload.get('password', '').strip()

        env_user, env_pass = get_admin_credentials()
        if not env_user or not env_pass:
            return JsonResponse({'success': False, 'message': 'ยังไม่ได้ตั้งค่าบัญชีผู้ดูแลระบบในไฟล์ .env'}, status=500)

        if hmac.compare_digest(user, env_user) and hmac.compare_digest(pass_val, env_pass):
            reset_failed_attempts(request, action='admin_login')
            token = create_admin_session()
            request.session.cycle_key()
            request.session['admin_token'] = token
            request.session['user_role'] = 'admin'
            return JsonResponse({
                'success': True,
                'message': 'เข้าสู่ระบบแอดมินสำเร็จ'
            })
        else:
            record_failed_attempt(request, action='admin_login', max_attempts=5, lock_minutes=10)
            return JsonResponse({
                'success': False,
                'message': 'ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง'
            }, status=401)
    except Exception:
        return JsonResponse({'success': False, 'message': 'รูปแบบข้อมูลไม่ถูกต้อง'}, status=400)


@csrf_exempt
def buildings_list(request):
    if request.method == 'GET':
        buildings = read_buildings()
        return JsonResponse({
            'success': True,
            'count': len(buildings),
            'data': buildings
        })

    elif request.method == 'POST':
        from admin_panel.views import validate_admin_token
        if not validate_admin_token(request):
            return JsonResponse({'success': False, 'message': 'ไม่มีสิทธิ์เข้าถึง (ต้องเข้าสู่ระบบผู้ดูแลระบบ)'}, status=401)

        try:
            new_building = json.loads(request.body.decode('utf-8'))
            if not new_building or 'name' not in new_building or 'coords' not in new_building:
                return JsonResponse({'success': False, 'message': 'กรุณาระบุข้อมูลอาคารให้ครบถ้วน'}, status=400)

            buildings = read_buildings()
            if any(b.get('id') == new_building.get('id') for b in buildings):
                return JsonResponse({'success': False, 'message': f"รหัสตึก {new_building.get('id')} ซ้ำในระบบ"}, status=400)

            buildings.append(new_building)
            if write_buildings(buildings):
                return JsonResponse({'success': True, 'message': 'บันทึกอาคารใหม่สำเร็จ', 'data': new_building}, status=201)
            else:
                return JsonResponse({'success': False, 'message': 'ไม่สามารถเขียนข้อมูลลงไฟล์ได้'}, status=500)
        except Exception:
            return JsonResponse({'success': False, 'message': 'ข้อมูลคำขอไม่ถูกต้อง'}, status=400)

    return JsonResponse({'success': False, 'message': 'Method not allowed'}, status=405)


@csrf_exempt
def building_detail(request, building_id):
    buildings = read_buildings()
    building_id = int(building_id)

    idx = next((i for i, b in enumerate(buildings) if b.get('id') == building_id), None)
    if idx is None:
        return JsonResponse({'success': False, 'message': 'ไม่พบอาคารที่ระบุ'}, status=404)

    if request.method == 'GET':
        return JsonResponse({'success': True, 'data': buildings[idx]})

    from admin_panel.views import validate_admin_token
    if not validate_admin_token(request):
        return JsonResponse({'success': False, 'message': 'ไม่มีสิทธิ์เข้าถึง (ต้องเข้าสู่ระบบผู้ดูแลระบบ)'}, status=401)

    if request.method == 'PUT':
        try:
            updated_data = json.loads(request.body.decode('utf-8'))
            buildings[idx].update(updated_data)
            buildings[idx]['id'] = building_id

            if write_buildings(buildings):
                return JsonResponse({'success': True, 'message': 'อัปเดตข้อมูลสำเร็จ', 'data': buildings[idx]})
            else:
                return JsonResponse({'success': False, 'message': 'ไม่สามารถอัปเดตไฟล์ได้'}, status=500)
        except Exception:
            return JsonResponse({'success': False, 'message': 'ข้อมูลคำขอไม่ถูกต้อง'}, status=400)

    elif request.method == 'DELETE':
        removed = buildings.pop(idx)
        if write_buildings(buildings):
            return JsonResponse({'success': True, 'message': f"ลบอาคาร {removed.get('name')} เรียบร้อยแล้ว"})
        else:
            return JsonResponse({'success': False, 'message': 'ไม่สามารถลบข้อมูลจากไฟล์ได้'}, status=500)

    return JsonResponse({'success': False, 'message': 'Method not allowed'}, status=405)
