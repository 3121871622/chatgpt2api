# 倾梦GPT · 网页图片反推提示词（Edge / Chrome 浏览器插件）

浏览其他网页时，在任意图片上点右键 →「用倾梦GPT反推提示词」。插件会在你自己的倾梦GPT账号内完成：

1. 读取这张网页图片并上传到你的账号（`POST /api/user/workshop/upload`，不扣费）；
2. 用当前可用的第一个文本/视觉模型反推中文提示词（`POST /api/user/workshop/describe`，`chat.complete` 按 token 计费，失败不扣费）；
3. 打开「图像工坊」并把提示词预填进去（`/user/#/genbox?prompt=…`），**不会自动提交生成**；你可以先改提示词、选模型，再自己点生成。

## 安装

1. 用 Edge 打开 `edge://extensions`（或 Chrome 打开 `chrome://extensions`），打开右上角「开发人员模式」。
2. 点「加载解压缩的扩展」，选择本目录 `qingmeng-prompt-reverse/`（内含 `manifest.json`）。覆盖升级源码后，在本页点一次「重新加载」。
3. 在同一浏览器打开并登录 `https://free.317ak.cc/user/`。
4. 去任意网页，在图片上右键 →「用倾梦GPT反推提示词」。

如果弹出「请先登录倾梦GPT」，完成登录后会自动继续；若没有自动继续，回到原标签页刷新即可（抓图有效期为 5 分钟）。

## 抓图归属与有效期

- 每次右键抓图都会生成唯一 `capture id`，图片按 id 单独暂存；后台打开的地址带有该 id：`https://free.317ak.cc/user/#/genbox?qmCapture=<id>`。
- 内容脚本只处理地址 hash 中 `qmCapture` 与暂存 id 完全匹配的页面（直接参数，或用户端路由重定向到登录页后 `redirect` 查询参数里的原目标地址）；其他 `/user/*` 页面不会读取或消费任何抓图。
- 内容脚本先检查登录状态。未登录时**不领取、不清除**抓图，只提示登录；用户端路由重定向到登录页时，插件会从 `redirect` 查询参数里找回同一个 capture id。登录完成后会自动继续（轮询当前 hash 回到带 id 的目标地址），也可刷新原页面继续（5 分钟内有效）。
- 登录后内容脚本才向 background 申请排他的 claim；只有拿到 claim 的标签页会读取图片并上传，第二个标签页只会看到「正在另一个标签页处理中」。同一标签页刷新时可接管自己未完成的 claim；处理失败或页面 `pagehide` 时会释放 claim，刷新后可重试。
- 处理成功后 background 删除这份抓图，页面 hash 改为 `#/genbox?prompt=…&reverse=1`（不再带 capture id）。
- 抓图创建后 5 分钟过期：`chrome.alarms` 每分钟清扫一次，扩展启动及每次 peek/claim 前也会顺带清理过期条目。过期后请重新右键抓图。
- 最多同时保留 5 张未领取的抓图；超出时丢弃最旧的未领取抓图。已被领取、正在处理的抓图不会被挤掉。

## 权限与边界

- `contextMenus`：右键菜单入口。
- `alarms`：每分钟清理超过 5 分钟的抓图缓存（见上），Service Worker 被挂起时也能按时触发。
- `storage` + `unlimitedStorage`：按 capture id 暂存刚捕获的图片（单张上限 20MB，base64 后约 26.7MB，需 unlimitedStorage 才能放下）与一个小索引（只含 id / 时间 / claim 状态）；仅在 5 分钟有效期内保存。
- `notifications`：右键捕获图片失败时的系统通知。
- `<all_urls>`：读取你右键的那张网页图片（需要跨站抓取图片字节），以及访问 `https://free.317ak.cc`。插件不会读取其他页面内容，也不会上传除这张图片外的数据。
- 插件不使用 API 密钥；内容脚本只在 `https://free.317ak.cc/user/*` 上运行，使用你现有的用户端登录会话和 CSRF token。token 只在当前页面内存中用于同源请求，不写入存储、URL 或日志。
- 内部使用 `chat.complete` 的**第一个可用文本模型**；如果该模型不支持图片输入，插件会显示错误，此时可在画布/图像工坊选其他模型。画布选中图片后点「反推提示词」可手动选择模型。
- 支持常见 http(s) 图片（PNG/JPEG/WebP/GIF，≤20MB）；`blob:`、需要登录才能直接访问的图片或超限图片可能失败，请改用「复制图片」后在画布粘贴，或截图后上传。
- 反推结果只做提示词预填，不自动创建生成任务。
- 已知限制：若处理中的标签页被直接杀掉而没触发 `pagehide`，这份抓图的 claim 会保留到 5 分钟过期，期间刷新同一标签页仍会接管；其他标签页请等过期后重新右键抓图。
- 从 1.0.0 升级：旧版单条 `qmReverseCapture` 暂存会在安装/更新时清除，需要重新右键抓图。

## 文件

- `manifest.json`：Manifest V3 配置（含 `alarms` 权限）。
- `background.js`：右键菜单、抓取图片、按 id 暂存、过期清理与 claim 仲裁。
- `gateway-content.js`：仅在 hash 带匹配 `qmCapture` 时工作，用同源登录态上传 → 反推 → 跳转预填。
- `popup.html`：插件弹窗说明。
- `icons/icon128.png`：图标。
