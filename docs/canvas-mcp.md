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
`serverInfo.version` 在请求时读取仓库根 `VERSION`（经 `config.app_version`），不硬编码版本号。

## 工具

所有工具都是 **owner-scoped**：用户身份只来自 Bearer 密钥的 `owner_user_id`，请求参数
不能指定 owner。读写都是 `canvas_documents` 里的同一份数据，页面刷新后会立刻看到。

| 工具 | 关键参数 | 说明 |
|---|---|---|
| `list_canvases` | — | 列出当前用户的画布 id、标题、节点/连线数和 revision |
| `read_canvas` | `canvas_id` | 读完整 CanvasDocument（节点、连线、metadata、图片 URL）与 revision；写之前先读 |
| `create_canvas` | `title?` | 新建空白画布，返回 `canvas_id` |
| `update_canvas` | `canvas_id`, `base_revision`, `title?`, `background_mode?`, `viewport?` | 改画布标题 / 背景模式（`dots`\|`lines`\|`blank`）/ 视口（`x`、`y`、`k` 可只给要改的）；`base_revision` 必须等于当前 revision，否则 `state_conflict` |
| `create_node` | `canvas_id`, `type` (`text`\|`image`), `content?`, `prompt?`, `image_url?`, `x?`, `y?`, `width?`, `height?`, `title?` | 创建文本或图片节点。`image_url` 必须是本站 `/images/` 地址 |
| `update_node` | `canvas_id`, `node_id` + 要改的字段 | 改标题/文本/提示词/位置/宽高；`image` 节点可用 `image_url` 追加并设为主图；任意节点可用 `reference_url` 追加参考图（最多 10 张） |
| `connect_nodes` | `canvas_id`, `from_node_id`, `to_node_id` | 从 from 指向 to 建立连线；重复连线幂等返回 `created:false`；禁止自连 |
| `delete_node` | `canvas_id`, `node_id` | 删除节点及关联连线；删 group 会清理子节点 groupId |
| `group_nodes` | `canvas_id`, `node_ids`（≥2）, `title?` | 把尚未分组的非 group 节点组成 group 节点，几何与浏览器「分组」一致，子节点写 `metadata.groupId` |
| `ungroup_nodes` | `canvas_id`, `group_ids` | 解散 group：清子节点 `metadata.groupId`、删 group 及与其相连的连线；子节点位置不变 |
| `upload_reference` | `data_base64`（或 `data:image/...;base64,...`), `filename?` | 把本地图片字节存入 `image_storage` 并写入用户资产（source=`canvas_upload`）；返回本站 `url`，之后用 `update_node.reference_url` 或 `create_node.image_url`；不调用模型、不扣费 |

`upload_reference` 的原始字节上限 50MB，复用 canvas 上传的 magic/尺寸校验。
`image_url` / `reference_url` 只接受本站 `/images/` 地址（相对路径或本站绝对 URL），
**绝不任意 URL fetch**，传给渲染器外链会被拒绝。

### 改画布：`update_canvas`

`update_canvas` 必须同时给 `canvas_id` 与 `base_revision`。`base_revision` 是 `read_canvas` /
`list_canvases` 返回的 revision（也可以复用上一次成功写入返回的 revision）；和当前
`canvas_documents` revision 不一致时不写入，直接报 `state_conflict`。一致后保存仍带这个
revision 走乐观锁。至少给 `title`、`background_mode`、`viewport` 之一：

- `title`：非空，≤ 200 字符，写入 `canvas.title`；
- `background_mode`：`dots`（点阵）| `lines`（网格）| `blank`（空白），写入 `canvas.backgroundMode`；
- `viewport`：对象 `{x?, y?, k?}`，只合并给出的字段；`x`/`y` 范围 ±1000000，`k` 范围
  0.05..5（同画布 UI 的 `MIN_SCALE`/`MAX_SCALE`）；未知字段拒绝。

成功返回 `{revision, canvas}`（`canvas` 是写入后的整份 CanvasDocument，`updatedAt` 已刷新）。
`showImageInfo`、`schemaVersion`、`id` 以及节点/连线不归该工具管。

### 分组：`group_nodes` / `ungroup_nodes`

与浏览器顶部「分组 / 解组」（`CanvasWorkbenchView.groupSelected/ungroupSelected`）使用同一套
文档约定，页面上可直接拖动/解组：

- `group_nodes({canvas_id, node_ids, title?})`
  - `node_ids` ≥ 2、不重复；每个都必须是当前画布里的节点、`type != "group"`、且
    `metadata.groupId` 为空（已属于某个分组时先 `ungroup_nodes`）。
  - 新 `group` 节点：`id` 为 `node-<uuid>`，`type: "group"`，`metadata: {status: "idle"}`；
    默认标题 `分组 N`（N = 当前 group 节点数 + 1，可用 `title` 覆盖）；插入 `nodes[0]`
    （浏览器里 group 在子节点下方）。
  - 几何按被选节点包围盒（`minX`/`minY` 取节点 `position`，`maxX`/`maxY` 取
    `position + width/height`）：`x = minX - 20`，`y = minY - 56`，`width = maxX - minX + 40`，
    `height = maxY - minY + 76`——左/右/下各留 20px、顶部留 56px 给组标题栏。
  - 每个子节点 `metadata.groupId = 新 group 的 id`；不移动子节点、不改已有连线。
  - 返回 `{revision, canvas_id, group, member_ids}`。
- `ungroup_nodes({canvas_id, group_ids})`
  - `group_ids` 每个都必须存在且 `type == "group"`。
  - 清掉 `groupId` 指向这些 group 的子节点 `metadata.groupId`（位置不动），移除 group 节点，
    并删除任何一端是这些 group 的连线（与浏览器解组一致）。
  - 返回 `{revision, canvas_id, removed_group_ids, released_node_ids, removed_connections}`。

分组/解组成功都会让 revision +1。若节点几何字段缺失/非数字（损坏的旧数据），`group_nodes`
返回 `invalid_canvas_state`，不写入。

### 写冲突

`read_canvas` / `list_canvases` 返回的 `revision` 是当前用户 `canvas_documents` 命名空间
（该用户全部画布共用）的 revision。

- `update_canvas` 的 `base_revision` 与当前 revision 不一致时直接返回 `state_conflict`，
  文本会提示重新 `read_canvas` 并带当前 revision；一致后仍以该 revision 调
  `save(base_revision=...)`，所以即便浏览器/其它会话恰好抢先写入，也同样得到
  `state_conflict`，不会覆盖用户编辑。
- 其它写工具（`create_canvas`、`create_node`、`update_node`、`connect_nodes`、`delete_node`、
  `group_nodes`、`ungroup_nodes`）内部都是“load 当前 revision → 改 → save(当次 load 的
  revision)”。工具执行期间若被其它端抢先保存，同样返回 `state_conflict`。
- 工具级错误都是 MCP `result.isError:true` + `structuredContent.error`（`code` / `message`），
  稳定错误码如 `state_conflict`、`invalid_arguments`、`canvas_not_found`、`node_not_found`、
  `invalid_canvas_state`；`content[0].text` 同时带人类可读中文说明。
- 收到 `state_conflict` 后先重新 `read_canvas`，基于最新 revision / 节点 id 再调用一次，
  不要盲重试同一个 `base_revision`。

## 安全与审计

- 只接受 `role=user` 且 `owner_user_id` 非空、账号 active 的用户端 API 密钥；管理员/无 owner 密钥拒绝。
- 每个用户 120 次/分钟（`QINGMENG_CANVAS_MCP_RATE_LIMIT` 可调，超限 HTTP 429）。
- 每次 `tools/call` 都写入用户审计日志，action `user.canvas_mcp.<tool>`，包含 tool / canvas_id / node_id / ok / error（不写提示词正文）。
- 不是代理/SSRF 入口：只操作数据库状态；图片 URL 只允许本站 `/images/`；上传凭据来自 same-site 存储 helper。
- 不对画布之外的数据进行读写；不返回其他用户的任何内容（另一用户的 canvas_id 一律 `canvas_not_found`）。

## 当前范围

状态读写：text/image 节点、group 节点（`group_nodes` 创建 / `ungroup_nodes` 解除）、连线、
参考图上传，以及画布标题 / 背景模式 / 视口（`update_canvas`）。`create_node` 仍只接受
`text` / `image`，不创建视频/音频节点。

**不做** AI 生成（生成仍走页面里已有的 `/api/user/workshop/*` 计费/审核链）、不扣费、
不删除画布、不改 `showImageInfo`。后续可以把 `.gen` 这类生成入口做成显式计费工具，
再单独评审。
