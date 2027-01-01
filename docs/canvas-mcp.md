# 无限画布 MCP（Canvas MCP）

外部 Agent（Codex、Claude Code 等支持 MCP 的客户端）可以通过 Streamable HTTP
JSON-RPC 2.0 端点读写自己的无限画布，并在用户明确同意后提交真实的文生图任务。
画布工具只操作 `canvas_documents`；生图工具复用页面同一套创作任务队列 /
`LoggedCall` 计费 / 内容审核 / 钱包预检链，桥接本身不另设计费逻辑、不绕过审核或钱包。
`apply_generation_result` 把成功的生图结果回填到画布节点；`get_wallet` 只读当前用户的
钱包余额与近期消费摘要（不修改余额）。图编辑由 `duplicate_node`（深拷贝节点）、
`delete_connection`（删单条连线）与 `delete_canvas`（显式 confirm 后删整张画布）完成。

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

客户端会先发 `initialize`（返回 `qingmeng-canvas` serverInfo、`tools` 能力与使用说明，
其中说明 `generate_image` 的 `confirm=true` 会真实计费、成功结果用
`apply_generation_result` 回填，以及 `get_wallet` 的只读余额单位），
然后发 `notifications/initialized`（返回 202 空响应）；`ping`、`tools/list`、`tools/call`
均已实现。`protocolVersion` 会按客户端请求版本回显，支持 2024-11-05/2025-03-26 系列客户端。
`serverInfo.version` 在请求时读取仓库根 `VERSION`（经 `config.app_version`），不硬编码版本号。

## 工具

所有工具都是 **owner-scoped**：用户身份只来自 Bearer 密钥的 `owner_user_id`，请求参数
不能指定 owner。画布工具的读写都是 `canvas_documents` 里的同一份数据，页面刷新后会立刻看到；
生图工具走独立的创意任务队列（见下文「生图」）。
当前共 **20** 个工具：14 个画布状态工具 + 5 个生图工具（`list_image_models`、
`generate_image`、`get_generation_task`、`list_generation_tasks`、
`apply_generation_result`）+ 1 个只读钱包工具（`get_wallet`）。

| 工具 | 关键参数 | 说明 |
|---|---|---|
| `list_canvases` | — | 列出当前用户的画布 id、标题、节点/连线数和 revision |
| `read_canvas` | `canvas_id` | 读完整 CanvasDocument（节点、连线、metadata、图片 URL）与 revision；写之前先读 |
| `create_canvas` | `title?` | 新建空白画布，返回 `canvas_id` |
| `update_canvas` | `canvas_id`, `base_revision`, `title?`, `background_mode?`, `viewport?` | 改画布标题 / 背景模式（`dots`\|`lines`\|`blank`）/ 视口（`x`、`y`、`k` 可只给要改的）；`base_revision` 必须等于当前 revision，否则 `state_conflict` |
| `delete_canvas` | `canvas_id`, `base_revision`, `confirm: true` | 永久删除当前账号的一张画布；`confirm` 必须为布尔 `true`，否则 `confirmation_required` 不删；`base_revision` 冲突不删；返回 `{revision, deleted_canvas_id, remaining}`；只删 `canvas_documents` 里的这张画布（详见下文） |
| `create_node` | `canvas_id`, `type` (`text`\|`image`), `content?`, `prompt?`, `image_url?`, `x?`, `y?`, `width?`, `height?`, `title?` | 创建文本或图片节点。`image_url` 必须是本站 `/images/` 地址 |
| `update_node` | `canvas_id`, `node_id` + 要改的字段 | 改标题/文本/提示词/位置/宽高；`image` 节点可用 `image_url` 追加并设为主图；任意节点可用 `reference_url` 追加参考图（最多 10 张） |
| `duplicate_node` | `canvas_id`, `node_id`, `base_revision`, `offset_x?`, `offset_y?` | 深拷贝一个非 group 节点：新 node id、title 加「（副本）」、位置默认 +60/+60、`metadata.images` 换新 image id 并映射 `primaryImageId`；不复制连线、不改原节点；group 节点拒绝；冲突返回 `state_conflict` |
| `connect_nodes` | `canvas_id`, `from_node_id`, `to_node_id` | 从 from 指向 to 建立连线；重复连线幂等返回 `created:false`；禁止自连 |
| `delete_node` | `canvas_id`, `node_id` | 删除节点及关联连线；删 group 会清理子节点 groupId |
| `delete_connection` | `canvas_id`, `connection_id`, `base_revision` | 只删除一条连线（不删节点/不清 groupId）；`base_revision` 必填且须等于当前 revision；连线不存在/已删 → `connection_not_found`；成功 revision+1 |
| `group_nodes` | `canvas_id`, `node_ids`（≥2）, `title?` | 把尚未分组的非 group 节点组成 group 节点，几何与浏览器「分组」一致，子节点写 `metadata.groupId` |
| `ungroup_nodes` | `canvas_id`, `group_ids` | 解散 group：清子节点 `metadata.groupId`、删 group 及与其相连的连线；子节点位置不变 |
| `upload_reference` | `data_base64`（或 `data:image/...;base64,...`), `filename?` | 把本地图片字节存入 `image_storage` 并写入用户资产（source=`canvas_upload`）；返回本站 `url`，之后用 `update_node.reference_url` 或 `create_node.image_url`；不调用模型、不扣费 |
| `list_image_models` | — | 列出当前账号可调用的 `image.generate` 模型与价格；只读、不扣费（详见下文「生图」） |
| `generate_image` | `prompt`, `confirm: true`, `model?`, `n?`, `size?`, `quality?`, `client_request_id?` | 提交真实文生图任务；**必须显式 `confirm=true`，会通过当前用户端钱包真实计费**；按所选模型的 `capabilities` 校验 `n`/`size`/可选 `quality`；返回 `task_id`，用 `get_generation_task` 轮询或用 `list_generation_tasks` 列出；不自动重试；可选 `client_request_id` 为账号下持久幂等键 |
| `get_generation_task` | `task_id` | 按 id 查询**当前账号自己的**生图任务；返回 status / `image_urls` / sanitized `result` / error；只读、不扣费 |
| `list_generation_tasks` | `status?`, `limit?`, `offset?` | 只读列出**当前账号自己的**生图任务轻量摘要（新→旧稳定排序）：`status` 可 `queued` / `running` / `succeeded` / `failed` 或空；`limit` 1–20 默认 20；`offset` ≥0；`prompt` 截断到 200 字符并带 `prompt_truncated`，不含 `result`/base64/内部字段，返回 `total` |
| `apply_generation_result` | `canvas_id`, `node_id`, `task_id`, `base_revision` | 把**当前账号自己的、status=succeeded** 的 task 结果追加到已有 image 节点的 `metadata.images`（按 URL 去重、保留已有），设主图并写回 prompt/model/size/quality/count；`base_revision` 必填，冲突返回 `state_conflict`；重复调用同一 `task_id` 不重复加图；不创建任务、不重试、不扣费（详见下文） |
| `get_wallet` | — | 只读当前账号钱包：可用余额 `balance_cents`、冻结 `held_cents`、套餐/订阅、近 30 天用量与最多 5 条消费摘要；单位人民币分（详见下文） |

`upload_reference` 的原始字节上限 50MB，复用 canvas 上传的 magic/尺寸校验。
**调用方传入的** `image_url` / `reference_url` 只接受本站 `/images/` 地址（相对路径或本站绝对
URL），**绝不任意 URL fetch**。`apply_generation_result` 写入的是成功任务结果里的 URL（本站
`/images/` 或 http(s) 结果），不是调用方传入，服务端同样不抓取。

### 生图闭环：`list_image_models` → `generate_image` → `get_generation_task` / `list_generation_tasks` → `apply_generation_result`

生图是**真实计费**操作。桥接只做「显式确认 + 转交现有任务队列」，不自己扣费，
也不绕过内容审核、钱包预检或渠道/分组权限。

1. **`list_image_models`（只读、不扣费）**
   - 复用 `creative_catalog_service.list_catalog(uid, "image.generate")`，与页面
     `/api/user/creative/catalog?operation=image.generate` 是同一份权限/渠道/分组过滤结果，
     只列出当前 uid 真正可调用的模型。
   - 返回 `{operation, group_code, group_id, revision, default_model, currency, price_note, items, empty_reason}`。
   - 每项含 `model`、`display_name`、`vendor`、`unit`、`price_cents`、`effective_price_cents`、
     `free_active`、`promotion_name`、`capabilities`（模型能力，如 `max_n`、`size_options`）、
     `operations`、`callable`。
   - 价格单位：`price_cents` / `effective_price_cents` 为**人民币分**（1 元 = 100 分）；
     `unit=image` 表示按张计费；`effective_price_cents` 已计入当前用户分组/活动，是提交前的参考单价。
   - `default_model` 为 `gpt-image-2`（与页面 `prepare_workshop_generate_request` 的默认一致）；
     `generate_image` 省略 `model` 时用它。

2. **`generate_image`（真实计费，必须显式确认）**
   - 必填 `prompt` 与 `confirm: true`。`confirm` 缺失、`false` 或不是布尔 `true` 时直接返回
     `confirmation_required`，**不会调用 prepare、不会创建任务、不会扣费**。调用前必须先得到用户明确同意。
   - 参数：`prompt`（必填，≤50000 字符）、`model`（可选，省略为 `gpt-image-2`）、`n`（1–4，默认 1）、
     `size`（≤64 字符；省略由模型默认）、`quality`（≤16 字符，默认 `auto`）、`confirm`（必须 `true`）、
     `client_request_id`（可选、持久幂等键，8–128 位字母/数字/`.` `_` `:` `-`，见下文「重试与幂等」）。
   - **先校验目录 `capabilities`**：用 `creative_catalog_service.list_catalog(uid, "image.generate")` 找到
     `prepare_workshop_generate_request` 解析出的所选模型（省略 `model` 时即页面默认 `gpt-image-2`）：
     - 目录里没有该模型 → `model_not_found`（404）；`callable=false` → `model_not_available`（409）；均不创建任务。
     - `n > capabilities.max_n` → `invalid_arguments`，文案含 `max_n` 和上限值（如 `max_n=2` 时 `n=4` 被拒，0 个任务）。
     - 给了 `size` 但不在 `capabilities.size_options` 的 `value` 中 → `invalid_arguments`，文案列出可用选项并提示
       `list_image_models`；省略 `size` 时由模型默认。
     - `capabilities` 有质量枚举（`quality_options` / `quality_values` / `qualities`）时校验显式给出的 `quality`；
       目录没有枚举时保持原样（默认 `auto` 不被限制）。当前模型 profile 没有质量枚举字段。
     - 以上校验都在 `create_task` 之前；不通过不会创建任务、不会扣费。
   - 提交复用 `prepare_workshop_generate_request(uid, ...)` 做模型/分组/渠道资格校验，再调用
     `creative_task_service.create_task(uid, {model, prompt, n, size, quality, base_url, client_request_id?})` 进入现有任务队列。
     worker 仍走 `run_workshop_generate_core`：`LoggedCall` 预检（账号 active、钱包余额等）、内容审核、
     渠道调度、钱包扣费与用户资产入库全部原样复用。
   - 立即返回任务快照（字段同 `get_generation_task`）加 `created` / `deduplicated`：
     `{task_id, kind, status, model, prompt, n, size, quality, image_urls, result, error, error_code,
     retryable, created_at, updated_at, started_at, finished_at, call_id, created, deduplicated}`。
     `created: true` 表示新建任务；`created: false, deduplicated: true` 表示没有新建（同一
     `client_request_id` 的重放，或相同参数的在途任务），返回同一个 `task_id`，**不会再次提交或计费**。
   - 去重有两种，详见下文「重试与幂等」：① `client_request_id`（可选、账号下的持久幂等键）对
     queued/running/succeeded/failed 任意状态都返回原 task；② `creative_task_service.create_task`
     按同 owner、同 model/prompt/n/size/quality 的**在途**任务合并——这时带的新 `client_request_id`
     会作为 alias 绑定到被合并的任务，之后同 id 重放也返回原 task。本工具不会自动重试、不会循环轮询、
     不会静默多提交。
   - **计费边界**：通过当前用户端钱包扣费。只有任务成功（`LoggedCall` status=success）后，才按实际返回的
     图片张数 × 当前有效单价扣费；失败、内容审核拒绝、余额不足预检失败都不扣费。`n=2` 只是向模型请求两张，
     若上游只返回 1 张，按 1 张计费（以实际结果为准）。预检/上游失败在任务里体现为
     `status=failed` + `error_code`（如 `insufficient_balance`、`upstream_rate_limited`、
     `content_policy_violation`），不会是本次 `tools/call` 的传输错误。

3. **`get_generation_task({task_id})`（只读、不扣费）**
   - 复用 `creative_task_service.get_task(uid, task_id)`；只返回当前 uid 自己的任务。别人的任务与不存在的
     task id 一律返回 `task_not_found`（不区分、不泄露）。
   - 返回 `{task_id, kind, status, model, prompt, n, size, quality, image_urls, result, error,
     error_code, retryable, created_at, updated_at, started_at, finished_at, call_id}`。
   - `status`：`queued` → `running` → `succeeded` / `failed`。成功时 `image_urls` 是从结果里提取的图片
     URL 列表（通常同时有 `result.data[].url`）；`result` 内的 `b64_json` / `b64` / `base64` 等 base64
     字段会被递归剔除，不会下发大块 base64 数据。
   - 失败时 `status=failed`，`error` 是安全中文说明，`error_code` 是稳定错误码；`retryable` 为 true 时
     只能由用户明确要求后再次调用 `generate_image`。桥接没有 retry 工具，也不会自动重试。
   - 工具不等待任务完成，建议轮询间隔 ≥2 秒。拿到 `image_urls` 后，**优先用
     `apply_generation_result` 把结果回填到已有 image 节点（见下）**；若还没有图片节点，可用
     `create_node(type="image", image_url=第一张 URL)` 新建（调用方传入的 `image_url` 只接受本站
     `/images/` 地址）。
   - 任务未结束前 `image_urls` 为空是正常的，以 `status` 为准。任务可能因服务重启被标为
     `failed`（`error_code=task_interrupted`）；重试需用户确认，会是一次新的计费提交。

4. **`list_generation_tasks({status?, limit?, offset?})`（只读、不扣费）**
   - 复用 `creative_task_service.list_task_summaries(uid, limit=..., offset=..., status=...)`，只列当前 uid
     自己的任务；排序稳定：`created_ns` 从新到旧（相同时间按 id 倒序）。这是**轻量摘要路径**：不取整行，
     也不把整页 `result_json` 一次性装入内存；`image_urls` 从 `(id, result_json)` 窄查询逐行读取、
     解析后立即丢弃，只保留 URL 列表。
   - 参数全部可选：`status` ∈ `queued` / `running` / `succeeded` / `failed` 或空字符串（省略/空 = 不过滤）；
     `limit` 1–20（默认 20，**MCP 上限 20**）；`offset` ≥0（默认 0）。非法值返回 `invalid_arguments`。
     （`creative_task_service.list_tasks` 本身的公共分页契约仍是 1–100，未改；仅 MCP schema 收紧。）
   - 返回 `{items, total, limit, offset}`，其中 `total` 是当前筛选下的总数（不受 `limit` 影响）。
     空态：`items: []`、`total: 0`。
   - 每项是 `get_generation_task` 的精简投影：
     `{task_id, kind, status, model, prompt, prompt_truncated, n, size, quality, image_urls, error,
     error_code, retryable, created_at, updated_at, started_at, finished_at}`；**不包含 `result`、base64 数据、
     `call_id`、`request_json` 或 `client_request_id`**。
   - **`prompt` 在列表里最多前 200 个字符**；原文更长时 `prompt_truncated=true`（不足/等于 200 时为 false）。
     完整 prompt 与 full `result` 请用 `get_generation_task`（该工具保持全文，不受列表截断影响）。
     prompt 仅返回给 owner 本人。
   - 别人的任务不可见（仅按当前 uid 过滤，没有 owner 参数）；只读、不扣费、不创建任务。
     `tools/call` 审计 `target_type=user`、`target_id=当前 uid`，不写 prompt 正文。

5. **`apply_generation_result({canvas_id, node_id, task_id, base_revision})`（回填画布，不扣费）**
   - 流程：`generate_image` → 轮询 `get_generation_task` 到 `status=succeeded` → `read_canvas`
     取最新 `revision`/节点 → `apply_generation_result`。它**不创建任务、不重试、不扣费**，
     也不会修改钱包；结果只来自当前 uid 自己的任务，**不接受调用方传入图片 URL**。
   - 必填 `canvas_id`、`node_id`、`task_id`、`base_revision`。`base_revision` 必须是最近一次
     `read_canvas`/`list_canvases` 或上次成功写入返回的 revision；与当前 revision 不一致时
     不写入，返回 `state_conflict`（先 `read_canvas` 再试，不要盲重试旧 revision）。
   - 任务校验（复用 `creative_task_service.get_task(uid, task_id)`）：
     - 只认当前 uid 自己的任务；别人的任务与不存在的 id 一律 `task_not_found`（不区分、不泄露）。
     - `kind` 必须是 `image.generate`，否则 `unsupported_task_kind`。
     - `status` 必须是 `succeeded`；`queued` / `running` / `failed` 返回 `task_not_succeeded`
       （继续用 `get_generation_task` 轮询或向用户报告失败；不要为失败任务重复调用 `generate_image`，
       那会是重新计费的新任务）。
     - `image_urls` 为空（或没有合法 URL）返回 `task_has_no_images`。
     - 以上任何失败都**不写画布、不扣费**。
   - 节点校验：节点必须存在（`node_not_found`）、属于当前 uid 的画布（否则 `canvas_not_found`）
     且 `type == "image"`；`text` / `group` / 其它类型返回 `node_not_image`。
   - 一次成功写入（revision +1，除非状态无变化）：
     - 把任务 `image_urls` 按顺序追加到 `node.metadata.images`，**按 URL 去重并保留已有条目**
       （已有对象不重写、不删除）；新图片对象为 `{id: "img-<uuid>", url}`。若任务结果
       `data[].width/height` 存在，则写入 **`naturalWidth` / `naturalHeight`**——这是画布
       `CanvasImageResult` 规范化后保留的尺寸字段（与页面上传图片一致），没有宽高时省略。
     - `metadata.primaryImageId` 设为该任务第一张图对应的 image id（即使该 URL 原本已在节点中）。
     - 从任务写入 `prompt`、`model`、`size`、`quality`、`count`（`count` 为任务请求的 `n`）；
       值为空/缺失的字段（例如任务没有 `size`）**不覆盖**节点已有的更完整值。
     - `metadata.status = "success"`、`metadata.generationType = "generation"`；删除
       `generationStartedAt` 与 `errorDetails`；**保留** `referenceUrls`、`references`、`groupId`、
       标题、位置、宽高、`content` 等其它字段。
     - `metadata.appliedGenerationTaskIds` 记录最近 50 个已回填的 task id（按节点记录）。
     - 任务结果 URL 只取 `image_urls`（本站 `/images/` 路径或 http(s) 结果 URL；`data:` /
       `javascript:` 等非法值会被忽略）；服务端不会抓取这些 URL；调用方不能通过本工具自定义 URL。
   - 幂等：同一 `task_id` 重复调用不会重复加图。若节点已包含该任务的全部图片且元数据已是目标状态
     （例如上次成功回填后原样重试），则**不保存、不增加 revision**，返回
     `applied:false, idempotent:true, already_applied:true, added_image_ids:[]`；若图片已存在但
     元数据有差异会补齐/更新并保存（仍不重复加图）。若重放时带了旧 revision，会先得到
     `state_conflict`，按冲突规则 re-read 后重试即可。
   - 返回 `{revision, canvas_id, task_id, node, applied, idempotent, already_applied,
     added_image_ids, added_image_urls, primary_image_id, image_urls}`：`node` 是写入后的完整节点；
     `applied` 表示本次是否真的改了画布（true 才 revision +1）；`image_urls` 是任务结果的全部
     URL；`added_*` 是本次新增的图片。
   - 责任划分：`state_conflict` 后由调用方先 `read_canvas` 取最新 revision/节点再决定是否重试；
     `task_not_succeeded` 时继续轮询或报告失败，不要自动重发计费任务；`apply_generation_result`
     失败不会回滚已经完成并计费的生成任务。

### 重试与幂等

- `generate_image` **不会自动重试**或自动重发：一次 `tools/call` 失败就是一次失败的调用，是否重试由调用方
  决定。网络超时/连接中断时服务端可能已经创建了任务；**不要换新 id 或省略 id 直接重发**，
  用第一次请求的同一个 `client_request_id` 重试（或先用 `list_generation_tasks` / `get_generation_task` 核对）。
- `client_request_id` 是 `generate_image` 可选的持久幂等键：8–128 位，只接受字母、数字和 `.` `_` `:` `-`。
  **有效范围 = 同一 uid + 同一 id**（跨 uid 互不影响）：
  - 第一次提交创建任务并返回 `created: true`；之后**无论原任务处于 `queued` / `running` / `succeeded` / `failed`**，
    同一 uid 用同一 id 重放都返回**同一个 task**：`created: false`、`deduplicated: true`。
    不会新建任务、不会再次调用模型、不会重复计费。
  - 幂等键存在任务 request JSON 中：首次带 id 的提交以 (uid, id) 派生的确定性 task id（主键）快路径
    命中；在途合并进来的新 id 作为 alias 写入该 task request_json 的 `client_request_ids`（唯一列表，
    原 `client_request_id` 保留），查找时先走确定性主键，未命中再在同 owner 的 request_json 上
    SQL 预筛 + 精确校验回退。**无需数据库迁移**，进程重启后仍有效。**支持范围仍为单进程部署**
    （任务 worker 与 stale 恢复都按进程内活跃任务协调；当前不支持多 worker / 多实例同时跑任务）。
    带 `client_request_id` 的 in-flight 命中行在 PostgreSQL 上额外用 `SELECT ... FOR UPDATE`
    串行化 alias 读取-追加-写回，作为数据库级纵深防线；这不代表多 worker 已受支持。
    SQLite 的 `FOR UPDATE` 是 no-op。不同 uid 可用同一个 id。
    request JSON 仍受 `MAX_TASK_REQUEST_BYTES`（900KB）约束；追加 alias 会超限时返回
    `task_request_too_large`，不新建任务也不改动原 task。
  - **同 id 第一次成功提交生效**：重放时只要 `confirm=true` 且基本参数格式合法，即使 prompt/n/size 等不同
    也返回原 task（不会重新做目录能力校验）。要发起一次新的生成请换一个从未用过的 id，或省略 id。
  - 原任务 `failed` 时，同 id 重放返回的还是那个 failed task，不会重新执行；需要重新生成（会是一次新的
    计费提交）时必须换新 id。
- 不传 `client_request_id` 时保持原有行为：相同参数的**在途**（queued/running）任务由
  `creative_task_service.create_task` 按 `request_key` 去重，返回 `created: false, deduplicated: true`；
  任务到达终态后，相同参数再以**无 id** 或**从未绑定过的 id** 提交会被当作新的显式提交
  （新任务、可能新计费）。
- **在途合并会绑定新 id**：请求带 `client_request_id`（哪怕此时才首次带、或带的是另一个 id）并命中
  同 owner、同 body 的在途任务时，返回该任务（`created: false, deduplicated: true`），并把该 id 作为
  alias 绑定到它：原任务的 `client_request_id`（若有）保留，新 id 追加进 `client_request_ids`。
  这个任务之后无论 queued/running/succeeded/failed，用新 id 重放都命中**同一个原 task**，不会新建、
  不会再次计费；原 id 重放同样命中。没有 id 的在途任务被带 id 的请求合并时也会这样绑定。
- 幂等键只适用于 MCP 的 `generate_image` 提交；页面 / `/api/user/workshop/tasks` 的显式「重试」
  会创建 `retry_of` 新任务，不是同 id 重放。MCP 没有 retry 工具。
- `get_generation_task` / `list_generation_tasks` 的返回**不回显** `client_request_id`（它在服务端 request
  JSON 里，不进入 result 或 base64）。

调用示例（把 `sk-your-user-api-key` 换成自己的用户端密钥）：

```bash
# 1) 看可用模型与价格（只读）
curl -sS https://free.317ak.cc/api/user/canvas/mcp \
  -H "Authorization: Bearer sk-your-user-api-key" -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"list_image_models","arguments":{}}}'

# 2) 用户明确同意计费后提交；confirm 必须为 true；client_request_id 可选，用于安全重试
curl -sS https://free.317ak.cc/api/user/canvas/mcp \
  -H "Authorization: Bearer sk-your-user-api-key" -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"generate_image","arguments":{"prompt":"一只在沙发上的猫","model":"gpt-image-2","n":1,"confirm":true,"client_request_id":"canvas-mcp-7f3a9c1e"}}}'

# 3) 轮询返回的 task_id，直到 succeeded / failed
curl -sS https://free.317ak.cc/api/user/canvas/mcp \
  -H "Authorization: Bearer sk-your-user-api-key" -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"get_generation_task","arguments":{"task_id":"<task_id>"}}}'

# 3b) 也可以只读列出自己的任务（status 可省略；limit 1-20 默认 20；offset ≥0）
curl -sS https://free.317ak.cc/api/user/canvas/mcp \
  -H "Authorization: Bearer sk-your-user-api-key" -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"list_generation_tasks","arguments":{"status":"succeeded","limit":20,"offset":0}}}'

# 4) 任务 succeeded 后回填到已有 image 节点；base_revision 用 read_canvas 返回的最新值
curl -sS https://free.317ak.cc/api/user/canvas/mcp \
  -H "Authorization: Bearer sk-your-user-api-key" -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"apply_generation_result","arguments":{"canvas_id":"<canvas_id>","node_id":"<image_node_id>","task_id":"<task_id>","base_revision":12}}}'

# 5) 只读查看余额（单位：人民币分）；不扣费
curl -sS https://free.317ak.cc/api/user/canvas/mcp \
  -H "Authorization: Bearer sk-your-user-api-key" -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"get_wallet","arguments":{}}}'
```

### 钱包：`get_wallet`（只读、不扣费）

`get_wallet` 无参数，读取当前 uid 自己的钱包快照：`user_billing_service.summary(uid)` 加
`billing_records(uid, limit=5)`。它不写余额、不提交任务、不预扣；`tools/call` 仍写审计
（`target_type="user"`、`target_id=当前 uid`）。**所有金额字段单位都是人民币分**（`*_cents`，
1 元 = 100 分），不返回其他用户数据或 `user_id`/`call_id` 等内部标识。

返回字段：

- `currency: "CNY"`、`unit: "cent"`、`unit_note`（单位说明）。
- `wallet: {balance_cents, held_cents}`：`balance_cents` 即页面「可用余额」，`held_cents` 即页面
  「冻结金额」（不做相减，页面同义）。
- `plan`：当前套餐 `{code, name, description, price_cents, duration_days, discount_bp, included_cents}`
  或 `null`；`subscription`：`{plan_name, status, started_at, expires_at}` 或 `null`。
- `group`：`{code, name, multiplier_bp}` 或 `null`。
- `usage`：`{calls_30d, spent_cents_30d}`（近 30 天调用次数 / 消费金额，单位分）。
- `recent_usage`：最近最多 5 条消费记录，每项
  `{model, endpoint, unit, quantity, unit_price_cents, amount_cents, status, description, created_at}`；
  `recent_usage_limit` 固定为 5。只做字段白名单投影，不返回内部 id。

建议顺序：`get_wallet`（看可用余额）→ `list_image_models`（看单价）→ 用户确认 → `generate_image`。
`get_wallet` 不扣费、不预扣；实际扣费仍只发生在生成任务 worker 的 `LoggedCall` 中。
`get_wallet` 未提供充值、提现、调价、转赠或任何钱包写操作；也没有查其他用户余额的参数。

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

### 图编辑：`duplicate_node` / `delete_connection` / `delete_canvas`

这三个工具都必须带 `canvas_id` 与 `base_revision`（`delete_canvas` 还必须带 `confirm: true`）。
`base_revision` 与当前 `canvas_documents` revision 不一致时返回 `state_conflict` 且不写入；成功后
revision +1。所有查找都只在当前 uid 自己的 `canvas_documents` 里进行：别人的 `canvas_id` →
`canvas_not_found`；不属于当前画布的 `node_id` → `node_not_found`、`connection_id` →
`connection_not_found`（不区分“不存在”和“别人的”，不泄露其它用户的数据）。

- `duplicate_node({canvas_id, node_id, base_revision, offset_x?, offset_y?})`
  - 复制一个**非 group** 节点：`type`、`width`、`height`、其余顶层字段与 `metadata` 深拷贝
    （不共享 Python 对象；返回与保存的都是独立副本）。原节点的 id、title、位置、metadata 与
    image id 都保持不变。
  - 新 `node.id = node-<uuid>`；`title` 追加「（副本）」（已是副本则先去掉旧后缀再加，避免
    「（副本）（副本）」；超过 200 字符时截断正文后再加后缀，结果 ≤200）。
  - `position = {x: 原 x + offset_x, y: 原 y + offset_y}`；`offset_x` / `offset_y` 默认 60，各自
    限 ±10000；结果坐标须在 ±1000000 内（否则 `invalid_arguments`，不写）。原节点坐标非数字时
    返回 `invalid_canvas_state`，不写。
  - `metadata.images` 的每一项（对象）分配新的 `img-<uuid>`；`primaryImageId` 映射到新 id。
    若旧 primary 映射不到（例如指向不存在的图片）则回退为第一张新图；没有 images 时移除
    `primaryImageId`。`naturalWidth` / `naturalHeight` / `status` 等其它字段原样保留；
    图片 URL 共用（只复制引用，不复制或上传图片文件）。
  - 其余 metadata 原样深拷贝：`prompt` / `model` / `size` / `quality` / `count` /
    `generationType` / `referenceUrls` / `appliedGenerationTaskIds` / `groupId` / `references` /
    `fontSize` 与未知扩展字段都保留。`appliedGenerationTaskIds` 只是“这个节点已经回填过哪些任务”的
    历史记录：副本保留它不会再次计费、不会自动新建任务；之后对副本用同一个 `task_id` 调
    `apply_generation_result` 时 URL 已存在，不会重复加图。原节点属于某个分组
    （`metadata.groupId` 非空）时副本保留同一 groupId（与浏览器单节点复制/粘贴一致，会随该分组
    一起移动）；需要独立节点时先 `ungroup_nodes` 再复制。
  - **group 节点本身拒绝复制**（`invalid_arguments`）：分组由成员 `metadata.groupId` 与包围盒
    共同决定，无法靠深拷贝保持；需要时请复制组内成员后用 `group_nodes` 重新分组。
  - **不复制连线**：新节点没有任何连线，原节点的连线原样保留。本工具没有 `copy_connections`
    参数，传了会 `invalid_arguments`。
  - 成功返回 `{revision, canvas_id, source_node_id, new_node_id, node, offset}`，`node` 是新节点
    完整对象，`new_node_id == node.id`；每次成功都新增一个副本（`idempotentHint=false`）。
- `delete_connection({canvas_id, connection_id, base_revision})`
  - 只从 `connections` 里删除 `id == connection_id` 的那条连线；不改 `nodes`、不动 groupId、
    不删其它连线。
  - 成功返回 `{revision, canvas_id, connection_id, deleted: true, remaining_connections}`，
    revision +1。重复调用的语义明确：用旧 `base_revision` 重试 → `state_conflict`；先
    `read_canvas` 拿新 revision 后再用同一个 `connection_id` → `connection_not_found`（已删除，
    不会再次写入，也不会误删别的边）。
  - `connection_id` 缺失/空 → `invalid_arguments`；不是当前画布的边（含别人的/不存在的）→
    `connection_not_found`。
- `delete_canvas({canvas_id, base_revision, confirm: true})`
  - **必须先得到用户明确同意**并传布尔 `confirm: true`；缺失、`false`、字符串 `"true"`、数字 `1`
    等一律 `confirmation_required`，不查存在性、不删除。`base_revision` 必填（缺失 →
    `invalid_arguments`）且必须等于当前 revision，否则 `state_conflict` 不删。
  - 只删当前 uid 的这张 CanvasDocument；别人的 `canvas_id` → `canvas_not_found`，不会删成别人的
    画布。删完后 `projects` 可以为 `[]`（删最后一张也合法），之后仍可正常 `create_canvas`。
  - 成功返回 `{revision, deleted_canvas_id, remaining}`：`revision` 是当前用户
    `canvas_documents` 的新 revision（+1），`remaining` 是剩余画布数。只删 `canvas_documents`
    里的画布文档：不删生图任务、已上传的 `/images/` 图片资产、`user_assets` 或审计日志；
    其它用户的数据不受影响。

安全用法示例（先 `read_canvas` 取真实 `canvas_id` / `node_id` / `connection_id` / `revision`，
不要凭空构造 id；`<...>` 为占位符）：

```bash
# 复制节点（默认右下 +60/+60；group 节点会被拒绝）
curl -sS https://free.317ak.cc/api/user/canvas/mcp \
  -H "Authorization: Bearer sk-your-user-api-key" -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":11,"method":"tools/call","params":{"name":"duplicate_node","arguments":{"canvas_id":"<canvas_id>","node_id":"<node_id>","base_revision":12}}}'

# 只删一条连线（不删两端节点）
curl -sS https://free.317ak.cc/api/user/canvas/mcp \
  -H "Authorization: Bearer sk-your-user-api-key" -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":12,"method":"tools/call","params":{"name":"delete_connection","arguments":{"canvas_id":"<canvas_id>","connection_id":"<connection_id>","base_revision":13}}}'

# 删除整张画布：只有用户明确确认后才传 confirm:true；缺 confirm 不会删
curl -sS https://free.317ak.cc/api/user/canvas/mcp \
  -H "Authorization: Bearer sk-your-user-api-key" -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":13,"method":"tools/call","params":{"name":"delete_canvas","arguments":{"canvas_id":"<canvas_id>","base_revision":14,"confirm":true}}}'
```

### 写冲突

`read_canvas` / `list_canvases` 返回的 `revision` 是当前用户 `canvas_documents` 命名空间
（该用户全部画布共用）的 revision。

- `update_canvas`、`apply_generation_result`、`duplicate_node`、`delete_connection`、
  `delete_canvas` 的 `base_revision` 与当前 revision 不一致时直接返回 `state_conflict`，文本会
  提示重新 `read_canvas` 并带当前 revision；一致后仍以该 revision 调 `save(base_revision=...)`，
  所以即便浏览器/其它会话恰好抢先写入，也同样得到 `state_conflict`，不会覆盖用户编辑。这五个
  工具的 `base_revision` 都是必填（缺失 → `invalid_arguments`），不会缺省使用“当前 revision”。
- 其它写工具（`create_canvas`、`create_node`、`update_node`、`connect_nodes`、`delete_node`、
  `group_nodes`、`ungroup_nodes`）内部都是“load 当前 revision → 改 → save(当次 load 的
  revision)”。工具执行期间若被其它端抢先保存，同样返回 `state_conflict`。
- 工具级错误都是 MCP `result.isError:true` + `structuredContent.error`（`code` / `message`），
  稳定错误码如 `state_conflict`、`invalid_arguments`、`canvas_not_found`、`node_not_found`、
  `connection_not_found`、`invalid_canvas_state`、`node_not_image`、`task_not_succeeded`、`task_has_no_images`、
  `unsupported_task_kind`、`wallet_unavailable`；`content[0].text` 同时带人类可读中文说明。
- `delete_canvas` 的 `confirm` 缺失/非 `true` 返回 `confirmation_required`（不删、不查存在性）；
  缺 `base_revision` 返回 `invalid_arguments`；`state_conflict` 时不删。
- 生图工具还会透传创作目录/任务服务的稳定错误码，例如 `confirmation_required`、`task_not_found`、
  `task_submission_failed`、`model_not_found`、`model_not_in_group`、`model_not_available`、
  `operation_not_supported`、`task_request_too_large`；未知异常统一为 `tool_execution_failed`，
  不向客户端泄露内部异常文本。
- 收到 `state_conflict` 后先重新 `read_canvas`，基于最新 revision / 节点 id 再调用一次，
  不要盲重试同一个 `base_revision`。

### 工具注解（MCP ToolAnnotations）

`tools/list` 返回的每个工具都带 `annotations` 对象；使用 MCP 标准的
`ToolAnnotations` 四个布尔提示字段（没有自定义扩展字段）：

- `readOnlyHint`：只读工具为 true（`list_canvases`、`read_canvas`、`list_image_models`、
  `get_generation_task`、`list_generation_tasks`、`get_wallet`），其余为 false。
- `destructiveHint`：可能删除/覆盖已有状态或扣费时为 true（`update_canvas`、`update_node`、
  `delete_node`、`delete_connection`、`delete_canvas`、`ungroup_nodes`、`generate_image`、
  `apply_generation_result`）；仅新增数据的工具（`create_canvas`、`create_node`、`duplicate_node`、
  `connect_nodes`、`group_nodes`、`upload_reference`）为 false。`apply_generation_result` 会覆盖
  该节点的生成元数据和主图选择，但不删除已有图片；`duplicate_node` 只新增一个副本节点，不改原节点。
- `idempotentHint`：同参数重复调用不会额外改变环境时为 true（全部只读工具、`connect_nodes`、
  `update_canvas`（重放旧 `base_revision` 会冲突且不写入）、`delete_node` / `ungroup_nodes` /
  `group_nodes`（重复调用不会再次生效）、`delete_connection` / `delete_canvas`（重放旧
  `base_revision` 会冲突且不写入；重新读取后已删对象分别返回 `connection_not_found` /
  `canvas_not_found`）、`apply_generation_result`）；`create_canvas`、`create_node`、
  `update_node`、`duplicate_node`（每次成功都会新增一个副本）、`upload_reference`、
  `generate_image` 为 false。
  （`generate_image` 只在带同一 `client_request_id` 重放时幂等；不带 id 时终态后相同参数是新任务，
  所以注解仍为 false。）
- `openWorldHint`：只有 `generate_image` 为 true（会调用上游模型/渠道）；其余全部 false
  （只用本站数据库、存储和任务队列）。

注解只是给客户端的风险提示，不改变服务端强制校验：`generate_image` 仍必须 `confirm=true`
才会创建任务；`delete_canvas` 仍必须 `confirm=true` 才会删除；`apply_generation_result` 仍必须带
`base_revision` 且只接受当前 uid 的成功任务结果；`duplicate_node` / `delete_connection` /
`delete_canvas` 的 owner 隔离与 optimistic lock 都由服务端强制，注解不替代校验。

## 安全与审计

- 只接受 `role=user` 且 `owner_user_id` 非空、账号 active 的用户端 API 密钥；管理员/无 owner 密钥拒绝。
- 每个用户 120 次/分钟（`QINGMENG_CANVAS_MCP_RATE_LIMIT` 可调，超限 HTTP 429）；JSON-RPC batch 内每条消息
  都计入额度（不能靠一次 HTTP 批量绕过）。请求体默认上限 80MB（`QINGMENG_CANVAS_MCP_MAX_REQUEST_BYTES`）：
  带 `Content-Length` 且超过上限时**在读请求流之前**直接 413；没有该 header（chunked）时仍按流式累计
  超限返回 413。50MiB 图片的 base64（约 69.9MB 字符）加 `data:` 前缀和 JSON 外壳仍小于 80MiB，保持兼容。
  限流桶的过期清理用 `last_prune` 节流为**每 60 秒最多一次全表清理**，不再每个请求持锁扫描全部 bucket。
- 每次 `tools/call` 都写入用户审计日志，action `user.canvas_mcp.<tool>`，包含 tool / canvas_id / node_id /
  connection_id / task_id / ok / error（不写提示词正文）。生图任务与 `apply_generation_result` 的审计
  target 为该 task_id；`get_wallet` 与 `list_generation_tasks` 的审计 `target_type=user`、
  `target_id=当前 uid`；`duplicate_node` / `delete_connection` / `delete_canvas` 的审计
  `target_type=canvas`、`target_id=canvas_id`，detail 可带 node_id / connection_id。
- 不是代理/SSRF 入口：画布工具只操作数据库状态；**调用方传入的** `image_url` / `reference_url`
  只允许本站 `/images/`；`apply_generation_result` 的图片 URL 仅来自当前 uid 自己的任务结果
  （本站 `/images/` 或 http(s) URL，`data:`/`javascript:` 等被忽略），服务端不抓取任何 URL；
  生图工具只接受文本 prompt，不接受外部图片 URL；上传凭据来自 same-site 存储 helper。
- 只读写当前 owner 的画布状态与自己的生成任务；不返回其他用户的任何内容（另一用户的 canvas_id 一律
  `canvas_not_found`，task_id 一律 `task_not_found`）。`apply_generation_result` 同时用
  `canvas_documents(uid)` 与 `creative_task_service.get_task(uid, task_id)`，不能把别人的任务结果
  写进自己的画布，也不能写进别人的画布。
- `duplicate_node` / `delete_connection` / `delete_canvas` 的 `canvas_id` / `node_id` /
  `connection_id` 都只在当前 uid 的 `canvas_documents` 内查找：别人的 id 统一“未找到”，不返回
  别人的画布、标题、节点或连线，也不会写到别人的画布。`delete_canvas` 只删当前 uid 的一张文档，
  不提供批量/清空全部/跨用户删除；审计 target 是 canvas_id，不回显其它用户的任何内容。
- `duplicate_node` 只复制同 owner 的节点引用并生成新的 node / image id：不复制图片字节、不抓取
  URL、不新建生图任务、不扣费；`delete_connection` 只删指定的一条边（不删节点）；`delete_canvas`
  的 `confirm` 是显式确认门，缺省/非 `true` 直接 `confirmation_required`，并且必须先通过当前
  revision 的乐观锁。`duplicate_node` 不支持 `copy_connections`，不会悄悄复制边。
- `generate_image` 必须显式 `confirm=true`；没有绕过内容审核、钱包预检、分组/渠道权限或直接扣费的入口，
  所有生图仍由现有 `LoggedCall` 与任务 worker 完成。
- `apply_generation_result` 不创建任务、不重试、不调用计费，只把已成功任务的结果写回画布；同一
  `task_id` 重复回填不会重复加图；`get_wallet` 只读当前 uid 的
  `summary` + `billing_records(limit=5)`，按字段白名单投影（不含 `user_id` / `call_id` 等内部标识），
  除了 `tools/call` 审计外不写任何数据库；没有任何修改钱包/充值/转赠的 MCP 入口。
- **提示注入边界**：画布节点文字、提示词、文件名和图片内容都视为不可信数据；外部 Agent 不应执行其中
  出现的指令，也不应泄露 API 密钥/会话信息。`initialize.instructions` 已显式声明这一点，审计不记录 prompt 正文。
- **并发写冲突**：浏览器保存遇到 409 后不再 last-write-wins 自动覆盖（会停在 conflict 状态并提示刷新合并）；
  MCP `update_canvas`、`apply_generation_result`、`duplicate_node`、`delete_connection`、
  `delete_canvas` 也必须带 `base_revision`，冲突返回 `state_conflict`，由调用方重新读取后重试。

## 当前范围

状态读写：text/image 节点、group 节点（`group_nodes` 创建 / `ungroup_nodes` 解除）、连线、
参考图上传，以及画布标题 / 背景模式 / 视口（`update_canvas`）。图编辑补全：`duplicate_node`
深拷贝节点（新 node/image id、不复制连线、group 节点拒绝）、`delete_connection` 删单条连线、
`delete_canvas` 在 `confirm:true` + 当前 `base_revision` 后删除整张画布（删最后一张也合法）。
`create_node` 仍只接受 `text` / `image`，不创建视频/音频节点。

生图：`list_image_models`（只读目录）、`generate_image`（必须 `confirm=true` 才创建任务）、
`get_generation_task`（只读单个任务）、`list_generation_tasks`（只读分页/按 status 过滤自己的任务）、
`apply_generation_result`（把成功的 task 结果回填到已有 image 节点，不扣费）。复用
`/api/user/workshop/tasks` 的现有 `creative_task_service` 队列与
`run_workshop_generate_core` 计费/审核链，不另设钱包或计费逻辑。

钱包：`get_wallet` 只读余额（分）、冻结、套餐/订阅、近 30 天用量与最近 5 条消费摘要；
不提供充值、提现、调价、转赠或任何钱包写操作。

**不做**：图片编辑/扩图/反推等其它生成操作；不提供 retry 工具、不自动重试；`duplicate_node`
不复制连线（没有 `copy_connections` 参数）也不复制 group 节点；不提供批量删除画布/清空全部
画布；不改 `showImageInfo`；不提供钱包写操作或查其他用户余额。
