# 倾梦GPT · 网页图片反推提示词（Edge / Chrome 浏览器插件）

浏览其他网页时，在任意图片上点右键 →「用倾梦GPT反推提示词」。插件会在你自己的倾梦GPT账号内完成：

1. 读取这张网页图片并上传到你的账号（`POST /api/user/workshop/upload`，不扣费）；
2. 用当前可用的第一个文本/视觉模型反推中文提示词（`POST /api/user/workshop/describe`，`chat.complete` 按 token 计费，失败不扣费）；
3. 打开「图像工坊」并把提示词预填进去（`/user/#/genbox?prompt=…`），**不会自动提交生成**；你可以先改提示词、选模型，再自己点生成。

## 安装

1. 用 Edge 打开 `edge://extensions`（或 Chrome 打开 `chrome://extensions`），打开右上角「开发人员模式」。
2. 点「加载解压缩的扩展」，选择本目录 `qingmeng-prompt-reverse/`（内含 `manifest.json`）。
3. 在同一浏览器打开并登录 `https://free.317ak.cc/user/`。
4. 去任意网页，在图片上右键 →「用倾梦GPT反推提示词」。

如果弹出「请先登录倾梦GPT」，完成登录后刷新该页，插件会继续处理刚捕获的图片（暂存有效期为 5 分钟）。

## 权限与边界

- `contextMenus`：右键菜单入口。
- `storage` + `unlimitedStorage`：临时保存刚捕获的图片（上限 20MB，base64 后约 26.7MB，需 unlimitedStorage 才能放下），仅有效期 5 分钟；反推开始时清除。
- `notifications`：右键捕获图片失败时的系统通知。
- `<all_urls>`：读取你右键的那张网页图片（需要跨站抓取图片字节），以及访问 `https://free.317ak.cc`。插件不会读取其他页面内容，也不会上传除这张图片外的数据。
- 插件不使用 API 密钥；内容脚本只在 `https://free.317ak.cc/user/*` 上运行，使用你现有的用户端登录会话和 CSRF token。
- 内部使用 `chat.complete` 的**第一个可用文本模型**；如果该模型不支持图片输入，插件会显示错误，此时可在画布/图像工坊选其他模型。画布选中图片后点「反推提示词」可手动选择模型。
- 支持常见 http(s) 图片（PNG/JPEG/WebP/GIF，≤20MB）；`blob:`、需要登录才能直接访问的图片或超限图片可能失败，请改用「复制图片」后在画布粘贴，或截图后上传。
- 反推结果只做提示词预填，不自动创建生成任务。

## 文件

- `manifest.json`：Manifest V3 配置。
- `background.js`：右键菜单、抓取图片并暂存。
- `gateway-content.js`：在倾梦GPT 用户页用同源登录态上传 → 反推 → 跳转预填。
- `popup.html`：插件弹窗说明。
- `icons/icon128.png`：图标。
