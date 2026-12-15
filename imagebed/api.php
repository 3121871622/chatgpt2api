<?php
/**
 * 倾梦图床 API v2.0 —— 单入口接口（PHP 7.4+ / 8.x，无框架，无管理后台）
 *
 * 管理全部在号池系统（Vue/FastAPI）里，本端只提供 API：
 *   GET  /api.php?action=health   健康检查（免 token）
 *   POST /api.php?action=upload   上传图片（支持 file 字段 / image=base64 / 原始 body）
 *   POST /api.php?action=delete   删除图片（id 或 path）
 *   GET  /api.php?action=stats    用量统计（含按天 by_day）
 *   POST /api.php?action=cleanup  按号池下发的 max_mb / retention_hours 清理
 *   GET  /i/年/月/日/文件.png     图片静态直出（Nginx 直接返回，不经过 PHP）
 *
 * token：请求头 X-Api-Token: <token>，或参数 token / 表单 token；health 不需要。
 * 支持格式：png / jpg / gif（动图原样保存）/ webp（动图原样保存）/ bmp / avif
 * 存储路径：i/YYYY/MM/DD/<名字>.<扩展名>，例如 i/2026/12/11/tu.jpg
 */

declare(strict_types=1);

$CONFIG_FILE = __DIR__ . '/config.php';
if (!is_file($CONFIG_FILE)) {
    http_response_code(500);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode(['code' => 500, 'message' => '缺少 config.php，请复制 config.example.php 并修改', 'data' => null], JSON_UNESCAPED_UNICODE);
    exit;
}
require $CONFIG_FILE;
require __DIR__ . '/lib.php';

header('X-Content-Type-Options: nosniff');
header('Cache-Control: no-store');

if (defined('IMAGE_BED_CORS_ORIGIN')) {
    header('Access-Control-Allow-Origin: ' . (string)IMAGE_BED_CORS_ORIGIN);
    header('Access-Control-Allow-Headers: X-Api-Token, Content-Type');
    header('Access-Control-Allow-Methods: GET, POST, OPTIONS');
    if (($_SERVER['REQUEST_METHOD'] ?? '') === 'OPTIONS') {
        http_response_code(204);
        exit;
    }
}

$action = strtolower(trim((string)($_GET['action'] ?? '')));
if ($action === '' && isset($_SERVER['PATH_INFO'])) {
    $path = trim((string)$_SERVER['PATH_INFO'], '/');
    if ($path !== '') {
        $action = strtolower(explode('/', $path)[0]);
    }
}

switch ($action) {
    case 'health':
        handle_health();
        break;
    case 'upload':
        handle_upload();
        break;
    case 'delete':
        handle_delete();
        break;
    case 'stats':
        handle_stats();
        break;
    case 'cleanup':
        handle_cleanup();
        break;
    default:
        imgbed_fail('未知 action，请用 health / upload / delete / stats / cleanup', 404);
}

function handle_health(): void
{
    $root = imgbed_storage_root();
    $writable = is_dir($root) && is_writable($root);
    $gd = extension_loaded('gd');
    $formats = array_keys(imgbed_formats());
    if (defined('IMAGE_BED_MAX_BYTES')) {
        $maxBytes = (int)IMAGE_BED_MAX_BYTES;
    } else {
        $maxBytes = 32 * 1024 * 1024;
    }
    imgbed_ok([
        'ok' => $writable,
        'storage_writable' => $writable,
        'php' => PHP_VERSION,
        'formats' => array_values($formats),
        'thumb' => $gd && defined('IMAGE_BED_THUMB_ENABLED') && (bool)IMAGE_BED_THUMB_ENABLED,
        'thumb_formats' => $gd ? imgbed_thumb_formats() : [],
        'max_bytes' => $maxBytes,
        'time' => date('c'),
    ]);
}

function handle_upload(): void
{
    if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
        imgbed_fail('上传必须用 POST', 405);
    }
    if (!imgbed_token_ok()) {
        imgbed_fail('token 无效', 401);
    }

    $maxBytes = defined('IMAGE_BED_MAX_BYTES') ? (int)IMAGE_BED_MAX_BYTES : (32 * 1024 * 1024);
    $bytes = null;

    if (isset($_FILES['file']) && is_array($_FILES['file'])) {
        $f = $_FILES['file'];
        if ((int)($f['error'] ?? UPLOAD_ERR_NO_FILE) !== UPLOAD_ERR_OK) {
            imgbed_fail('上传失败，错误码 ' . (int)($f['error'] ?? -1), 400);
        }
        if ((int)($f['size'] ?? 0) > $maxBytes) {
            imgbed_fail('文件超过大小限制 ' . $maxBytes . ' 字节', 413);
        }
        $bytes = (string)@file_get_contents((string)$f['tmp_name']);
    } elseif (isset($_POST['image'])) {
        $raw = (string)$_POST['image'];
        if (($pos = strpos($raw, ';base64,')) !== false) {
            $raw = substr($raw, $pos + 8);
        }
        $decoded = base64_decode($raw, true);
        if ($decoded === false) {
            imgbed_fail('image 不是合法 base64', 400);
        }
        $bytes = $decoded;
    } else {
        $bytes = (string)file_get_contents('php://input');
    }

    if ($bytes === null || $bytes === '') {
        imgbed_fail('没有收到图片内容（用 file 字段、image=base64，或二进制 body）', 400);
    }
    if (strlen($bytes) > $maxBytes) {
        imgbed_fail('文件超过大小限制 ' . $maxBytes . ' 字节', 413);
    }

    $detected = imgbed_detect_image($bytes);
    if ($detected === null) {
        imgbed_fail('不是受支持的图片（支持 png/jpg/gif/webp/bmp/avif）', 415);
    }
    [$ext, $mime] = $detected;

    $root = imgbed_storage_root();
    $relDir = date('Y') . '/' . date('m') . '/' . date('d');
    $targetDir = $root . '/' . $relDir;
    if (!is_dir($targetDir) && !@mkdir($targetDir, 0755, true) && !is_dir($targetDir)) {
        imgbed_fail('存储目录创建失败，请检查权限：' . $targetDir, 500);
    }

    $requestedName = isset($_POST['name']) ? (string)$_POST['name'] : (isset($_GET['name']) ? (string)$_GET['name'] : '');
    $nameBase = imgbed_sanitize_name($requestedName);
    if ($nameBase === null) {
        $nameBase = bin2hex(random_bytes(16));
    }
    $file = $targetDir . '/' . $nameBase . '.' . $ext;
    if (is_file($file)) {
        // 同名冲突：追加随机后缀，绝不覆盖已有图片
        $nameBase .= '-' . bin2hex(random_bytes(3));
        $file = $targetDir . '/' . $nameBase . '.' . $ext;
    }

    if (@file_put_contents($file, $bytes, LOCK_EX) === false) {
        imgbed_fail('写入文件失败，请检查目录权限', 500);
    }
    @chmod($file, 0644);

    $dimensions = @getimagesize($file);
    $width = is_array($dimensions) ? (int)$dimensions[0] : 0;
    $height = is_array($dimensions) ? (int)$dimensions[1] : 0;
    if (($width <= 0 || $height <= 0) && $ext === 'avif') {
        [$width, $height] = imgbed_avif_dimensions($bytes);
    }
    $thumb = imgbed_make_thumb($bytes, $targetDir, $nameBase, $ext);

    $rel = '/i/' . $relDir . '/' . $nameBase . '.' . $ext;
    $base = imgbed_public_base();
    $data = [
        'id' => $nameBase,
        'url' => $base . $rel,
        'path' => $rel,
        'mime' => $mime,
        'size' => (int)filesize($file),
        'width' => $width,
        'height' => $height,
        'created_at' => date('c'),
    ];
    if ($thumb !== null) {
        $data['thumb_url'] = $base . '/i/' . $relDir . '/' . basename((string)$thumb['file']);
        $data['thumb_width'] = (int)$thumb['w'];
        $data['thumb_height'] = (int)$thumb['h'];
    }

    imgbed_ok($data);
}

function handle_delete(): void
{
    if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
        imgbed_fail('删除必须用 POST', 405);
    }
    if (!imgbed_token_ok()) {
        imgbed_fail('token 无效', 401);
    }
    // 号池删除时会同时带 id 和 path；path 更精确，优先用 path。
    $ref = (string)($_POST['path'] ?? $_POST['id'] ?? $_GET['path'] ?? $_GET['id'] ?? '');
    if ($ref === '') {
        imgbed_fail('缺少 id 或 path 参数', 400);
    }
    $result = imgbed_delete_one($ref);
    if ($result['removed'] === 0) {
        imgbed_fail('未找到该图片', 404);
    }
    imgbed_ok(['deleted' => $result['removed'], 'freed_bytes' => $result['freed']]);
}

function handle_stats(): void
{
    if (!imgbed_token_ok()) {
        imgbed_fail('token 无效', 401);
    }
    imgbed_ok(imgbed_stats());
}

/**
 * 清理：策略由号池下发（POST 表单或 query），不读本地 policy 文件。
 *   max_mb          容量上限（MB，0=不限），超过后删最旧
 *   retention_hours 保留时长（小时，0=不按时间清理）
 *   dry_run         1=只统计不删除（可选）
 */
function handle_cleanup(): void
{
    if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
        imgbed_fail('清理必须用 POST', 405);
    }
    if (!imgbed_token_ok()) {
        imgbed_fail('token 无效', 401);
    }

    $maxMbRaw = $_POST['max_mb'] ?? ($_GET['max_mb'] ?? null);
    $retentionRaw = $_POST['retention_hours'] ?? ($_GET['retention_hours'] ?? null);
    $dryRunRaw = $_POST['dry_run'] ?? ($_GET['dry_run'] ?? '0');

    if (!is_numeric((string)$maxMbRaw) && !is_numeric((string)$retentionRaw)) {
        imgbed_fail('cleanup 需要 max_mb 和/或 retention_hours 参数（数字）', 400);
    }
    $maxMb = is_numeric((string)$maxMbRaw) ? max(0.0, (float)$maxMbRaw) : 0.0;
    $retentionHours = is_numeric((string)$retentionRaw) ? max(0.0, (float)$retentionRaw) : 0.0;
    $dryRun = in_array((string)$dryRunRaw, ['1', 'true', 'yes'], true);

    if ($maxMb <= 0 && $retentionHours <= 0) {
        // 与旧 CLI 行为一致：策略全 0 时直接跳过，不扫描删除
        imgbed_ok([
            'skipped' => true,
            'reason' => 'max_mb 与 retention_hours 均为 0，未执行清理',
            'dry_run' => $dryRun,
            'max_mb' => 0,
            'retention_hours' => 0,
            'would_remove' => 0,
            'removed' => 0,
            'freed_bytes' => 0,
            'freed_mb' => 0,
            'after' => imgbed_stats(),
            'at' => date('c'),
        ]);
    }

    imgbed_ok(imgbed_cleanup(['max_mb' => $maxMb, 'retention_hours' => $retentionHours], $dryRun));
}
