# 用户日志归属：数据设计与回填操作

本页对应后台“用户日志”能力（`GET /api/admin/user-logs`，仅 admin）。

## 数据设计（只增不改）

- 不修改旧表 `call_records` 的列（`create_all` 不会给已有表加列，硬 ALTER 风险高）。
- 新增附属索引表 `call_record_owners`（`services/storage/call_record_repository.py`）：
  - `call_record_id` (PK, = `call_records.id`)
  - `sequence`（与 `call_records.sequence` 相同，用于排序）
  - `owner_user_id`（空 = system / admin / 无 owner 的旧 key）
  - `caller_scope`（`user` | `system`）
  - 索引：`(caller_scope, sequence)`、`(owner_user_id, sequence)`
- `create_all` 在应用启动时会自动创建这张缺失的新表，无需手工迁移。
- 新调用记录写入时：
  - `LoggedCall.log` / `image_task_service._log_call` /
    `editable_file_task_service._log_call` 把 `owner_user_id`、`caller_scope`
    写进 record 的 `detail`；
  - `CallRecordRepository.append` / `append_many` 同步写入 `call_record_owners`。
  - 取值来自认证后的 `identity.owner_user_id`（cookie 创作 identity 的 id 为空，
    但 owner_user_id 是用户 id）；admin 与无 owner 的旧 key 一律
    `owner_user_id=""`、`caller_scope="system"`。绝不使用 `key_name` 猜测。
- 删除/清理记录时同步删除对应的 `call_record_owners` 行。

## API 契约

`GET /api/admin/user-logs`（`require_admin`，非 admin 403，未登录 401）

- 只返回 `caller_scope='user'`（owner 非空）的记录；`/api/logs` 默认返回不变（全量）。
- 返回 `CallSummaryPage` 结构（`items/total/limit/offset/has_more/facets_scope/
  stats_scope/total_scope/facets/stats`），`facets` 与 `stats` 仅统计用户域子集。
- `items` 在 `CallSummary` 基础上带 `user_id` / `user_email`（`CallSummary` 新增
  两个默认空字符串字段，旧 `/api/logs` 不写入时不改变其数据/统计）。
- 查询参数：`type, start_date, end_date, status, endpoint, model, account,
  conversation_id, search, user_id, limit(默认50), offset, include_facets,
  facet_limit(默认200, 0=不限)`。
- 排序与 `/api/logs` 一致：最新的在前；`user_id` 过滤会走
  `(owner_user_id, sequence)` 索引。

## 回填（只读生产由 lead 执行）

回填只使用可验证关系，绝不按 `key_name` 猜：

1. `portal_user_billing_records.call_id` → `user_id`（成功调用、含免费调用的
   zero-amount billing row）；
2. record `detail.key_id` 对应 auth key 的显式 `owner_user_id`（仅 `role=user`
   的 key）；
3. record payload 里已有的 `owner_user_id`（新代码写入的）。

两者冲突 / 都无法映射的记录保持无 owner，只计入 `conflicts` / `unresolved`，
仍只在总 `/api/logs` 可见。

在应用容器里执行（同一 env / `DATABASE_URL`）：

```bash
# 1) 预览（不写库）
python scripts/backfill_call_record_owners.py --dry-run

# 2) 正式回填（幂等，可重复执行；默认每批 500 条）
python scripts/backfill_call_record_owners.py

# 可选：只扫描前 N 条候选，便于分批/观察
python scripts/backfill_call_record_owners.py --limit 2000
```

返回 JSON 字段：`dry_run, scanned, filled, filled_by_payload,
filled_by_billing, filled_by_key, conflicts, unresolved`。

验证：

```bash
curl -H "Authorization: Bearer $ADMIN_KEY" \
  "http://127.0.0.1:3100/api/admin/user-logs?limit=5&user_id=<uid>"
curl -H "Authorization: Bearer $ADMIN_KEY" \
  "http://127.0.0.1:3100/api/logs?limit=1"   # total 不变（全量）
```

回滚：本方案只新增附属表，`DROP TABLE call_record_owners`（或删除回填写入的
rows）即可回到“用户日志为空、总日志不变”的状态；`call_records` 从未被改写。
回填/新增/删除都会改变 `state_fingerprint` 中用户 owner 行数，读缓存自动失效，
不需要重启服务。
