<?php
/**
 * 倾梦图床 · 公共库 v2.0（API-only）
 *
 * 架构：图床不再自带管理后台，所有管理（容量/保留时长/清理调度）都由号池系统负责，
 *       通过 api.php 的 stats / cleanup 接口下发参数。本库不读写任何本地策略文件。
 *
 * 约定：
 *   图片目录：IMAGE_BED_STORAGE_DIR/年/月/日/文件名.扩展名
 *   对外 URL：IMAGE_BED_PUBLIC_BASE/i/年/月/日/文件名.扩展名
 *   支持格式：png / jpg / gif（动图原样保存）/ webp（动图原样保存）/ bmp / avif
 *   缩略图：只对 png / jpg / gif / bmp 生成（webp 动图与 avif 的 GD 解码不可靠，直接跳过）
 */

declare(strict_types=1);

/** 对外访问根地址；未配置时按当前请求的 Host 自动推断。 */
function imgbed_public_base(): string
{
    $base = defined('IMAGE_BED_PUBLIC_BASE') && IMAGE_BED_PUBLIC_BASE !== ''
        ? (string)IMAGE_BED_PUBLIC_BASE
        : '';
    if ($base !== '') {
        return rtrim($base, '/');
    }
    $scheme = (!empty($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off') ? 'https' : 'http';
    $host = (string)($_SERVER['HTTP_HOST'] ?? 'localhost');
    return $scheme . '://' . $host;
}

/** 图片实际存储根目录（默认站点下 i/）。 */
function imgbed_storage_root(): string
{
    $dir = defined('IMAGE_BED_STORAGE_DIR') && IMAGE_BED_STORAGE_DIR !== ''
        ? (string)IMAGE_BED_STORAGE_DIR
        : __DIR__ . '/i';
    $dir = rtrim($dir, '/\\');
    if (!is_dir($dir)) {
        @mkdir($dir, 0755, true);
    }
    return $dir;
}

/** 支持上传的格式 → 扩展名/标准 MIME。 */
function imgbed_formats(): array
{
    return [
        'png' => 'image/png',
        'jpg' => 'image/jpeg',
        'gif' => 'image/gif',
        'webp' => 'image/webp',
        'bmp' => 'image/bmp',
        'avif' => 'image/avif',
    ];
}

/** 允许生成缩略图的格式（GD 解码稳定的一类）。 */
function imgbed_thumb_formats(): array
{
    return ['png', 'jpg', 'gif', 'bmp'];
}

/**
 * 令牌校验：请求头 X-Api-Token，或参数 token / 表单 token。
 * health 接口不调用本函数（无需令牌）。
 */
function imgbed_token_ok(): bool
{
    $expected = defined('IMAGE_BED_TOKEN') ? (string)IMAGE_BED_TOKEN : '';
    if ($expected === '') {
        return false;
    }
    $candidates = [];
    if (isset($_SERVER['HTTP_X_API_TOKEN'])) {
        $candidates[] = (string)$_SERVER['HTTP_X_API_TOKEN'];
    }
    if (isset($_GET['token'])) {
        $candidates[] = (string)$_GET['token'];
    }
    if (isset($_POST['token'])) {
        $candidates[] = (string)$_POST['token'];
    }
    foreach ($candidates as $given) {
        if ($given !== '' && hash_equals($expected, $given)) {
            return true;
        }
    }
    return false;
}

/** ISO-BMFF（AVIF）文件签名判断；PHP/GD 未编译 libavif 时 getimagesize 认不出，用它兜底。 */
function imgbed_is_avif(string $bytes): bool
{
    if (strlen($bytes) < 16 || substr($bytes, 4, 4) !== 'ftyp') {
        return false;
    }
    $head = substr($bytes, 0, 64); // ftyp 之后的 major/compatible brands 都在这段里
    return strpos($head, 'avif') !== false || strpos($head, 'avis') !== false;
}

/** 从 AVIF 的 ispe box 里读宽高；解析失败返回 [0, 0]。 */
function imgbed_avif_dimensions(string $bytes): array
{
    $pos = 0;
    $headLen = min(strlen($bytes), 262144); // 宽高信息一定在文件头部，限制搜索范围
    while (($pos = strpos($bytes, 'ispe', $pos)) !== false && $pos < $headLen) {
        // ispe box：[4B size]['ispe'][4B version/flags][4B width][4B height]
        if (strlen($bytes) >= $pos + 16) {
            $w = unpack('N', substr($bytes, $pos + 8, 4))[1];
            $h = unpack('N', substr($bytes, $pos + 12, 4))[1];
            if ($w > 0 && $h > 0 && $w <= 100000 && $h <= 100000) {
                return [(int)$w, (int)$h];
            }
        }
        $pos += 4;
    }
    return [0, 0];
}

/**
 * 识别真实图片类型；只信任图片内容本身，不信任文件名/Content-Type。
 * 主路径用 getimagesize；AVIF 在没编 libavif 的 GD 上会识别失败，用文件签名兜底。
 * @return array{0:string,1:string}|null [扩展名, MIME]
 */
function imgbed_detect_image(string $bytes): ?array
{
    $info = @getimagesizefromstring($bytes);
    if ($info !== false) {
        $mime = (string)($info['mime'] ?? '');
        $map = [
            'image/png' => ['png', 'image/png'],
            'image/jpeg' => ['jpg', 'image/jpeg'],
            'image/gif' => ['gif', 'image/gif'],
            'image/webp' => ['webp', 'image/webp'],
            'image/bmp' => ['bmp', 'image/bmp'],
            'image/x-ms-bmp' => ['bmp', 'image/bmp'],
            'image/avif' => ['avif', 'image/avif'],
        ];
        if (isset($map[$mime])) {
            return $map[$mime];
        }
    }
    if (imgbed_is_avif($bytes)) {
        return ['avif', 'image/avif'];
    }
    return null;
}

function imgbed_thumb_config(): array
{
    return [
        'enabled' => defined('IMAGE_BED_THUMB_ENABLED') && IMAGE_BED_THUMB_ENABLED,
        'max_edge' => defined('IMAGE_BED_THUMB_MAX_EDGE') ? (int)IMAGE_BED_THUMB_MAX_EDGE : 1280,
        'quality' => defined('IMAGE_BED_THUMB_QUALITY') ? (int)IMAGE_BED_THUMB_QUALITY : 82,
    ];
}

/**
 * 生成缩略图（JPEG，`<名字>_thumb.jpg`）。原图永远按原字节保存，缩略图失败不影响上传。
 * 只有 png/jpg/gif/bmp 会进这里；动图 GIF 的缩略图取首帧。
 * @return array{file:string,w:int,h:int}|null
 */
function imgbed_make_thumb(string $bytes, string $targetDir, string $nameBase, string $ext): ?array
{
    $cfg = imgbed_thumb_config();
    if (!$cfg['enabled'] || $cfg['max_edge'] <= 0 || !extension_loaded('gd')) {
        return null;
    }
    if (!in_array($ext, imgbed_thumb_formats(), true)) {
        return null; // webp（尤其动图）/ avif：GD 解码不可靠，跳过
    }
    try {
        $img = @imagecreatefromstring($bytes);
        if ($img === false) {
            return null;
        }
        try {
            $w = imagesx($img);
            $h = imagesy($img);
            if ($w <= 0 || $h <= 0) {
                return null;
            }
            if (max($w, $h) > $cfg['max_edge']) {
                $scale = $cfg['max_edge'] / max($w, $h);
                $tw = max(1, (int)round($w * $scale));
                $th = max(1, (int)round($h * $scale));
                $thumb = imagecreatetruecolor($tw, $th);
                imagealphablending($thumb, false);
                imagesavealpha($thumb, true);
                imagecopyresampled($thumb, $img, 0, 0, 0, 0, $tw, $th, $w, $h);
            } else {
                $thumb = $img;
                $tw = $w;
                $th = $h;
            }
            $path = $targetDir . '/' . $nameBase . '_thumb.jpg';
            $ok = @imagejpeg($thumb, $path, max(50, min(95, $cfg['quality'])));
            if ($thumb !== $img) {
                imagedestroy($thumb);
            }
            if (!$ok) {
                return null;
            }
            return ['file' => $path, 'w' => $tw, 'h' => $th];
        } finally {
            if (is_resource($img) || $img instanceof GdImage) {
                imagedestroy($img);
            }
        }
    } catch (\Throwable $exc) {
        return null;
    }
}

/** 清洗调用方传的自定义文件名（去掉扩展名，只留安全字符）。 */
function imgbed_sanitize_name(string $name): ?string
{
    $name = trim($name);
    if ($name === '') {
        return null;
    }
    $name = preg_replace('/\.[A-Za-z0-9]{2,5}$/', '', $name); // 允许调用方带扩展名
    if (!preg_match('/^[A-Za-z0-9_-]{1,48}$/', (string)$name)) {
        return null;
    }
    return (string)$name;
}

/**
 * 扫描存储目录。
 * @return array{files:array<int,array{path:string,rel:string,size:int,mtime:int,name:string,is_thumb:bool}>}
 */
function imgbed_scan(): array
{
    $root = imgbed_storage_root();
    $files = [];
    if (!is_dir($root)) {
        return ['files' => []];
    }
    $it = new RecursiveIteratorIterator(
        new RecursiveDirectoryIterator($root, FilesystemIterator::SKIP_DOTS),
        RecursiveIteratorIterator::LEAVES_ONLY
    );
    foreach ($it as $info) {
        /** @var SplFileInfo $info */
        if (!$info->isFile()) {
            continue;
        }
        $path = $info->getPathname();
        $rel = substr($path, strlen($root));
        $files[] = [
            'path' => $path,
            'rel' => '/' . ltrim(str_replace('\\', '/', $rel), '/'),
            'size' => (int)$info->getSize(),
            'mtime' => (int)$info->getMTime(),
            'name' => $info->getFilename(),
            'is_thumb' => (bool)preg_match('/_thumb\.jpg$/', $info->getFilename()),
        ];
    }
    return ['files' => $files];
}

/** 统计日期：优先取存储路径里的年/月/日（稳定），取不到再退回 mtime。 */
function imgbed_file_day(string $rel, int $mtime): string
{
    if (preg_match('#^/i/(\d{4})/(\d{2})/(\d{2})/#', $rel, $m)) {
        return $m[1] . '-' . $m[2] . '-' . $m[3];
    }
    return date('Y-m-d', $mtime);
}

/**
 * 用量统计：文件数、缩略图数、总字节、最旧/最新时间、按天统计。
 * by_day 只统计原图（不含缩略图），date 取存储路径日期或 mtime。
 */
function imgbed_stats(): array
{
    $scan = imgbed_scan();
    $total = 0;
    $images = 0;
    $thumbs = 0;
    $oldest = null;
    $newest = null;
    $byDay = [];
    foreach ($scan['files'] as $f) {
        $total += $f['size'];
        if ($f['is_thumb']) {
            $thumbs++;
        } else {
            $images++;
            $day = imgbed_file_day($f['rel'], $f['mtime']);
            if (!isset($byDay[$day])) {
                $byDay[$day] = ['date' => $day, 'count' => 0, 'bytes' => 0];
            }
            $byDay[$day]['count']++;
            $byDay[$day]['bytes'] += $f['size'];
        }
        if ($oldest === null || $f['mtime'] < $oldest) {
            $oldest = $f['mtime'];
        }
        if ($newest === null || $f['mtime'] > $newest) {
            $newest = $f['mtime'];
        }
    }
    ksort($byDay);
    return [
        'images' => $images,
        'thumbs' => $thumbs,
        'total_files' => count($scan['files']),
        'total_bytes' => $total,
        'total_mb' => round($total / 1048576, 2),
        'oldest_at' => $oldest === null ? '' : date('Y-m-d H:i:s', $oldest),
        'newest_at' => $newest === null ? '' : date('Y-m-d H:i:s', $newest),
        'by_day' => array_values($byDay),
        'at' => date('c'),
    ];
}

/**
 * 执行清理。策略由号池下发（不再读写本地 policy 文件）：
 *   max_mb          >0：总占用超过该值后从最旧图片开始删，删到不超限
 *   retention_hours >0：删除 mtime 早于 now - retention_hours 的图片
 * 两者可同时生效；均为 0 时不做任何删除（由调用方判断 skipped）。
 * @param array{max_mb?:int|float|string, retention_hours?:int|float|string} $policy
 */
function imgbed_cleanup(array $policy, bool $dryRun = false): array
{
    $maxMb = max(0.0, (float)($policy['max_mb'] ?? 0));
    $retentionHours = max(0.0, (float)($policy['retention_hours'] ?? 0));

    $scan = imgbed_scan();
    $files = $scan['files'];
    usort($files, static function (array $a, array $b): int {
        return $a['mtime'] <=> $b['mtime'];
    });

    $remove = [];      // path => true
    $reason = [];      // path => expired|quota

    if ($retentionHours > 0) {
        $threshold = time() - (int)round($retentionHours * 3600);
        foreach ($files as $f) {
            if ($f['mtime'] < $threshold) {
                $remove[$f['path']] = true;
                $reason[$f['path']] = 'expired';
            }
        }
    }

    if ($maxMb > 0) {
        $limit = max(1, (int)round($maxMb * 1048576));
        $total = 0;
        foreach ($files as $f) {
            if (!isset($remove[$f['path']])) {
                $total += $f['size'];
            }
        }
        foreach ($files as $f) {
            if ($total <= $limit) {
                break;
            }
            if (isset($remove[$f['path']]) || $f['is_thumb']) {
                continue;
            }
            // 只按“原图”为单位淘汰，原图删除时连同其缩略图一起删
            $remove[$f['path']] = true;
            $reason[$f['path']] = 'quota';
            $total -= $f['size'];
            $thumbPath = preg_replace('/\.[A-Za-z0-9]{2,5}$/', '_thumb.jpg', $f['path']);
            if ($thumbPath !== $f['path'] && is_file($thumbPath) && !isset($remove[$thumbPath])) {
                $remove[$thumbPath] = true;
                $reason[$thumbPath] = 'quota';
                $total -= (int)filesize($thumbPath);
            }
        }
    }

    $removed = 0;
    $freed = 0;
    $wouldRemove = count($remove);
    if (!$dryRun) {
        foreach (array_keys($remove) as $path) {
            if (!is_file($path)) {
                continue;
            }
            $size = (int)filesize($path);
            if (@unlink($path)) {
                $removed++;
                $freed += $size;
            }
        }

        // 清掉空日期目录（只尝试删 i 下的子目录；非空时失败，无副作用）
        $root = imgbed_storage_root();
        $rootReal = (string)realpath($root);
        $dirs = [];
        $it = @new RecursiveIteratorIterator(
            @new RecursiveDirectoryIterator($root, FilesystemIterator::SKIP_DOTS),
            RecursiveIteratorIterator::CHILD_FIRST
        );
        if ($it instanceof RecursiveIteratorIterator) {
            foreach ($it as $info) {
                /** @var SplFileInfo $info */
                if ($info->isDir()) {
                    $dirs[] = $info->getPathname();
                }
            }
        }
        foreach ($dirs as $dir) {
            if (realpath($dir) !== $rootReal) {
                @rmdir($dir);
            }
        }
    }

    return [
        'dry_run' => $dryRun,
        'max_mb' => $maxMb,
        'retention_hours' => $retentionHours,
        'would_remove' => $wouldRemove,
        'removed' => $removed,
        'freed_bytes' => $freed,
        'freed_mb' => round($freed / 1048576, 2),
        'after' => imgbed_stats(),
        'at' => date('c'),
    ];
}

function imgbed_json(array $payload, int $status = 200): void
{
    http_response_code($status);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode($payload, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    exit;
}

function imgbed_ok(array $data, string $message = 'ok'): void
{
    imgbed_json(['code' => 0, 'message' => $message, 'data' => $data]);
}

function imgbed_fail(string $message, int $status = 400): void
{
    imgbed_json(['code' => $status, 'message' => $message, 'data' => null], $status);
}

/** 规范化删除引用：支持 id、/i/年/月/日/文件、完整 URL。 */
function imgbed_delete_one(string $ref): array
{
    $root = imgbed_storage_root();
    $rootReal = (string)realpath($root);
    $removed = 0;
    $freed = 0;

    $ref = trim($ref);
    if ($ref === '') {
        return ['removed' => 0, 'freed' => 0];
    }

    if (preg_match('#^https?://#i', $ref)) {
        $path = parse_url($ref, PHP_URL_PATH);
        if (is_string($path) && $path !== '') {
            $ref = $path;
        }
    }

    $maybePath = false;
    if ($ref[0] === '/') {
        $maybePath = true;
    } elseif (strpos($ref, 'i/') === 0 || strpos($ref, 'data/') === 0) {
        $ref = '/' . $ref;
        $maybePath = true;
    }

    if ($maybePath) {
        $rel = str_replace('\\', '/', $ref);
        if (strpos($rel, '/i/') === 0) {
            $rel = substr($rel, 3); // 去掉 "/i/"，得到 年/月/日/文件
        } else {
            return ['removed' => 0, 'freed' => 0];
        }
        if (strpos($rel, '..') !== false) {
            return ['removed' => 0, 'freed' => 0];
        }
        $path = $root . '/' . ltrim($rel, '/');
        $real = realpath($path);
        // 防目录穿越：只能删存储根目录内的真实文件
        if ($real === false || strpos($real, $rootReal . DIRECTORY_SEPARATOR) !== 0) {
            return ['removed' => 0, 'freed' => 0];
        }
        if (is_file($real)) {
            $removed++;
            $freed += (int)filesize($real);
            @unlink($real);
            $thumb = preg_replace('/\.[A-Za-z0-9]{2,5}$/', '_thumb.jpg', $real);
            if (is_string($thumb) && is_file($thumb)) {
                $removed++;
                $freed += (int)filesize($thumb);
                @unlink($thumb);
            }
        }
        return ['removed' => $removed, 'freed' => $freed];
    }

    // 按 id：上传时 name 参数会作为文件名，所以 id 可能是 "tu" 这类自定义名，
    // 也可能是 32 位随机 hex；只允许安全字符，避免路径注入。
    $id = $ref;
    if (!preg_match('/^[A-Za-z0-9_-]{1,48}$/', $id)) {
        return ['removed' => 0, 'freed' => 0];
    }
    foreach (imgbed_scan()['files'] as $f) {
        $stem = preg_replace('/_thumb\.jpg$/', '', $f['name']);
        $stem = preg_replace('/\.[A-Za-z0-9]{2,5}$/', '', (string)$stem);
        if ($stem === $id) {
            $removed++;
            $freed += $f['size'];
            @unlink($f['path']);
        }
    }
    return ['removed' => $removed, 'freed' => $freed];
}
