# 无限画布 MCP（Canvas MCP）

外部 Agent（Codex、Claude Code 等支持 MCP 的客户端）可以通过 Streamable HTTP
JSON-RPC 2.0 端点读写自己的无限画布。桥接只操作 `canvas_documents`，不创建
生成任务、不扣费、不改变现有的计费/审核链。

## 连接

- **URL**：`https://free.317ak.cc/api/user/canvas/mcp`
- **传输**：Streamable HTTP，`POST` + `application/json`（无状态 JSON-RPC，每个
  POST 直接返回结果，不返回 SSE 流）。
- **认证**：`Authorization: Bearer <用户端 API 密钥>`
  - 在用户端「API 密钥」页创建（`/api/user/keys`），必须是已绑定用户账号（`owner_user_id`）的
    `role=user` 密钥。
  - 管理员（admin）密钥、旧的无 owner 用户 key 都会被拒绝。
  - 建议单独建一条名为 `canvas mcp` 的密钥，只用于 MCP；随时可在 API 密钥页停用。

通用 `mcpServers` 配置示例（是否支持 `${ENV}` 插值取决于客户端）：

```json
{
  "mcpServers": {
    "qingmeng-canvas": {
      "type": "http",
      "url": "https://free.317ak.cc/api/user/canvas/mcp",
      "headers": {
        "Authorization": "Bearer sk-your-user-api-key"
      }
    }
  }
}
```

最小 curl 验证：

```bash
curl -sS https://free.317ak.cc/api/user/canvas/mcp \
  -H "Authorization: Bearer sk-your-user-api-key" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

客户端会先发 `initialize`（返回 `qingmeng-canvas` serverInfo、`tools` 能力与使用说明），
然后发 `notifications/initialized`（返回 202 空响应）；`ping`、`tools/list`、`tools/call`
均已实现。`protocolVersion` 会按客户端请求版本回显，支持 2024-11-05/2025-03-26 系列客户端。

## 工具

所有工具都是 **owner-scoped**：用户身份只来自 Bearer 密钥的 `owner_user_id`，请求参数
不能指定 owner。读写都是 `canvas_documents` 里的同一份数据，页面刷新后会立刻看到。

| 工具 | 关键参数 | 说明 |
|---|---|---|
| `list_canvases` | — | 列出当前用户的画布 id、标题、节点/连线数和 revision |
| `read_canvas` | `canvas_id` | 读完整 CanvasDocument（节点、连线、metadata、图片 URL）与 revision；写之前先读 |
| `create_canvas` | `title?` | 新建空白画布，返回 `canvas_id` |
| `create_node` | `canvas_id`, `type` (`text`\|`image`), `content?`, `prompt?`, `image_url?`, `x?`, `y?`, `width?`, `height?`, `title?` | 创建文本或图片节点。`image_url` 必须是本站 `/images/` 地址 |
| `update_node` | `canvas_id`, `node_id` + 要改的字段 | 改标题/文本/提示词/位置/宽高；`image` 节点可用 `image_url` 追加并设为主图；任意节点可用 `reference_url` 追加参考图（最多 10 张） |
| `connect_nodes` | `canvas_id`, `from_node_id`, `to_node_id` | 从 from 指向 to 建立连线；重复连线幂等返回 `created:false`；禁止自连 |
| `delete_node` | `canvas_id`, `node_id` | 删除节点及关联连线；删 group 会清理子节点 groupId |
| `upload_reference` | `data_base64`（或 `data:image/...;base64,...`), `filename?` | 把本地图片字节存入 `image_storage` 并写入用户资产（source=`canvas_upload`）；返回本站 `url`，之后用 `update_node.reference_url` 或 `create_node.image_url`；不调用模型、不扣费 |

`upload_reference` 的原始字节上限 50MB，复用 canvas 上传的 magic/尺寸校验。
`image_url` / `reference_url` 只接受本站 `/images/` 地址（相对路径或本站绝对 URL），
**绝不任意 URL fetch**，传给渲染器外链会被拒绝。

### 写冲突

每个写工具内部都先 `load` 当前 revision，再带 `base_revision` 保存。若这期间浏览器
保存了新版本，工具返回 `isError:true`：

> 画布已被其他设备修改；请先重新 read_canvas，再重试本次修改

此时重新 `read_canvas`，基于最新节点 id 再调用一次，不会覆盖用户的编辑。

## 安全与审计

- 只接受 `role=user` 且 `owner_user_id` 非空、账号 active 的用户端 API 密钥；管理员/无 owner 密钥拒绝。
- 每个用户 120 次/分钟（`QINGMENG_CANVAS_MCP_RATE_LIMIT` 可调，超限 HTTP 429）。
- 每次 `tools/call` 都写入用户审计日志，action `user.canvas_mcp.<tool>`，包含 tool / canvas_id / node_id / ok / error（不写提示词正文）。
- 不是代理/SSRF 入口：只操作数据库状态；图片 URL 只允许本站 `/images/`；上传凭据来自 same-site 存储 helper。
- 不对画布之外的数据进行读写；不返回其他用户的任何内容（另一用户的 canvas_id 一律 `canvas_not_found`）。

## 当前范围

第一版只做状态读写：text/image 节点、连线、参考图上传；**不做** AI 生成（生成仍走页面
里已有的 `/api/user/workshop/*` 计费/审核链），不支持 group 节点/视频/音频，不支持
删除画布或改画布标题/视口。后续可以把 `.gen` 这类生成入口做成显式计费工具，再单独评审。
