# 倾梦图床 PHP 版（v2.0，API-only）

自建 PHP 图床：把号池生成的图片上传到**带宽更好的服务器/线路**，用户从图床下载，绕开运营机（法兰克福）的国际出口。

- 图片按 **`/i/年/月/日/文件名`** 存放（例如 `/i/2026/12/11/tu.jpg`），Nginx 静态直出
- 支持 **png / jpg / gif（含动图）/ webp（含动图）/ bmp / avif**，原图字节原样保存
- 缩略图只对 **png / jpg / gif / bmp** 生成；动图 WebP 与 AVIF 跳过（GD 解码限制），原图不受影响
- 图床本身**没有管理后台**：容量上限、保留时长、定时清理、用量展示全部在 **号池系统 → 设置 → 自建 PHP 图床** 里配置；PHP 端只提供 5 个 API

---

## 一、文件说明

| 文件 | 作用 |
| --- | --- |
| `api.php` | 唯一入口：health / upload / delete / stats / cleanup |
| `lib.php` | 公共库：格式识别、缩略图、扫描统计、清理算法 |
| `config.example.php` | 配置模板（复制为 `config.php` 后修改） |
| `nginx.conf.sample` | Nginx 站点配置参考（宝塔可放到 extension 目录自动 include） |
| `.htaccess` | Apache 参考配置（用 Nginx 可忽略） |
| `upload.html`、`upload_image.py` | 手工测试工具（不参与线上部署，正式环境建议删除或不要放在公网可访问目录） |
| `README.md` | 本说明 |

---

## 二、部署步骤（宝塔 / 任意 PHP 站点）

1. **建站**：宝塔 → 网站 → 添加站点，PHP 选 8.1 / 8.2（PHP 7.4+ 即可，需开启 GD）。
2. **上传文件**：把 `api.php`、`lib.php`、`config.php`（由 `config.example.php` 复制改名）放到站点下的 `GPT/` 目录（例如 `/www/wwwroot/img.example.com/GPT`）。
3. **修改配置** `config.php`：
   - `IMAGE_BED_TOKEN`：API 令牌（必改，随机长串；`openssl rand -hex 24`）
   - `IMAGE_BED_PUBLIC_BASE`：图片对外根地址（不带 `/i/`），如 `https://img.example.com`；留空则按请求 Host 推断
   - `IMAGE_BED_STORAGE_DIR`：图片落盘目录（默认 `GPT/i`）
   - `IMAGE_BED_MAX_BYTES`：单图上限（默认 32MB，与 Nginx `client_max_body_size` 保持一致）
4. **建存储目录并授权**：
   ```bash
   mkdir -p /www/wwwroot/img.example.com/GPT/i
   chown -R www:www /www/wwwroot/img.example.com/GPT/i
   chmod 755 /www/wwwroot/img.example.com/GPT/i
   chmod 600 /www/wwwroot/img.example.com/GPT/config.php
   ```
5. **Nginx 配置**：参考 `nginx.conf.sample`，要点：
   - `/i/` 静态直出（`root` 指向 `GPT/` 目录、`try_files`、`expires 30d`、禁止执行脚本）
   - `/GPT/config.php`、`/GPT/lib.php` 直接 404；`/data/` 拒绝访问
   - `client_max_body_size 32m`（server 级，仅本站点）
   - 宝塔推荐把片段放到 `/www/server/panel/vhost/nginx/extension/<域名>/gpt-imagebed.conf`（自动 include），不要直接改宝塔生成的主配置
6. **验证**：
   ```bash
   curl 'https://img.example.com/GPT/api.php?action=health'
   ```
   返回 `"ok": true` 且 `"storage_writable": true` 即部署成功。

7. **接入号池**：在号池系统 → 设置 → **自建 PHP 图床** 填写：
   - 图床域名：`https://img.example.com`（不带接口路径）
   - 接口路径：`/GPT/api.php`
   - API 令牌：与 `config.php` 的 `IMAGE_BED_TOKEN` 一致
   - 保存设置 → 切到页面顶部「保存设置」选择自建图床模式 → 点「测试连接」确认成功。

---

## 三、接口文档

> 除 health 外所有接口都需要令牌：请求头 `X-Api-Token: <IMAGE_BED_TOKEN>`，或参数 `?token=` / 表单 `token`。
> 统一返回：成功 `{"code":0,"message":"ok","data":{...}}`；失败 HTTP 非 200 且 `code != 0`。

### 1）health（免 token）

```bash
curl 'https://img.example.com/GPT/api.php?action=health'
```

```json
{"code":0,"message":"ok","data":{
  "ok":true,"storage_writable":true,"php":"8.2.36",
  "formats":["png","jpg","gif","webp","bmp","avif"],
  "thumb":true,"thumb_formats":["png","jpg","gif","bmp"],
  "max_bytes":33554432,"time":"2026-12-11T23:40:00+08:00"
}}
```

### 2）upload

三种写法都支持：`file` 字段（推荐）、`image`=base64、原始二进制 body；可选 `name` 自定义文件名（服务端安全清洗，重名自动加随机后缀，绝不覆盖）。

```bash
curl -X POST 'https://img.example.com/GPT/api.php?action=upload' \
  -H 'X-Api-Token: 你的token' -F 'file=@/path/to/tu.png'
```

```json
{"code":0,"message":"ok","data":{
  "id":"586199164efd641e0c3dd5dc1e5f5fb0",
  "url":"https://img.example.com/i/2026/12/11/586199164efd641e0c3dd5dc1e5f5fb0.png",
  "path":"/i/2026/12/11/586199164efd641e0c3dd5dc1e5f5fb0.png",
  "mime":"image/png","size":18046,"width":640,"height":360,
  "thumb_url":"https://img.example.com/i/2026/12/11/586199164efd641e0c3dd5dc1e5f5fb0_thumb.jpg",
  "thumb_width":640,"thumb_height":360,"created_at":"2026-12-11T23:40:00+08:00"
}}
```

> 动图 GIF 的缩略图取首帧，原图动画不受影响；动图 WebP / AVIF 不返回缩略图。
> AVIF 即使服务器 GD 未编译 libavif，也会用文件签名兜底识别，宽高从 `ispe` box 读取。

### 3）delete

```bash
# 按 id
curl -X POST '...?action=delete' -H 'X-Api-Token: 你的token' -d 'id=586199164...'
# 按 path（也接受完整 URL）
curl -X POST '...?action=delete' -H 'X-Api-Token: 你的token' -d 'path=/i/2026/12/11/tu.png'
# → {"code":0,"data":{"deleted":2,"freed_bytes":21034}}   （=1 原图，2 含缩略图）
```

### 4）stats

```bash
curl '...?action=stats' -H 'X-Api-Token: 你的token'
```

返回 `images / thumbs / total_files / total_bytes / total_mb / oldest_at / newest_at / by_day`。
`by_day` 只统计原图（不含缩略图），`date` 优先取存储路径中的年/月/日。

### 5）cleanup（策略由号池下发）

```bash
# 容量上限 2048MB + 保留 48 小时，一条命令同时生效
curl -X POST '...?action=cleanup' -H 'X-Api-Token: 你的token' \
  -d 'max_mb=2048' -d 'retention_hours=48'

# 只统计不删除
curl -X POST '...?action=cleanup' -H 'X-Api-Token: 你的token' \
  -d 'max_mb=2048' -d 'retention_hours=48' -d 'dry_run=1'
```

- `retention_hours > 0`：删除 mtime 早于 `now - retention_hours` 的图片（连带缩略图）
- `max_mb > 0`：总占用超过上限时，从最旧的图片开始删，删到不超限
- 两个参数可同时传，规则同时生效；都为 0（或缺省）时返回 `skipped: true`，不做任何删除
- 不读本地策略文件；定时调度由号池系统负责

---

## 四、为什么能解决「下载慢」

```
旧链路：用户 ←─ 慢（国际出口）─ 运营机
新链路：用户 ←─ 快（国内/亚洲线路 或 CDN）─ 图床 ←─ 运营机上传一次
```

图床所在机器线路对用户好，用户下载走快线；运营机只需后台异步上传一次。图片原图字节保存，不做有损压缩。

---

## 五、安全注意事项

- `IMAGE_BED_TOKEN` 必须改成足够长的随机串；`config.php` 权限建议 600，且 Nginx 里直接 404。
- `i/` 禁止执行脚本（示例已配置）；宝塔「防跨站攻击(open_basedir)」保持开启。
- 上传只认真实图片内容（`getimagesize` + AVIF 签名），扩展名由服务端决定，不信任调用方文件名。
- 建议 Nginx 加 `limit_req` 防刷；长期公开建议套 CDN。
- 测试工具 `upload.html` / `upload_image.py` 不参与线上部署；正式环境不要放可公网访问的测试页。
