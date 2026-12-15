<?php
/**
 * 图床配置模板 —— 复制本文件为 config.php 后按需修改。
 *
 * 安全提示：config.php 含 token，不要提交到公开仓库；Nginx 里已禁止直接访问它。
 */

declare(strict_types=1);

// 上传/删除/统计/清理接口的令牌。调用时放在请求头 X-Api-Token 或参数 token 里。
// 生成方式：php -r "echo bin2hex(random_bytes(24));" 或 openssl rand -hex 24
define('IMAGE_BED_TOKEN', 'CHANGE_ME_TO_A_LONG_RANDOM_TOKEN');

// 图片实际存放目录（绝对路径，仅本 API 使用，不在 Web 可浏览目录也无妨）。
// 图片按 年/月/日 分目录存，例如 i/2026/12/11/tu.jpg。
define('IMAGE_BED_STORAGE_DIR', __DIR__ . '/i');

// 图片对外访问根地址（用于拼接返回的 url），不带 /i。
// 例：https://img.example.com；有 CDN 时填 CDN 域名。留空则按当前请求 Host 自动推断。
define('IMAGE_BED_PUBLIC_BASE', '');

// 单张图片最大字节数（默认 32MB）。Nginx client_max_body_size 也要同步放宽。
define('IMAGE_BED_MAX_BYTES', 32 * 1024 * 1024);

// 缩略图：只对 png/jpg/gif/bmp 生成（webp 动图、avif 的 GD 解码不可靠，会跳过）。
// 打开后上传返回里多出 thumb_url / thumb_width / thumb_height。
define('IMAGE_BED_THUMB_ENABLED', true);
define('IMAGE_BED_THUMB_MAX_EDGE', 1280);   // 缩略图最长边
define('IMAGE_BED_THUMB_QUALITY', 82);      // JPEG 质量

// CORS：允许哪些来源调用上传接口。'*' 表示不限制；生产建议填号池站点域名。
define('IMAGE_BED_CORS_ORIGIN', '*');

/*
 * 容量上限 / 保留时长不在本地配置，也没有管理后台：
 * 由号池系统定时调用 POST api.php?action=cleanup 下发 max_mb、retention_hours。
 */
