<?php
// Config for SSKRU Map PHP Application (MySQL / phpMyAdmin Connection)
header('X-Content-Type-Options: nosniff');
header('X-Frame-Options: DENY');
header('Referrer-Policy: same-origin');

$allowed_origins = ['http://localhost', 'http://127.0.0.1', 'http://localhost:8000', 'http://127.0.0.1:8000'];
$origin = $_SERVER['HTTP_ORIGIN'] ?? '';
if ($origin && in_array($origin, $allowed_origins, true)) {
    header("Access-Control-Allow-Origin: $origin");
    header('Vary: Origin');
}
header('Access-Control-Allow-Methods: GET, POST, PUT, DELETE, OPTIONS');
header('Access-Control-Allow-Headers: Content-Type, Authorization');

if ($_SERVER['REQUEST_METHOD'] === 'OPTIONS') {
    http_response_code(200);
    exit();
}

function load_env_php() {
    static $env = null;
    if ($env !== null) return $env;
    $env = [];
    $env_file = dirname(__DIR__) . '/.env';
    if (file_exists($env_file)) {
        $lines = file($env_file, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
        foreach ($lines as $line) {
            $line = trim($line);
            if ($line === '' || $line[0] === '#' || strpos($line, '=') === false) continue;
            list($k, $v) = explode('=', $line, 2);
            $env[trim($k)] = trim($v, " \t\n\r\0\x0B\"'");
        }
    }
    return $env;
}

$env_cfg = load_env_php();
$db_host = $env_cfg['MYSQL_HOST'] ?? '127.0.0.1';
$db_port = $env_cfg['MYSQL_PORT'] ?? '3306';
$db_user = $env_cfg['MYSQL_USER'] ?? 'root';
$db_pass = $env_cfg['MYSQL_PASSWORD'] ?? '';
$db_name = $env_cfg['MYSQL_DATABASE'] ?? 'sskru_map';

$pdo = null;
try {
    $pdo = new PDO("mysql:host=$db_host;port=$db_port;charset=utf8mb4", $db_user, $db_pass, [
        PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC
    ]);
    $pdo->exec("CREATE DATABASE IF NOT EXISTS `$db_name` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;");
    $pdo->exec("USE `$db_name`;");
} catch (PDOException $e) {
    // Allow JSON fallback without exposing internal DB credentials or stack traces
    $pdo = null;
}
