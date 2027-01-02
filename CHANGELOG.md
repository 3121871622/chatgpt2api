# 更新日志

> 倾梦GPT绘画企业级百万号池系统 · 独立二开维护
> 版本规则：从 1.0.0 起 —— 日常新增功能、优化、修复 → 递增**小版本号**（1.0.0 → 1.0.1 → 1.0.2 …）；
> 架构级改造、不兼容变更等**大更新** → 递增**大版本号**（1.0.x → 2.0.0）。
> 每次改动都必须在下方新增条目，不允许只改代码不记日志。

> 更新时间精确到分钟；历史条目按镜像构建时间回填，缺少构建记录的旧版本分钟位记为 00:00。
> 版本号更正（2026-12-26）：此前误记的 1.2.0 / 1.2.1 分别更正为 **2.0.0 / 2.0.1**。旧 Docker 镜像 tag 保留作历史备份，并补 2.0.0 / 2.0.1 别名。

## [2.8.59] 2027-01-03 00:37 — QA257 P2 清零 + account_lock 持久化去锁 + Canvas 对齐/等距 + 登出清理全量登记

### Changed

- `services/account_service.py`：线上 2.8.58（8.5k 账号 / PostgreSQL）在图片慢流集中收尾时出现 account_lock 慢等待突发；根因是 `_apply_image_result` 持 account + image 锁执行全池 diff 与 `storage.mutate_accounts` 往返。新增 FIFO 写闸门 `_write_gate`，全部 15 处账号写路径统一 `write_gate → account → image_slot` 顺序；`_mutate_accounts_storage(release_lock=True)` 仅在非凭据运行态写的 `storage.mutate_accounts` 往返期间释放 `_lock`（gate 全程持有，finally 重取）；`_save_accounts(tokens=...)` 只 diff/upsert 目标行，不再在锁内扫 8.5k 池。`_apply_image_result` 的槽释放/配额/健康度/selection-index 更新与 `notify_all` 仍在 gate + account + image 内原子完成，退出两锁后再持久化并重读 persisted 行；凭据刷新/轮换、增删、批量与 invalid-token 等结构性写路径继续锁内 commit，保持提交前不可见。新增 `account_write_gate_slow` 慢日志事件。基准（8.5k 池，SQLite + 注入 20/80ms 写延迟模拟 PG 提交串行）：80ms 场景 slow_waits 45→0、max_wait 2338ms→2–3ms；20ms 场景 max_wait 794ms→3–4ms，`get_account` p99 ≤0.6ms；6 组基准 persisted_missing/wrong_success 均为 0。生产 PostgreSQL 延迟分布仍需上线后观察。
- `web-vue/src/user/creativeStorage.ts`：`KLONG_SESSION_FOLDERS_KEY` 移入 creativeStorage 并登记 `LEGACY_CREATIVE_STORAGE_KEYS`，`klongSessionFolders.ts` 改为引用并 re-export（无循环依赖）。登出清理补齐 6 个此前遗漏的 per-uid key：Klong 会话文件夹、Klong 提示词收藏、创意工坊收藏、Canvas 生成偏好、Canvas 文档、Canvas 409 冲突恢复稿；注册表共 18 个 key，`creativeStorage.test.mjs` 扫描 `src/**` 的 `qm_*_vN` 字面量防止后续漏登记。
- `services/model_profile_service.py` / `services/creative_catalog_service.py`：`capability_candidates`、`effective_capabilities_from_rows`、`get_capabilities_map` 统一处理 raw / `split_image_model` base / `auto → gpt-image-2` / casefold；`get_capabilities_map` 改为按候选 casefold 的 `WHERE lower(trim(model)) IN (...)` 定点查询（保留重复行 explicit false 胜出与首候选字段继承，无缓存）。`resolve_for_invoke` 返回 effective capabilities 并带内部 `capabilities_effective` 标记；`list_catalog` 单次候选查询解析全目录能力。`api/user_workshop.py` mask 门禁只在 `capabilities_effective=True` 时信任 `supports_mask`，否则回退 `_model_supports_mask(model)`；请求内 import 上移。portal 带 mask 别名请求由 3 条 capability SQL 降为候选 1 条 + PK 1 条，full_scan 0。

### Fixed

- **QA257 P2-1**：base `codex-gpt-image-2` 的 `supports_mask=false` 现在对 `plus-/team-/pro-` 前缀与大小写别名、`auto` 同样反映在 `list_catalog` / `resolve_for_invoke` 的 capabilities 中；GenBox AI 消除与 Canvas 局部重绘不再展示必被服务端 400 的别名模型。原有 API-key/portal mask 门禁（400 `mask_not_supported`、0 上游/0 扣费）与显式 true 放行保持。
- **QA257 P2-2**：`GenBoxEditView.vue` 版本区 AI 消除改为 `genboxEraseSwitchVersionSource` 先校验 URL → fetch → image 类型/≤50MB → File，成功后才 `useAsSource`/打开编辑器；404/500/非图片/超限/网络失败只报错，当前底图、prompt、批注与 undo/redo 均保留；编辑器复用已取 File 不二次 fetch；预取期间禁用生成/清除/重新涂抹/开始消除，`isCurrent`/`canCommit` 丢弃过期结果。
- **QA257 P2-3**：显式登出 `purgeCreativeStorageForUser(uid)` 现在清除当前 uid 的全部 18 个创意存储桶（URL 编码 uid；其他 uid、未登记 key 与 legacy 非 scoped key 不受影响）；登出后纯本地数据（收藏/文件夹/偏好/冲突草稿等）不再残留。
- **QA257 P2-4**：`api/image_tasks.py` 的 mask helper 改为单次 effective capability 调用；`api/user_workshop.py` 移除请求内 import 与按候选重复查询，masked portal 别名请求最多一次候选 capability 读取。
- **QA258 P2-1**：`canvas/arrange.ts` 等距分布在自由空间不足（`gap < 0`，重叠/混合尺寸）时返回 no-op 与 `blockedReason:'insufficient-space'`，不再把中间节点移到末节点之外；`CanvasWorkbenchView` 显示中文错误 toast、关闭面板并恢复焦点，不写 doc、不入 undo、不触发保存；补 500/50/10 与 1000/50/50 两组回归。
- **QA258 P2-2/P2-3**：旧 profile service 仅实现 `get_detail` 时 `capabilities_effective=false`，portal mask 门禁回退 `_model_supports_mask(model)`，不会因默认 `supports_mask=true` 放行别名；补 2 个注入式回归（仍 400/0 上游/0 扣费）。`get_capabilities_map` 定点查询避免将全表行读入 Python（full_scan=0）。

### Added

- **Canvas 选中节点对齐与等距分布**：新增 `web-vue/src/user/canvas/arrange.ts`（`arrangeableNodeIds` / `alignNodes` / `distributeNodes`）；选中工具栏新增「对齐 ▾」弹出面板，≥2 个顶层节点可左/水平居中/右/上/垂直居中/下对齐，≥3 个可水平/垂直等距（首尾不动、等间隙、像素取整）；选中分组作为单个单元，组内子节点按同一 dx/dy 随动，组内相对位置、parentId、连线、选择与其他节点不变；面板 Teleport 定位、键盘方向键/Home/End/Esc/外部点击/焦点返回、390px 视口内 clamp、10px 字号（type scale 内）、移除语义不符的 `aria-haspopup`；操作走现有 undo/redo 与 600ms 防抖保存，无网络/模型/扣费。
- **测试**：新增 `tests/test_account_lock_persistence_offload.py`（6 并发/锁外持久化/回滚/行子集/冲突重试）、`tests/test_catalog_alias_mask_capabilities.py`（13 别名/门禁/旧 profile 回退/查询计数）、`web-vue/src/user/canvas/arrange.test.mjs`（27）、`arrangeViewSfc.test.mjs`（9）、`web-vue/src/user/creativeStorage.test.mjs`（8）；扩充 `genboxErase.test.mjs` 运行时失败/切源用例与 alias mask gate 测试。`web-vue/package.json` 的 `test:unit` 30→33 个脚本。

### Verification

- `pytest -q -p no:cacheprovider`（最终工作树）：**1652 passed, 1 skipped in 192.76s**（skip 为既有 console assets not built）；`tests/test_api_smoke.py::test_changelog_endpoint` 通过。
- `node` test:unit 33/33 逐条通过（原 30 + `arrange.test.mjs` 27、`arrangeViewSfc.test.mjs` 9、`creativeStorage.test.mjs` 8；`genboxErase.test.mjs` 新增 8 个运行时失败/切源用例；`creativeStorage.test.mjs` coverage guard 扫描 18 个 `qm_*_vN` 全部登记）；`npx tsc --noEmit`、`npm run build`（icons:check + tsc + admin/user vite build）通过。
- QA258 只读审查：P0=0、P1=0、P2=4（Canvas 负自由空间、旧 profile 门禁回退、capability 全表读、ignored 新测试）；前 3 项已修复并复核通过，2 个新 pytest 文件在本提交中 `git add -f` 入库。账号锁专项静态/并发审计未发现 P0/P1；6 组回归基准（8.5k 池/注入 20–80ms 写延迟）persisted_missing=0、wrong_success=0。
- 2.8.59 真实浏览器（Edge + SSH 隧道，测试账号与数据已清理）：`/version`=2.8.59；Canvas 选中工具栏「对齐」面板键盘首焦点=左对齐、方向键移至水平居中、Esc 关闭并回焦触发按钮；选中「分组 + 左侧节点」左对齐后组 x=300→60（dx=-240），两个子节点 x 同步 -240、y 不变，未选中节点位置不变；撤销后组恢复 x=300；选中 3 个顶层单元（60/300/1200）水平等距后为 60/510/1200（相邻 gap 均 110px），组随动 +210、组内相对位置不变；390px 视口 panel rect left=8/right=240、`scrollWidth=390` 无横向溢出；0 JS 异常、0 console error。截图 `migration_20261220/verify_259_canvas_align_1440.png`、`verify_259_canvas_align_390.png`，日志 `verify_259_align.log`。`/` 404、`/user` 200、`/api/user/auth/config` 200；`/user` auth config 与 `/status` 正常。
- 最终镜像 `qingmeng/qingmeng-gpt:2.8.59` digest `sha256:89d009a258c63cfb7408692a8043bcc6f4ac7bc572140e9e5abf3a92e9893926`，容器 healthy，`/version` 2.8.59；DB 快照 `/root/qingmeng_before_339.sql.gz` 35,507,165 B（`gzip -t` 通过、`/root/qm_pgdump_202.err` 为空），backup tag `qingmeng/qingmeng-gpt:2.8.59-pre-210-20270102-163655`；候选包 44,610,877 B、SHA256 `E2166295D64C53AF7FC9F103FBCD6D4D4440E8745DECB0CC57517F433A263E92`。

### Compatibility / Migration

- 无数据库 schema 或 HTTP 响应破坏性变更；capability 解析新增的 `capabilities_effective` 为内部 resolve 决策字段，HTTP 路由元数据不暴露；旧 profile 注入路径回退到共享 mask helper。`/api/user/pricing` 仍沿用精确 `get_detail` capabilities，不在本次目录/消除能力修复范围内。
- 登出清理范围新增 6 个 per-uid 本地 key：显式登出后这些本地数据（文件夹/收藏/偏好/Canvas 文档与未解决 409 冲突恢复稿）不保留；服务端已保存的 Canvas/画布库数据会在重新登录后从服务端加载。需要跨登出保留的本地草稿应显式导出。
- 新增账号写路径不变量：任何会修改 `_accounts` 的新代码必须先获取 `_write_gate` 再获取 `_lock`（`_mutate_accounts_storage(release_lock=True)` 会断言 gate 归属）；读者路径不取 gate。`account_lock_slow` 与新 `account_write_gate_slow` 需在上线后一并观察。

## [2.8.58] 2027-01-02 01:45 — Canvas 生成偏好/前后对比/蒙版锁区 + Klong 提示词分类 + 全站拖入图片 + GenBox 扩图跟手

- **Canvas 生成偏好（GN-11）**：新增按 uid 的 `qm_canvas_generation_prefs_v1@uid`（creativeStorage，坏 JSON/坏字段容错）；`CanvasGenerationPreferences = {useLast,last:{model,size,count,quality}}`。`openGenerator` 非 retry 且新节点无 metadata.model/size/count/quality 时，若开启「新节点沿用上次成功生成参数」则用 last：模型不存在→items[0]、尺寸不在 capabilities→size_options[0]、count clamp 1..4/max_n、quality 白名单；已有 metadata 永不覆盖，retry 永远走原逻辑。`generateForNode` 成功（generate/editByUrl/mask）后写实际请求快照到 last（失败/取消不写；请求前快照 uid 防切账号写错桶；写前重读保留期间 toggle/clear）。顶栏「偏好」→ `CanvasGenerationPrefsDialog`（AppDialog，开关/摘要/清除已记住参数，即时保存，无模型/计费）；`generationPreferences.test` 31 + `generationPrefsSfc` 合同。
- **Klong 提示词库分类/来源筛选（KL-06）**：`KlongPromptsView` 工具区新增「分类」「来源」select（选项由已加载 items 动态去重；source 全空/缺失自动隐藏；不硬编码）。与搜索、标签、只看收藏全 AND；`klongPromptFilters` 新增 category/source，活跃 pills 顺序 query→category→source→tag→favorite、可单项移除/清空（不动收藏）；limit reset、load-more 选项扩展、counts/空态更新；收藏 2.8.54 无回归。纯函数断言 22→32，SFC 合同。
- **QA256 P2-1 弹窗焦点**：新增 `canvas/dialogFocusReturn.ts`（opener 捕获/微任务恢复/opener 断开或另有 `.up-modal` 时跳过）；`CanvasAngleDialog` / `CanvasTextDialog` / `CanvasImageInfoDialog` 在 onBeforeUnmount 恢复 opener，保留 v-if 生命周期不额外自动请求 catalog/balance/Image.decode；6 helper tests + 三 SFC compile/contract。
- **用户反馈① Canvas 前后对比**：图片节点有 ≥2 张不同 URL 图时，选中工具栏/右键「前后对比」→ `CanvasCompareDialog`（只读，不写 doc/无 API/无扣费）。before=`images[0]` 最早有效原图，after=primary（primary 为原图/URL 同 before/找不到时取最新不同 URL 的生成图）；**pointerdown 画面或按钮显示原图，pointerup/pointercancel/pointerleave/lostpointercapture 立刻回生成后**，窗口级 pointerup/blur 安全网，Space/Enter 按压，触摸 `touch-action:none`；另有可拖动分割线模式（左原图右生成后，clip-path + range 0-100）；说明/状态 aria-live/图片加载失败/390；打开仅记录目标，不触碰 undo/save；keyboard guard。纯 helper compareImages 16 tests + SFC 合同。
- **用户反馈② 局部重绘严格锁区**：`canvasMaskPrompt` 保留原 prompt＋旧指令并追加 `CANVAS_MASK_STRICT_INSTRUCTION`（透明 alpha=0 是唯一重绘区，白色 alpha=255 严格保留、不改主体/构图/文字/光影/颜色、不重绘整图）；**生成成功后本地严格合成**（`maskComposite.ts`：alpha=255 原像素逐字节保留、alpha=0 生成像素、半透明 round(orig*a+gen*(255-a))/255，RGBA；原图/蒙版按结果尺寸双线性缩放，只读 mask alpha 忽略 RGB 黑白反转语义，输入不变/非法抛错）→ 每张合成 PNG 经 `workshopApi.uploadImage` 上传后才追加 images/primary（全成或全部失败，不追加 raw/部分、不再扣模型费；失败清蒙版并进既有 error，不自动重试）；`node.metadata.maskComposite` 记录 strict/source sizes/maskArea/repair counts/outputUrls，失败记 `maskCompositeFailure`。19 helper tests + SFC/static（逐像素/缩放/alpha0-255-半透明/黑白对调/失败不追加）+ prompt 锚定断言。
- **用户反馈③ 全站非画布图片入口支持资源管理器拖入**：新 `useImageFileDrop` + `imageDrop.ts` + `ImageDropOverlay`：window 监听 dragenter/dragover/dragleave/drop + blur/dragend，Files-only、dropEffect copy/none、固定 overlay「松开以载入图片」；只接 png/jpeg/webp/gif（MIME 缺失按扩展名兜底），null/目录/超50MB/非图片拒绝，单图 overflow 取有效第一张并提示，WorkshopCreate 只补剩余名额（≤10，保留去重）；busy 期间拒绝并 onBusy，不抢文本拖拽、不误触/不自动请求。接线 6 入口：**GenBoxEditView、GenBoxExpandView、GenBoxCutoutView、KlongView(reference)、KlongStudioView(reference)、WorkshopCreateView**；Canvas 未动，Klong 蒙版文件仍仅点选（防误当参考图）。54 tests（imageDrop 14/genboxExpandPreview6/两 SFC 合同17+17）＋ 真实 Vue 挂载 Edge 运行时 32/32。
- **用户反馈④ GenBox 扩图拖底图跟手**：把 `onSourcePlacementMove` 从每帧 `decode + 全尺寸 blur drawExpanded + canvas.toBlob` 改为只改 `sourceCenter` 响应式；预览改静态缓存模糊底 canvas + 绝对定位 source img（`sourcePlacementRect`→CSS 百分比映射），pointermove 同步 0.027ms、rAF 下一帧 18ms、60 次移动 decode0/toBlob0；pointerup（含 pointercancel/lostpointercapture）才 commit expandedFile/toBlob（~151ms），zoom 140ms 防抖、sourceImage/base 缓存、commit token 丢弃 stale；拖动中/防抖中生成按钮禁用，generate 先 flush 再提交；最终 PNG 仍按 target 分辨率原 blur24+tint+placement 配方，3 组几何逐像素完全一致/PNG 字节一致；居中/缩放/裁切标志/结果校验/尺寸硬校验保持。另修复旧 `.up-genboxexpand__source` 表单缩略图样式（min-height/border/background 等）污染新 overlay img 的问题并补 SFC 断言。4 个新测试 + Edge 基准产物（migration_20261220/genbox_expand_drag_bench_126.*）。
- **QA257**：P0=0、P1=0、P2=4（目录 capabilities 别名显示仍 true、版本区 AI 消除先切源后 fetch、logout 未清 folders key、portal mask 多次 capabilities 全表查询）；未阻塞本轮，见 review_257。
- **测试入口**：test:unit 增补 Canvas 偏好/焦点/对比/锁区（compareImages/compareSfc/maskComposite/maskCompositeSfc）与拖入/扩图（imageDrop/genboxExpandPreview + 两 SFC）共30个纯 Node 脚本（原22→30）。
- **验证**：`tsc --noEmit`、`npm run build` 通过（CSS 冲突修复后重新构建）；后端相对 2.8.57 无改动，沿用完整 pytest **1631 passed, 1 skipped**；`test_changelog_endpoint` 通过。`test:unit` **30 个纯 Node 脚本逐条通过**（旧 22 项回归 + 新增 compareImages 16、compareSfc、maskComposite 19、maskCompositeSfc、imageDrop 14、genboxExpandPreview 6、imageDropSfc 17、genboxExpandPreviewSfc 17；原 2.8.57 的 Klong 41 断言/文件夹 SFC/GenBox erase 6 等回归通过）。线上 2.8.58 真实浏览器（Edge+SSH 隧道）：Canvas 局部重绘成功 `images:2,status:success,editMode:mask,primary` 更新，`metadata.maskComposite` strict=true、maskArea=185835、ratio=0.604932、resultCount=1；实际像素检查 w640/h480、未涂抹区 `outsideMaxAbsDiff=0`、涂抹区 `centerDiff=[245,75,60]`；「前后对比」dialog before/after 分别为原图与生成结果，按住变「当前：原图（松开立即回到生成后）」、松开回「当前：生成后」，0 异常。拖入 6 入口实测：Expand overlay 出现→drop→底图载入、overlay 消失、source 样式 `left:48.4375%;top:48.8281%;width:3.125%;height:2.3438%`，合成 pointermove 同步 0.7ms / dx40 dy20 / dragging=true，松手 dragging=false 且生成按钮可用；GenBoxEdit 拖入 64×48 图后显示文件名与「AI 消除」；Cutout、Klong、KlongStudio 均成功载入；WorkshopCreate `?from=2813` 参考图 0/10→1/10（`drop-workshop.png`）。Klong 提示词分类选项动态加载，选「人像表情包」后 1 个筛选 pill、4 张卡片；全程 0 JS 异常 / 0 console error（`migration_20261220/verify_258_canvas.log`、`verify_258_drop.log`、`verify_258_diag2.log`、`verify_258_workshop_drop.log`）。扩图 2048² 基准：pointermove 0.027ms、rAF 18ms、60 次移动 0 decode/0 toBlob，松手 commit ~151ms，3 组几何逐像素与原实现一致且 PNG 字节相同；真实 Vue 挂载拖入运行时 32/32。最终镜像 `qingmeng-gpt:2.8.58` digest `sha256:c6f2c328303797922b8ba16cb64175ce0ce96e466c09b3213c66eee62fec6433`，DB 快照 `/root/qingmeng_before_338.sql.gz` 67,776,005 B，backup tag `qingmeng/qingmeng-gpt:2.8.58-pre-210-20270101-174452`；容器 healthy、`/version` 2.8.58。候选包 SHA256 `B8FD08DD762AE85388115EEAC7D4BED951FA31419393B920926A6778A5EB010B`（44,600,975 B；operator SSH 上行断流，经 GitHub 临时 release relay 下载校验后构建，临时资源已清理）。

## [2.8.57] 2027-01-02 00:12 — Klong 会话文件夹/搜索（原项目 KL-07）+ GenBox AI 消除（GB-12）

- **Klong 历史会话文件夹 + 搜索（KL-07 项目/文件夹）**：历史会话区新增文件夹筛选 chips（全部/未分组/各文件夹+数量，aria-pressed）、新建/重命名/删除文件夹、每行会话文件夹 select、搜索框（title + 消息 content + assistant prompt，大小写/全半角不敏感、空格分词 AND）与「命中 X/Y 条」/清除筛选/空态；保存当前对话后归入当前筛选文件夹；删文件夹只把其中会话移回未分组（不删会话）；名称空/>40字/重复/超50个拒绝并提示。纯函数 `components/klong/klongSessionFolders.ts` 41 assertions + useKlongSessionFolders（uid-scoped key `qm_klong_session_folders_v1@uid`，切号 sync 重载；写失败提示）；`KlongSession.folderId?` 随原 `klong_sessions` 云频道同步；文件夹定义目前仅本机按 uid 存（跨设备未知 folderId 按未分组显示）。SFC compile/static。
- **GenBox AI 消除（GB-12）**：`GenBoxEditView` 源图区/版本区有图即出现「AI 消除」→ 同源/本地 source 转 File（外链/协议相对/凭据/非 http(s) 拒绝、>50MB/非 image 拒绝）→ 共享 `KlongMaskEditor` 圈选要移除区域（可复用已有蒙版，不改其默认行为）→ 应用蒙版只出确认面板（可编辑，默认 prompt「移除被涂抹区域内的对象，并自然补全背景；保持其它区域不变。」，image.edit 模型目录、仅 supports_mask 模型、价格/质量/尺寸/余额与失败不扣费提示）→ **只有点「开始消除」才** `workshopApi.edit(form)`（images+mask、n=1、response_format=url；一次调用无自动重试）→ 成功后进入现有 versions 版本流/媒体库并清 draft，失败保留蒙版可重试；切源/切版本/关闭/卸载清 mask/objectURL，蒙版弹窗打开时暂停全局 Ctrl+Z。`genboxErase.ts` 门禁用/请求构造 6 组断言 + 两 SFC compile/static。
- **QA256 P1 修复（portal mask 门禁别名回退）**：`/api/user/workshop/edit` 之前只看 `resolve_for_invoke` 返回的 alias 自己的 capabilities；给 base `codex-gpt-image-2` 设 supports_mask=false 时 `plus-codex-gpt-image-2` 仍放行。现在该路由在 mask_sources 非空时也走共享 `_model_supports_mask`（split base / auto / casefold 候选集），alias 命中 base false → 400 mask_not_supported，0 LoggedCall/0 上游/0 扣费；alias 无 mask 仍正常。新增 `tests/test_workshop_edit_alias_mask_gate.py`；三路 mask 入口终于一致。**另修 QA256 P2-2**：`/api/user/workshop/text` 的 content filter 现在覆盖已截断的 history（user/assistant）全文，不只 instruction+content；测试补历史敏感标记。QA256 其他 P2（3个新弹窗 v-if 焦点恢复、空正文空结果计费、rewrite 内容 stale、图片信息时间/references、capability 全表扫与无别名/模型目录加载错误文案）留待后续。
- **测试入口**：test:unit 增补 klongSessionFolders / klongSessionFoldersSfc / genboxErase（共19个纯 Node 脚本）。
- **验证**：`tsc --noEmit`、`npm run build` 通过；full pytest **1631 passed, 1 skipped**（新增 QA256 别名门禁测试1）；test:unit 19 个脚本通过（新增 Klong folders 41、folders SFC、genboxErase；旧16项回归通过；本机 npm 聚合器挂起故逐条 node 运行）。线上 2.8.57 真实浏览器（Edge+SSH隧道）：Klong 历史会话 seed3 → 初始 chips「全部3/未分组3」、搜索框存在 → 新建文件夹「旅行」（prompt）→ 把「海边日落会话」移动 → chips「未分组2/旅行1」→ 点旅行 filter rows1/titles海边日落会话/命中1/3 → 搜「海边」1条 → 搜「不存在关键字」0条+空态 → 清除筛选按钮可用；GenBox edit 带 `?from` 上传图 → 「AI 消除」入口 → 打开「AI 消除 · 圈选要移除的区域」共享 KlongMaskEditor（应用按钮/羽化控件存在）→ 画蒙版应用 → 确认面板标题「AI ERASE · 确认后才计费」/默认 prompt「移除被涂抹区域内的对象，并自然补全背景；保持其它区域不变。」/model gpt-image-2/disabled false → 点「开始消除」→ busy true → 成功转「版本对比 共1个版本」改图后·gpt-image-2+该 prompt，面板消失（未自动重试）→ 0 JS异常/0 console error。镜像 `qingmeng-gpt:2.8.57` digest `sha256:8d6f83204dafb587a315ed63113a222bf91b8621371593c4920e480d7f38a35a`，DB快照 `/root/qingmeng_before_337.sql.gz` 67,916,772B，backup tag `qingmeng/qingmeng-gpt:2.8.57-pre-210-20270101-161234`；容器 healthy、`/version` 2.8.57。传输备注：operator SSH SFTP 大包中断，候选包经 GitHub 临时 release asset relay 下载并校验 sha256 CF3C4EDF8CEECA2DDC3CCC2B543488FF54E88E8967B13AECABE805D01EE10DF4 后构建。

## [2.8.56] 2027-01-01 23:00 — Canvas AI 多角度 + 图片信息 + 文本节点 AI 生成/改写（原项目 GN-8/GN-9）/ QA255 P1 修复

- **Canvas AI 多角度（对齐原项目 `canvas-node-angle-dialog`）**：单张 image 选中工具栏 + 右键新增「多角度」。`CanvasAngleDialog` 有左右角度 -60..60（默认0）、俯仰 -45..45（默认9）、镜头距离 1..10（默认4.8）、标准/广角、重置、CSS 3D 预览、逐项 aria-valuetext；prompt 逐字对齐原项目 `buildAnglePrompt`（"AI 多角度：向右旋转 N 度，俯视 N 度，镜头距离 X.X，标准/广角镜头"），放 `canvas/angle.ts`。只点「AI 生成」才调用一次 `workshopApi.editByUrl`（n=1、quality=auto，image_url 仅当前主图，校验同源 http(s)/images/、无 query/hash；选 image.edit 模型、显示价格和钱包余额）；submitting 同步锁、不自动重试、关闭/Esc 不改文档；成功后最多保留旧图 12 张再追加，primary=首图、metadata prompt/model/size/generationType/imageEditMode/angleParams/references 仅主图，恰好 1 次 undo 快照；主图变化/切节点/loadDoc/关闭时 stale close，keyboard guard。新增 angle 16 tests + SFC compile/static。
- **Canvas 图片信息（只读）**：选中 image 工具栏 + 右键「图片信息」→ `CanvasImageInfoDialog`：title、images count/primary 序号/id、URL（打开/复制）、自然尺寸（Image.decode）、model、size/quality/count、prompt（复制）、source/generationType/imageEditMode、时间；无写文档/无 API。
- **Canvas 文本节点 AI 生成/改写（原项目 GN-8）**：新增 `POST /api/user/workshop/text`（portal owner + CHAT_COMPLETE 目录 + LoggedCall token 计费 + content filter；mode generate/rewrite，instruction 1..4000、content ≤50000、history ≤20；改写要求非空 content；系统 prompt 固定文本创作、不解析 image prompt JSON；失败不扣费、无流式/无自动重试；返回 `{text,model}`，上限 50000）；新增 `CanvasTextDialog`：选中单个 text 节点工具栏/右键「AI 文本」，模式生成/改写、可编辑指令、chat.complete 模型/价格、busy 禁用、结果预览可编辑，**用户点「替换节点正文」/「追加到结尾」才写**，恰好一次 undo；空/同文/非 text 不写；关闭/Esc/切节点/loadDoc/unmount 清理，keyboard guard、390 不溢出；新增 textNode 11 checks + SFC compile/static + 后端 8 tests。
- **QA255 P1 修复（supports_mask 大小写绕过）**：`model_profile_service.get_capabilities_case_insensitive`（strip+casefold 全表比较，重复拼写中任一 false 则拒）；`_model_supports_mask` 用 raw / `split_image_model` 的 base / auto→gpt-image-2 候选集查询，`GPT-IMAGE-2`/带空格/`PLUS-CODEX-GPT-IMAGE-2`/`AUTO` 都命中 false → 400 0 调用/0 计费；`/v1/images/edits`、`/api/image-tasks/edits`、`/api/user/workshop/edit` 三路一致。mask 两测试文件 17→27 tests。
- **QA255 其他修正**：P2-1 docs 撤掉“PostgreSQL 多 worker/多实例保证”（stale 恢复 `_active_ids` 仍是进程内，支持范围仍为单进程；FOR UPDATE 仅 alias 写防御，不代表多 worker 支持）；P2-3 修正 2.8.55 测试数为 MCP37 + creative13；P2-4 GenBox 对比 dialog 改 always-mounted + `:open="compareOpen"`，关闭经 AppDialog 恢复 previousFocus（原 v-if+open=true 无法恢复），genboxCompare 18 tests 更新。P2-2 alias 预查→in-flight 转终态竞态、P2-5 `list_task_summaries` image_urls 无上限留待后续（见 review_255）。
- **验证**：`tsc --noEmit`、`npm run build` 通过；full pytest **1630 passed, 1 skipped**（skip 仍为 api smoke console assets）；test:unit 16 个脚本逐个 node 跑过：新增 angle 16、angleViewSfc、imageInfoSfc、textNode 11、textDialogViewSfc 通过，旧 mentions 48/imageTools23/slice18/workshopFilters23/klongPromptFavorites22/maskFeather14/genboxCompare18 等回归通过。线上 2.8.56 真实浏览器（Edge+SSH隧道）：image 工具栏+右键新增「多角度」「图片信息」；图片信息 dialog 有自然尺寸/URL/模型/提示词/来源等只读字段；多角度初始 h0/p9/d4.8/标准，设 h25/p-10/d6.5/广角 后 aria-valuetext 变为「向右旋转25度」「仰视10度」「镜头距离6.5」「广角」；点「AI 生成」→ 节点 images1→2、primary=新首图、imageEditMode=angle、angleParams {25,-10,6.5,true}、prompt 对齐原项目（"…向右旋转 25 度，仰视 10 度，镜头距离 6.5，广角镜头。"）、generationType=edit、refs=1；一次上游内容政策拒绝时对话框保留错误可重试且不写节点/不扣费；重试后成功。文本 AI：选中 text 工具栏「AI 文本」→ dialog 生成/改写模式、模型 gpt-6、指令可编辑 → 生成 24 字结果 → 点「替换节点正文」→ 轮询 read_canvas 内容与结果完全一致（旧正文被替换）→ 0 JS 异常/0 console error。最终镜像 `qingmeng-gpt:2.8.56` digest `sha256:246f0719e214a89ba7b6023719da25c7247575c152c4c6b1c7a4a470c85d6283`，DB快照 `/root/qingmeng_before_336.sql.gz` 72,126,620B，backup tag `qingmeng/qingmeng-gpt:2.8.56-pre-210-20270101-145937`；容器 healthy、`/version` 2.8.56。

## [2.8.55] 2027-01-01 22:00 — GenBox 媒体库对比所选 / Klong 蒙版羽化 / MCP 任务摘要轻量 / 旧 edit API mask 门禁

- **GenBox 媒体库「对比所选」**：复选框选中 2–4 张后工具栏出现「对比所选 (n)」（<2 / >4 禁用并显示可读 hint，不静默丢选择）；`GenBoxLibraryCompareDialog` 用 AppDialog 并排 2–4 列展示（>1000px 4列、≤760px 2列、≤640px/390 单列内滚），每列可点原图/查看原图、来源、model、createdAt、提示词全文（可滚动）、复制提示词、去改图。打开时按完整 items 顺序做快照，过滤/删除不改变当前对比；关闭保留选择；纯本地不调 API、不写媒体库、不扣费。新增 `components/genbox/genboxCompare.ts`（min2/max4/canCompare/hint/title/selection/sourceLabel）18 tests + SFC compile；工具栏既有导出/导入/全选/删除顺序不变。
- **Klong 蒙版羽化（KL-09）**：共用的 `KlongMaskEditor` toolbar 加「羽化（导出时应用）」range 0–24px step1、可访问 aria-label/valuetext + hint、默认0，open/close 重置0；只影响导出/应用蒙版，不实时改 overlay，不清历史。`maskFeather.ts` 纯函数：clamp 0..24、三遍可分离 box blur（sigma≈radius）只处理 alpha、越界 clamp 保留全透明/不透明边缘、RGBA helper alpha>0 时 RGB 置白；半径0直接返回原 alpha 字节。导出在 toBlob 前按快照羽化；Canvas 复用默认0行为不变。新增 14 assertions + canvasMaskView feather contract；1024² r24≈73ms、2048²≈294ms；390 宽布局实测不溢出。
- **MCP `list_generation_tasks` 轻量摘要（QA253 P2-5）**：新增 `creative_task_service.list_task_summaries()`：主查询不 select result_json，页内另做窄查询 `(id,result_json)` 逐行解析取 image_urls 后即丢；prompt 截前200字符 + `prompt_truncated`；MCP limit 默认20、上限50→20（schema/doc 同步；公共 service list_tasks 仍1–100/全文/result 不变）；列表仍 owner/status/offset/排序/image_urls，无 result/base64/call_id/request_json；get_generation_task 仍全文+result。50×50k prompt/70万result 边界测试响应<100k；MCP 37 + creative 13 tests（QA255 核对修正原文的12）；initialize instructions 同步。
- **旧 `/api/image-tasks/edits` supports_mask 门禁**：新增 `_model_supports_mask(model)`（model_profile_service capabilities；仅明确 false 才拒，缺失 true）在 parse 后、`filter_or_log(LoggedCall)`/`reserve_submission`/读图/upstream 前拒绝 mask_sources 非空的不支持模型 → HTTP 400 `mask_not_supported`；无 mask 的 edit/缺省能力/admin 身份 supported 路径不变。新增 `tests/test_image_task_mask_capability.py` 7 tests。此前用户端 `/api/user/workshop/edit` 已有同门禁（2.8.54）。
- **测试入口**：`npm run test:unit` 增补 `maskFeather.test.mjs`、`genboxCompare.test.mjs`（共11个纯 Node 脚本）。
- **QA254 审查（d28724a）修复 & 补漏（P0=0,P1=0,P2=6）**：
  - **P2-1 旧 API mask 旁路**：除上面的 `/api/image-tasks/edits` 外，原始 OpenAI 兼容 `/v1/images/edits`（`api/ai.py`）现在复用 `_model_supports_mask(model)`，在 `ensure_image_model` 之后、LoggedCall/filter/读 mask/quota reserve/upstream 前对 `supports_mask===false` 的带 mask 请求返回 400 `mask_not_supported`，0 计费/0 上游调用；无 mask、缺 capabilities/字段、未配 profile 默认放行，`auto` 先解析后检查。新增 `tests/test_v1_image_edit_mask_capability.py` 10 tests（multipart/JSON mask、user/admin、gpt-image-2/auto 组合、missing capabilities 放行）。
  - **P2-2 alias 行锁防御（QA255 修正支持范围）**：`create_task` 在带 client_request_id 的 in-flight 合并路径对所选行 `SELECT ... FOR UPDATE` + `populate_existing` 作为 alias read-modify-write 的数据库级纵深防线；alias fallback 预查也支持行锁；SQLite no-op。QA255 指出 `_recover_stale_locked` 仍用进程内 `_active_ids` 协调，**当前支持范围仍是单进程，不是多 worker**——docs 已改回「支持范围单进程；行锁不代表多 worker 已支持」。新增 PG/SQLite 方言 SQL 编译 + 调用路径断言。
  - **P2-3/P2-4 @ 前缀候选与性能回退**：`lookupMentionAt` 改为比较 plain/suffix span 长度，`suffixEnd > plainEnd` 时取 suffix（`猫` + 重名 `猫-1` 的 `@猫-1#aaaa` 现在正确解析到 `猫-1`；等长双解读仍 literal，未知更长 suffix 不退回短解读）；预计算 idKey/idHash/suffix aliases/titleGroups 并复用 context，100/200/400/800 节点候选耗时从 40/151/614/4034ms 降至约1–3/2–3/5–7/13–14ms；随机 2000 组 10037 候选 token 去重且 10037/10037 自解析；UI 标记 `· 同名`→`· 带ID`。mentions 48 asserts。
  - **P2-5/P2-6**：修正 2.8.54 条目测试数（`def test_` 29→36，原文误写34）；切图部分失败提示补充「已上传分片图片留在账号素材中且无节点引用，可忽略或之后删除」。
- **验证**：`tsc --noEmit`、`npm run build` 通过；full pytest **1612 passed, 1 skipped**；`npm run test:unit` 的11个脚本逐条通过（mentions 48、imageTools 23、canvasMaskView SFC、slice 18、sliceViewSfc、maskFeather 14、workshopFilters 23、workshopViewSfc、klongPromptFavorites 22、klongPromptsViewSfc、genboxCompare 18）。线上 2.8.55 真实浏览器（Edge+SSH隧道）：MCP 20 tools；long prompt=244 → `list_generation_tasks` total1/limit20、prompt_len200/prompt_truncated true、无 result/call_id/request_json、blob616B；task succeeded 后 list image_urls1；limit21 → invalid_arguments。GenBox 媒体库 seed2条 → 两张勾选显示「对比所选 (2)」→ 打开 dialog 2 列卡片（labels 第1张多模型对比/gpt-image-2、第2张对话画师/gpt-image-2.5，prompt/alt/copy2）→ Esc 关闭，0 JS 异常。Canvas 局部重绘打开共享 KlongMaskEditor：羽化 range value0/min0/max24/step1、valuetext「羽化0像素，导出时应用」→ 设8 后 valuetext 更新且显示8px → 画蒙版并「应用为蒙版」→「局部重绘蒙版已就绪」（未调用模型/未扣费）；0 console error。最终镜像 `qingmeng-gpt:2.8.55` digest `sha256:88afd0a9e5e23a81f05e0a9ca453a1eb5e2c7df665c64430346ed5af96ccf209`，DB快照 `/root/qingmeng_before_335.sql.gz` 79,898,284B，backup tag `qingmeng/qingmeng-gpt:2.8.55-pre-210-20270101-140046`；容器 healthy、`/version` 2.8.55。

## [2.8.54] 2027-01-01 20:00 — Canvas 切图 / MCP 20 工具（删连线·复制节点·删画布）/ Klong 提示词收藏

- **Canvas 切图**：单张 image 节点工具栏与右键菜单新增「切图」。`CanvasSliceDialog` 支持 1..6 行列（至少2格）、默认2×2、网格预览/每格像素范围/逐格尺寸、像素边界 round 且末片取余（不丢像素）；仅点「切图并插入」才执行：同源 fetch→canvas 1:1 分片 PNG→`workshopApi.uploadImage`（进度 x/N），全成后一次生成 N 个 `source='slice'` image 节点（原节点右侧按 grid +24 gap 布局，`原图标题·r行c列`、images/primary/natural 宽高、`metadata.slice` 记录源/行列像素），所有新节点进入**同一个 undo 快照**、原节点保留；失败不插任何节点、可重试只补缺失片（内存缓存），取消/Esc/切换行列清缓存；新增 `canvas/slice.ts` 18 个断言（像素全覆盖/余数/布局/坏批次）+ SFC 契约。`duplicate_node` 等 MCP 20 工具文案同步到 Canvas 弹层。
- **MCP 17→20 工具**：新增 `delete_connection`（canvas_id/connection_id/base_revision，owner 校验，只删边不删节点、不删 groupId）、`duplicate_node`（canvas_id/node_id/base_revision + 可选 offset±10000 默认60；深拷贝非 group 节点，新 node id/标题「（副本）」/偏移，images 逐项新 id 并映射 primaryImageId，不共享对象；group 拒绝复制），`delete_canvas`（canvas_id/base_revision/confirm=true 必填，缺 confirm 不删，owner 隔离、revision 冲突不删，删最后一张合法，只删 canvas_documents 不删任务/资产/审计）；三个工具均审计、structuredContent.error、annotations/initialize instructions/docs 同步；`_tool_audit` 增 connection_id 但不写节点正文/prompt。tests `def test_` 29→36（QA254 核对：原文误写34）；最终全量 **1593 passed, 1 skipped**（含 QA253 修复测试）。
- **Klong 提示词库「我的收藏」**：`KlongPromptsView` 每卡星标收藏（aria-pressed/label，按 uid 存 `qm_klong_prompts_favorites_v1`：string id/去重/保序/1000 上限/坏 JSON 容错/存储失败仍内存）；工具栏「只看收藏」toggle + 收藏数，与搜索/标签 AND，活跃筛选 chips 可移除/清空；空态区分无收藏/无匹配/未命中；加载更多保持；切账号即时重载不串；独立 `components/klong/klongPromptFavorites.ts` 等；22 tests + SFC compile。
- **测试入口**：新增 `npm run test:unit`，汇总可复现的纯 Node 测试（mentions/imageTools/canvasMaskView/slice/sliceViewSfc/workshopFilters/workshopViewSfc/klongPromptFavorites/klongPromptsViewSfc）。修正 QA 2.8.53 指出的测试基建问题：`test:runtime` 链首的旧 `web-vue/tests/*` 在干净 checkout 被 `.gitignore` 忽略/缺失（23 个，非本次引入），因此 2.8.53 条目所谓“接入 test:runtime”并不能作为可复现入口；2.8.54 用独立 `test:unit` 承载新增断言（旧 `test:runtime` 保持原样，不冒充验证证据）。
- **QA 253 修复（P1-1 + P2-1/2/3）**：
  - **P1 `client_request_id` 在途合并未绑定**：带 id 的请求命中同 owner 同 body 在途任务时，把 id 追加进 existing.request_json 的唯一 `client_request_ids` aliases 并 commit（保留原 `client_request_id`，primary/alias 都查；重放命中同一 task，不新建/不再计费）；`get_task_by_client_request_id` 主键快路 miss 后按 owner + `request_json.contains(..., autoescape=True)` + JSON exact 校验回查；直连 service 重放也能命中；retry child 显式 pop 两个 key、不继承 alias；900KB 请求上限检查；docs 同步。tests：MCP 36 + creative 12（含 no-id 在途→id 绑定、alias 重放、旧 A 重放、跨 owner、下划线通配诱饵、retry 不继承）。
  - **P2 `@` token 与标题碰撞**：节点 A 标题 `C#1234` + B/C 同名 `C`（B id 尾 1234）时，原 B 候选 token `@C#1234` 与 A 的唯一标题 token 相同且解析到 A。改为统一解释器：同串 plain 唯一标题与 id 后缀都成立且指向不同 node → 整段 literal；候选逐个用解释器验证，若 `@标题` 不能唯一解析到自己（碰撞）就强制 `@标题#<自身id后缀>`（短→长→hash），直到唯一解析回自己；无冲突唯一 `#` 标题仍裸 token 正常；旧重命名 suffix 兼容保留。mentions 42→46 asserts。
  - **P2 后端 `supports_mask` 门禁**：`CreativeCatalogService.resolve_for_invoke` 返回非敏感 `capabilities`；`/api/user/workshop/edit` 在创建 LoggedCall/读 mask 前若 mask_sources 非空且 `capabilities.supports_mask === false` → 400 `mask_not_supported`，0 upstream/0 billing；缺 capabilities 或非 false 按前端默认 true 放行，不带 mask 的 edit 不受影响；+3 tests（`test_creative_openai_compat`）。
  - **P2 蒙版请求元数据/重试**：mask 分支 `node.metadata.references` 只记实际上传的主图 URL，不再写未发送的连接参考图；`retryGenerationForNode` 发现 `imageEditMode==='mask'` 但 pending mask 已清除时打开面板并提示「蒙版已清除，请重新绘制蒙版后再生成；本次不会自动重试」并 return，不自动发无蒙版付费 edit；有 pending mask 或普通失败重试保持原逻辑；`canvasMaskView.test` +43 行。
- **验证**：`tsc --noEmit`、`npm run build` 通过；full pytest **1593 passed, 1 skipped**；`npm run test:unit` 9 脚本全过（mentions 46、imageTools 23、canvasMaskView static/SFC、slice 18、slice SFC、workshopFilters 23、workshopViewSfc、klongPromptFavorites 22、klongPromptsViewSfc）。线上 2.8.54 真实浏览器（Edge+SSH隧道）：MCP `tools/list`=20 + 3 新工具 annotations；实际 no-id 在途生图 → 立刻带 `client_request_id` 调用 same task_id/created:false/dedup:true → 成功后 replay 仍 same task_id/created:false/dedup:true、total1；`delete_connection` 只删边 nodes2/revision5；`duplicate_node` 新 id +「节点A（副本）」+ offset(160,160)+content；`delete_canvas` 无 confirm → confirmation_required 且仍可读3节点；带 confirm 后 remaining0、再读 canvas_not_found；Canvas 切图：选中 image → 入口「切图」→ 默认输入 2/2 → 点击后生成4个 `source='slice'` 节点 titles `切图测试图·1行1列…2行2列`、每片 32×24（64×48 全像素）、各 images1 + total4；Klong Prompts 收藏：点击后 firstPressed true/label「取消收藏…」/count1/key `qm_klong_prompts_favorites_v1@uid`，只看收藏后卡片1且 pressed true；0 JS exceptions / 0 console errors。镜像 `qingmeng-gpt:2.8.54` digest `sha256:726a1c41cf25c56c744d1b5d3d4ddd905618604696559f59ec98788eedd8783e`，DB快照 `/root/qingmeng_before_334.sql.gz` 79,549,809B，backup tag `qingmeng/qingmeng-gpt:2.8.54-pre-210-20270101-121554`；容器 healthy、`/version` 2.8.54。QA253 的 P2-5（list_generation_tasks 全行读取性能）本轮未处理，留待后续；P2-4 通过新增 test:unit 提供可复现入口。

## [2.8.53] 2027-01-01 18:15 — Canvas 局部重绘蒙版 / MCP 17 工具（持久幂等·任务列表·能力校验）/ 工坊收藏 / 冲突恢复与 @ 标题修复

- **Canvas 局部重绘（蒙版）**：选中 image 节点工具栏与右键菜单新增「局部重绘」：把当前主图 fetch 为 File（同源/≤50MB 校验）→ 复用 `KlongMaskEditor`（新增可选 title/eyebrow，Klong 原样）画蒙版 → 「应用为蒙版」只读就绪，不请求不扣费；生成面板显示蒙版缩略图/「局部重绘蒙版已就绪」/清除蒙版。用户点生成时按 snapshot 走 `workshopApi.edit` FormData（images 当前主图 file + mask、model/n/quality/size/response_format），只对 `capabilities.supports_mask` 模型允许，生成前校验 source 主图仍匹配、节点/媒体/参数已快照；成功把结果追加回 node.metadata.images + 新主图 + status success，并清蒙版；失败保留蒙版/提示词可重试；切节点/关面板/换主图/超分裁剪/undo/卸载自动清并 revoke。新增 `canvasMaskPrompt/BlockReason/SourceMatches` helper、imageTools 23 assertions、3 SFC compile 静态契约。
- **MCP 16→17 工具**：①`list_generation_tasks`（只读，status/limit/offset 筛选分页，owner 隔离，返回任务摘要与 image_urls，无 result/b64/call_id）；②`generate_image` 按目录 capabilities 校验 `max_n`/`size_options`/quality 枚举，不合法 `invalid_arguments` 且 0 task；③`client_request_id`（8–128 安全字符）持久幂等：uuid5(uid,id) 主键 + request JSON 无 migration，同 uid 同 id 不论 queued/running/succeeded/failed 都返回原 task、不重复计费（不同 uid 独立；终态后同 id 重放不扣费）；仍保留在途 request_key 去重；④限流 bucket prune 60s 时间节流，body 读流前按 Content-Length>80MiB 直接 413，仍兼容 50MiB upload；docs + initialize instructions + annotations 同步 17 工具、重试幂等章节；tests 21→29（MCP）+1（creative）与全量 1582 passed,1 skipped。
- **创意工坊「我的收藏」**：卡片星标 + 详情 modal 收藏按钮（aria-pressed/动态 label），按 uid 存本地 `qm_workshop_favorites_v1`（string id 去重/保序/上限1000/坏 JSON 容错）；工具栏「只看收藏」toggle（含收藏数）与搜索/类型/分类/标签 AND，筛选 pills 可单独移除、清空全部；无收藏空态/已收藏未命中提示/本地存储不可用提示；切换账号重载并隔离，收藏不随 load-more 丢；新增 workshopFavorites.ts/useWorkshopFavorites.ts/WorkshopFavoriteButton.vue + workshopFilters 23 tests + SFC compile。
- **QA 252 修复**：①P1 409「用本机覆盖云端」在 600ms debounce 窗口内会丢最新编辑 → 确认后先清 timer、把当前 `doc` 快照复制进 `canvasDocuments`，store 的 local 分支改用内存最新状态（不再读旧 localStorage 草稿）；②`@` 标题含 `#`（如 `C#1234`）被误当 id 后缀可劫持到别的节点 id → 优先完整唯一标题匹配；仅 base 标题存在时再做 id-suffix 兼容（保留重命名旧 token），无标题后缀形状不再 resolve；tests 40→42；③冲突/蒙版对话框纳入全局快捷键 guard；冲突提示文案改「进入对应画布后点顶部保存状态按钮」；④新增5个前端测试脚本接入 `test:runtime`（mentions/imageTools/canvasMaskView/workshopFilters/workshopViewSfc）。
- **验证**：`tsc --noEmit`、`npm run build` 通过；full pytest **1582 passed, 1 skipped**；MCP+creative_task 40 passed；mentions **42**、imageTools **23**、workshopFilters **23** assertions；Canvas mask SFC/static contract passed。线上 2.8.53 真实浏览器（Edge+SSH隧道）：MCP `tools/list`=17、annotations 完整；`size=definitely-not-a-size` 被 `invalid_arguments` 拒绝；`client_request_id` 首次 created、第二次同 task_id/created:false、任务 succeeded 后重放仍同 task_id/不新建；`list_generation_tasks` total1 found/1 URL/无b64；Canvas 局部重绘：选中 image 局部重绘→蒙版画布 64×48 涂抹→应用→「局部重绘蒙版已就绪」→`开始编辑`→生成成功 `images:2, imageEditMode:mask,status:success,primary` 更新；QA409防丢：MCP bump→旧标题冲突→在防抖内改「最新编辑标题253」并立即用本机覆盖→reload 后本机/服务端标题均为最新；Workshop收藏：点击后 aria-pressed false→true、只读收藏 cards1、localStorage key 正确。**最后修复**（初版验收发现收藏按钮传 item 对象给 id helper 导致 aria-pressed 始终 false）已把两处 `isFavorite(item.id)` 改好并重新部署：复测点击 `aria-pressed:true`、label「取消收藏…」、收藏 1、filter cards1、0 JS异常/0 console error。最终镜像 `qingmeng-gpt:2.8.53` digest `sha256:467d27ce55057644e357b24ed83e7e1969bb2ce04b42aefe0bbce3642a7d0062`，DB快照 `/root/qingmeng_before_333.sql.gz` 78,771,283B，备份 tag `qingmeng/qingmeng-gpt:2.8.53-pre-210-20270101-102221`；容器 healthy、`/version` 2.8.53。

## [2.8.52] 2026-12-31 19:00 — Canvas 超分·抠图·裁剪 / @同名消歧 / MCP 16 工具（结果回填·钱包）/ GenBox 本地裁剪旋转 / 409 冲突恢复

- **Canvas 高级图片工具**：选中图片节点的工具栏与右键菜单新增「超分 / 抠图 / 裁剪」。①超分复用 GenBox 本地 2×/4× 弹窗，新增 `applyLabel` 与 `apply` emit，仅用户点「用于当前画布」才把结果图追加进当前节点 images、设主图并进撤销（不扣模型费）；②抠图跳 `/genbox/cutout?from=…&return=canvas&canvas=…`（同源/本页 blob/data 校验；blob/data 先上传换 /images/），Cutout 支持 `from` 初始源图、返回画布、结果「插回画布」经 30 分钟一次性 sessionStorage handoff 新建 image 节点；③新增 `CanvasCropDialog`（拖选区/移动/四角缩放/数值输入/方向键/重置全选，PNG 原像素导出）与 `canvas/imageTools.ts` 纯函数，仅点「应用到当前节点」上传 + 追加 + 主图 + 撤销，取消不改；20 assertions。保留 loading 状态/去重/不超过文件上限。
- **Canvas @引用同名消歧**：唯一标题仍 `@标题`；同名（含 text/image 跨类型共用、NFKC/空白/大小写规范化后相同）候选自动改为唯一 `@标题#<短ID>` token，候选显示 #短ID 与「同名」，解析按 id 不按顺序；裸重名 token 保守保持字面，不再静默选第一个；冲突 suffix 撞车自动加长、未知 id 不退回标题；P2 caret 在 token 中段选候选扩到 token 尾不留残字；tests 26→40。
- **MCP 14→16 工具**：①`apply_generation_result(canvas_id,node_id,task_id,base_revision)`：校验 owner canvas/image node/owner task/image.generate/succeeded；images 按 URL 去重追加（naturalWidth/Height）、主图、prompt/model/size/quality/count、status=success、清错误/生成开始时间、保留 referenceUrls；taskId 幂等，`base_revision` 必填冲突 state_conflict；返回 revision/node/去重摘要；②`get_wallet`：只读当前 uid 的 balance_cents/held、plan/subscription/group、30天用量与最近5条消费（分）；③16 个工具补标准 ToolAnnotations（readOnly/destructive/idempotent/openWorld）；④initialize 加 generate→poll→apply 闭环、钱包单位、不可信画布文本边界；docs 更新；tests 13→21。MCP 弹层同步 16 工具/apply/get_wallet 文案。
- **GenBox 本地裁剪/旋转/翻转**：GenBoxEditView 底图区新增「裁剪」「旋转 / 翻转」「恢复原图」。`GenBoxCropDialog` 支持拖选区/8 handles/像素输入/PNG·JPEG·WebP，`GenBoxTransformDialog` 支持顺时针90°/180°/水平/垂直翻转；应用前不改，应用后 `sourceFile` 替换为新 File（下一步改图上传新图），sourceId 进入 undo/redo，可恢复原图；blob URL 全生命周期 revoke；纯函数 18 assertions + Edge harness 39 passed（含配色四角校验/390无溢出）。
- **QA 251 修复**：①2.8.51 P0 `generateForNode(expectedNodeId)` 被 Vue 模板当 MouseEvent 传入导致「生成图片/开始编辑」主按钮静默失效 → 现在只在 typeof 参数为 string 时才作为节点 id（普通按钮/retry 都正常）；②`_check_describe_rate_limit` 从 assistant 移回 `/describe`（按用户20/min；assistant 不再误伤），新增回归测试；③Canvas 409 冲突不再是死胡同：store 持久化冲突草稿并刷新时保留草稿，保存按钮「画布冲突，点击处理」打开对话框，用户可明确「载入云端最新（丢弃草稿）」或二次确认「用本机覆盖云端」（先 GET 最新 revision 再 PUT 本机草稿），CanvasLibrary 新建/带入提示词在保存失败时不再 toast 成功并跳转。
- **验证**：`tsc --noEmit`、`npm run build` 通过；full pytest **1573 passed, 1 skipped**；`test_user_canvas_mcp.py` **21** + `test_creative_openai_compat.py` **20**（含 describe 限流回归）等 41 passed；mentions 40 asserts / imageTools 20 asserts / genbox ops18 passed；GenBox crop/rotate Edge harness 39 passed。线上 2.8.52（Edge+SSH隧道）真实浏览器：MCP tools/list=16、所有工具 annotations 完整；`get_wallet` balance500 held0 unit cent；MCP 真生图 task `578dd73c…` succeeded1；`apply_generation_result` rev23→24 added1/nodeImages2，重复调用 `applied=false,idempotent=true,added0,revision24`；同名节点候选 token `@同名节点#598c` / `@同名节点#53dc` 互异；**P0 修复实测**点「生成图片」→按钮`处理中…`→节点成功+新图片节点 images1（nodeCount6）；裁剪对话框原图64×48默认选区52×38→应用后 node images2/primary更新/tools1；超分「用于当前画布」后 images3/tools2；改标题触发 409→`画布冲突，点击处理`→对话框有「取消/载入云端最新/用本机覆盖云端」→载入云端后标题为 `MCP 并发标题 252`、`已保存`；另测本机覆盖：rev39→40 后本机标题→服务端 rev41 标题 `本机覆盖标题 252`、0 JS异常/0 console error。截图 `migration_20261220/verify_252_canvas_after_conflict.png`。上线 `qingmeng-gpt:2.8.52`（digest `sha256:f5a29b891e4b5eacb4d5601a78331c9892cea134eb6d4b1c5fb76e50c1909734`，DB快照 `/root/qingmeng_before_332.sql.gz` 37,696,105B，备份 tag `qingmeng/qingmeng-gpt:2.8.52-pre-210-20261231-103250`）。

> 注：本轮验证时本机直连 free.317ak.cc:443 短时超时（DNAT/路由环境），改用 SSH localhost:443 隧道 + Edge host-resolver 验收（未改线上）；巡检与服务器侧访问正常。

## [2.8.51] 2026-12-31 00:45 — 并行批：Canvas @引用 / Klong Agent 直接生图 / 工坊分类筛选 / MCP 14 工具（确认生图）/ 导航a11y / 插件v1.1 + 安全加固

- **Canvas @ 引用**：生成面板 textarea 输入 `@` 弹出当前画布 text/image 节点候选（排除当前节点，按标题过滤，↑↓/Enter/Escape/鼠标/点「@ 引用节点」），候选 role=listbox；选图片节点自动把主图加入 `generatorReferenceUrls`（去重≤10、保留上传图，切 image.edit 并同步 genOperation）；选文本节点插入 `@标题` token；提交时只把仍存在的 `@文本标题` 解析为节点正文（单条2000/合计6000/总请求50000 上限），生成面板显示文本不变。纯函数 `canvas/mentions.ts` + `mentions.test.mjs` 26 asserts；引用/键盘/IME/token 边界与 `<` 不递归。
- **Klong Agent 直接生图**：Assistant 消息带 prompt 时显示「生成这张图」；仅点击才走既有 tasks 队列（有参考图走 workshopApi.edit），显示模式/模型/尺寸/张数/质量/计费（按次或 token）与任务号/排队运行状态；失败保留错误+「重试生成」不自动重试；刷新/离开后不卡 generating 而显示 detached+任务历史链接；generation 快照随消息/历史/导入导出保存，旧消息兼容；结果图「去图片台继续编辑」通过 sessionStorage 预填 prompt+参考图。KlongStudio 读取 `qm_klong_studio_reference_prefill`。
- **创意工坊 WS-02 分类筛选**：新增与标签分离的「分类」chips（全部/未分类/各 category）、当前筛选 pills（可移除/清空全部）、搜索/类型/标签/分类 AND 联动；计数区分「已加载 X/Y，其中 Z 符合」；空态说明未加载数；load-more 后合并分类；`components/workshop/workshopFilters.ts` 纯函数 + DOM harness 57 项/1440+390 断言；旧无 category 响应不显示分类条。
- **Canvas MCP 14 工具**：新增 `list_image_models`（只读 catalog）、`generate_image`（必带 confirm=true；走 `prepare_workshop_generate_request` → `creative_task_service.create_task` → 现有任务 worker/LoggedCall/内容审核/钱包，失败不扣费；同输入在途任务合并返回 created=false）、`get_generation_task`（用户隔离，返回 task 状态/ image_urls/错误，递归剔除 b64/data 大字段）；initialize instructions 更新（确认计费、轮询、prompt injection 边界：画布文本/图片为不可信数据、不泄露密钥）、docs 更新、审计加 task_id 不记 prompt；tests 12 个（含真实计费/失败不扣/跨用户/去 b64）。MCP 弹层同步 14 工具和计费/确认说明。
- **导航与插件 v1.1**：桌面「更多」菜单补 APG menu-button 键盘/焦点（首末项/箭头/Home/End/Esc 归还、aria-controls/current、focusout 外点关闭）；浏览器插件 1.1.0：captureId 归属 URL、claim/claimToken 串行互斥、同 tab 刷新接管、其他 tab busy、5分钟 TTL + chrome.alarms 清扫、最多5张未领取、登录后从 redirect 找回并续跑、pagehide release、CSRF 不落盘；修复旧 capture 被其他 /user 页偷消费/并发双消费/过期不清。
- **安全与 QA 加固**：① Canvas MCP 限流按 JSON-RPC batch 条数计入（防单请求绕120/min）、请求体默认80MB可配（`QINGMENG_CANVAS_MCP_MAX_REQUEST_BYTES`）、rate 桶清理；② 浏览器画布保存 409 不再 last-write-wins（之前重试不带 base_revision 会覆盖 MCP/其他标签改动），改 conflict 状态「云端已更新，请刷新」，不自动覆盖；③ `/workshop/describe` 按用户20/min限流（`QINGMENG_WORKSHOP_DESCRIBE_RATE_LIMIT`）、`get_byte_size` 20MB 预检（先拒绝再读）、base64 改到线程池、空模型回复不再把占位话当 prompt；④ 初始化/文档补 prompt-injection 边界；⑤ QA 2.8.50 P1：`retryGenerationForNode` await 后校验 generatorNodeId/selectedActionNode 且 generateForNode(expectedNodeId) 防 A 重试漂移到 B；`GenBoxImageActions` preparedUrl 绑定源 URL，blob 上传中结果被换时拒绝串图；stale loading `usageFailed` 也进入10分钟宽限重试；onTask 首调 try/catch 不影响轮询。
- **验证**：`tsc --noEmit`、`npm run build` 通过；full pytest **1564 passed, 1 skipped**（`test_user_canvas_mcp.py` 13 含 batch限流/body cap；`test_creative_openai_compat.py` 20 含20MB预检）。线上 2.8.51 真实浏览器：MCP `tools/list`=14，`list_image_models`=7 个模型（gpt-image-2 等 price0/callable，size_options4）；无 confirm 的 `generate_image` 返回 `isError/code=confirmation_required` 0任务；confirm=true 提交 task `df9eebdf…` queued→running→succeeded，`get_generation_task` 返回1张 `image_urls`（call `8f7160b7589c40db`）；Canvas 新建4节点画布，主提示词 textarea 输入 `@` 弹出3候选（风格要求/参考素材/MCP 生图结果），点参考素材→`参考图1/10` 且标题变「编辑图片」，再追加 `@` 选「风格要求」→token 插入并关闭 listbox；0 JS异常/0 console error。截图 `migration_20261220/verify_251_canvas_mentions.png`。上线 `qingmeng-gpt:2.8.51`（digest `sha256:f75dfd8969225f432493d0fea3dc763feaecc0f38a74637e8a54c89ed0802ff2`，DB快照 `/root/qingmeng_before_331.sql.gz` 43,833,037B，备份 tag `qingmeng/qingmeng-gpt:2.8.51-pre-210-20261230-165437`）。

## [2.8.50] 2026-12-30 23:40 — 并行批：Klong 图片创作台 / GenBox 二次入口 / Canvas hover·小地图·单张重试 / MCP 11 工具 + 2.8.49 审查 P1 修复

- **Klong 图片创作台**：新增 `KlongStudioView.vue`（`/klong/studio`，独立于 Agent 对话的图片生成台）、`KlongVideoView.vue`（`/klong/video` 只读占位）、`KlongTabs.vue`（Agent / 图片 / 视频 / 提示词集）；支持提示词、`image.generate` 模型、尺寸/数量/质量（用 `useModelCapabilities`）、按次/token 计费口径提示、任务提交→排队→生成→成功/失败进度、失败带 taskId/手动重试/任务历史、结果网格（用作参考/继续编辑/存媒体库/下载/打开原图/复制提示词）。`workshopApi.generate` 增加可选 `onTask?` 进度回调（纯观察，不改计费/原调用）；参考图编辑仍走既有 `/api/user/workshop/edit` multipart。`KlongPromptsView` 总数改用接口 total，新增「带入图片台」。
- **GenBox 二次入口**：新增 `components/genbox/GenBoxImageActions.vue`、`GenBoxVariantDialog.vue`、`GenBoxUpscaleDialog.vue`，为 GenBoxLibraryView / GenBoxEditView / GenBoxCutoutView 的结果图补上「变体 / 超分 / 扩图」三入口（blob/data 结果先上传换 URL；变体只在点击后走 editByUrl 入媒体库、2×/4× 超分不调用模型不扣额度、扩图沿用 ?from）；GenBoxExpandView 增加 Provider 尺寸能力说明与超出目录高亮（仅说明不阻断）。
- **Canvas 下一批 UI**：节点 hover/键盘 focus 快捷工具条（生成/编辑、复制、⋯更多、删除，节点外定位并自动翻转）；小地图边界夹取、抓 viewport 框拖动保留偏移、点框外才跳转、拖出 minimap clamp（新纯函数 `canvas/minimap.ts`）；生成错误节点错误条 +「↻ 重试」+ 右键重试，复用当前面板/失败 metadata，模型参数不可用则保留原值并报错、不发请求，genBusy/重试中禁用防重复扣费。
- **Canvas MCP**：工具 8→11，新增 `update_canvas`（title/background_mode/viewport，必带 base_revision，冲突 state_conflict）、`group_nodes`（node_ids≥2，BBox 同现有分组约定的 −20/−56/+40/+76，group 节点 nodes[0]，子节点 groupId）、`ungroup_nodes`（清 groupId、移除 group、删相连线）；tool-error 增加 structuredContent.error 码；docs/canvas-mcp.md 同步；MCP 弹层文案改「11 个」并提示 update_canvas 冲突重读。
- **2.8.49 审查 P1 修复**：① stale loading 恢复改为严格唯一匹配（模型必须相等、business 与 generationType 一致（image_generation/image_edit）、count 不符拒绝、usage 北京时间按 +08:00 解析、startedAt±窗口（−5s/+20min）、多条候选放弃自动恢复；无日志/新生成中保留 loading 并在 10 分钟宽限内每15s重试，不再误配无关图片也不提前判死）；② 生成在途选区切换：generateForNode 快照 requestModel/size/quality/count，完成后所有 metadata/请求用快照；仅当 generatorNodeId 仍是该节点才更新面板参考图/选区/错误；openGenerator 加 run token 忽略过期目录响应；③ `/workshop/describe` 改为由服务端 `image_storage_service.get_bytes` 读本地字节→data URL 发多模态，彻底避免拿 Host/任意 URL 服务端抓取；模型纯文本回复不再「已扣费后抛 502」而是 200 返回作为可编辑 prompt；④ 插件 manifest 加 unlimitedStorage（20MB base64 配额）；⑤ 工坊拖拽去重、10张隐藏选择/继续提示并禁用 input、dragleave 只按 depth 回落；⑥ 扩图拖拽坐标按 object-fit 实际绘制矩形换算，generate 前 flush rAF/预览重建，防提交旧图+新 placement。
- **验证**：`tsc --noEmit`、`npm run build` 通过；`tests/test_creative_openai_compat.py` 18→19（新增 describe 纯文本 200 不 502）+ MCP 6 + workshop/catalog/creative_state/portal_auth 合计 **70 passed**。线上真实浏览器 1440：Klong 四页签、Studio 默认先请求目录不自动提交、输入「一只橘色小猫…」实际提交任务 `7ffcaa49…` → 排队/生成 → 1 张 1312×1199 结果 → 存媒体库 → GenBox 媒体库卡出现「变体/超分/扩图」且点变体打开 AppDialog；`/workshop/describe` 改为本地读图 data URL 后 GPT-6 返回 200/241字；MCP tools/list 11、`update_canvas` 改 title/backgroundMode/viewport、`group_nodes` 出 group(id/type/title/80,104/w640/h316) → `ungroup_nodes` 释放并 read 回 0 个 groupId；Canvas hover 工具条 `visibility:visible/opacity:1/top:-42px,aboveNode:true` 移出 hidden；错误条显示「模拟失败…↻ 重试」enabled；strict stale 恢复用 Klong 真实 call `2bb55ef040434bd2`（gpt-image-2，23:30:28）→ success/images2/recoveredFromCallId 正确；在途切换实测：A 开始编辑后 220ms 点 B → 面板 B 的 prompt/refs 保持「B 提示词 / 参考图 1/10」、A 按快照完成 success/images2，无串线；0 JS异常/0 console error。截图 `migration_20261220/verify_250_*.png`。上线 `qingmeng-gpt:2.8.50`（image/digest `sha256:b283dfd995238536aa78fc05d75e7f641459b4738b8ed9e1d561e61d791c8684`，DB快照 `/root/qingmeng_before_330.sql.gz` 45,031,149B，备份 tag `qingmeng/qingmeng-gpt:2.8.50-pre-210-20261230-152738`）。

## [2.8.49] 2026-12-30 22:45 — 用户反馈修复：栏目折叠 / 工坊拖拽10图 / 画布选中同步与卡住恢复 / MCP入口 / 扩图主图变换 / 反推提示词+浏览器插件

- **导航减负**：顶栏只保留 7 个主入口（概览/模型广场/创意工坊/图像工坊/对话画师/无限画布/我的资产）+「更多」折叠菜单；更多菜单分「记录与系统」（任务历史/调用日志/监控/审计日志）与「账户与设置」（API密钥/钱包/套餐/邀请新人/个人资料），路由全部保留；手机抽屉增加可折叠「更多 · 记录与设置」，当前子路由自动展开。
- **创意工坊图片编辑**：`WorkshopCreateView` 上传区支持整块拖拽进入/悬停/离开/放置；拖入文件与「选择图片」走同一校验；参考图上限4→**10张**，标题显示 `x/10`，拖拽高亮与继续添加提示；仍限单张 50MB + PNG/JPG/WebP/GIF。
- **画布编辑面板跟随选中**：生成/编辑面板打开时，用户点选另一张文本/图片节点会自动切换到该节点的提示词、参考图、模型和尺寸，不再需要重新点「编辑」；多选/选空/选分组则关闭面板。另在选中图片工具栏和右键菜单新增「反推提示词」。
- **画布“一直生成中”排查修复**：根因是刷新/离页后前端请求已丢失但 `metadata.status=loading` 被持久化，页面不再有 in-memory 请求来收尾（与图片大小无关）。现在记录 `generationStartedAt`；每次载入带 loading 节点的画布时调用 `billingApi.usage(40)`，按模型/时间/成功结果匹配 `preview_image_url`：命中则把结果图追加回图片节点（文本节点会新建图片节点并连线）并清 loading，未命中则置为可操作的错误态（不再永久转圈）；带成功/失败最终态会清除定时标记。
- **画布 MCP 可见入口**：画布缩放条新增「MCP 接入」按钮，AppDialog 里给出 URL、`mcpServers` 配置（可复制）、8 个工具、用户端 API 密钥入口、revision/图片URL/限流/审计边界，解决「只有 docs 页面看不到」的问题；另保留 `docs/canvas-mcp.md`。
- **扩图主图可移动/缩放/裁切**：`GenBoxExpandView` 预览现在可拖动原图改变位置（pointer capture）、滑杆原图缩放 50%–300%、「居中适配」复位，拖出目标边界即裁切并显示「已裁切主体」；`sourcePlacementRect` 参与扩展画布绘制，`centerSampleRects` 增加 placement override，生成时把当时 placement 写入 expectation，中心区抽检按实际位置计算，不再假设居中。
- **图片反推提示词**：新增 `POST /api/user/workshop/describe`（Cookie 用户会话 + CSRF，走既有 `chat.complete` / `LoggedCall` 文本 token 计费，失败不扣费）——仅接受本站 `/images/` 图（拒绝外链 SSRF），构造 `text + image_url` 多模态消息，要求返回 JSON `{reply,prompt}`，提示词约 80–260 字；返回 prompt/reply。前端新增 `workshopApi.describeImage`；画布弹层可选文本/视觉模型、可编辑反推结果、复制或「用此提示词编辑」自动填入生成面板。
- **浏览器插件（Edge/Chrome Manifest V3，未上商店）**：`browser-extension/qingmeng-prompt-reverse/`：网页图片右键「用倾梦GPT反推提示词」→ background 抓取图片字节暂存 chrome.storage → 打开用户端 → 内容脚本在同源会话下 `auth/status` 取 CSRF → upload → catalog 取首个 chat.complete 模型 → describe → 跳 `#/genbox?prompt=...` 预填（不自动提交/不自动生成）；GenBoxView 监听 `route.query.prompt` 预填，注明按 token 计费与失败提示；`popup.html` 有安装/使用说明，README 记录权限边界。
- **测试/验证**：`tsc --noEmit`、`npm run build` 通过；`tests/test_creative_openai_compat.py` 新增反推 route 测试（验证 multimodal content、只接受本站 `/images/`）并通过；`test_creative_openai_compat.py + test_user_workshop.py + test_creative_catalog.py + test_user_canvas_mcp.py` **37 passed**；esbuild 后断言 centerSampleRects 自定义 placement（位移/缩放/超出边界 null/2048 结果映射）通过。线上 1440 浏览器：导航 7 主项+2组9项更多菜单；创意工坊拖拽12文件→10个预览、`参考图 * 10/10`、拖拽高亮；画布选 A 打开面板后仅 pointerdown 选择 B → 面板自动变为「节点B 红猫」及其提示词+参考图1/10，无需点编辑；MCP 弹层显示 URL/配置/工具；反推提示词选 GPT-6 成功返回189字 prompt 并可「用此提示词编辑」回填；扩图1K 1024×1024 拖出边界→`已裁切主体`、缩放200%、居中适配复位100%且无裁切；0 JS异常/0 console error。390 手机：汉堡抽屉只展示7主入口，点「更多·记录与设置」后展开2组9项。loading 恢复真实验收：真实任务 gpt-image-2 于22:49:53生成成功（call f6405d28c5ba4906）；seed `status=loading` 后刷新，状态约2秒内变 success，图片1→2张、primary正确、`recoveredFromCallId=f6405d28c5ba4906`；0 JS异常/0 console error。截图 `migration_20261220/verify_249_*.png`。上线 `qingmeng-gpt:2.8.49`（image/digest `sha256:4c196f15ddc48709ecda0e077e47b8fbc8c87635b2210c75c1c10f67376c8b85`，DB快照 `/root/qingmeng_before_329.sql.gz` 55,304,689B，备份 tag `qingmeng/qingmeng-gpt:2.8.49-pre-210-20261230-144357`）。

## [2.8.48] 2026-12-29 11:40 — GenBox B1：严格扩图 9画幅×1K/2K/4K 预设

- 新模块 `web-vue/src/user/genboxExpandPresets.ts`：按 GenBox README（commit `1ff26be…`）逐项录入9画幅（1:1/16:9/9:16/4:3/3:4/3:2/2:3/21:9/9:21）×1K/2K/4K的精确像素（共27组；例如1:1=1024/2048/2880、16:9=1168×656/2048×1152/3840×2160等）。
- `/genbox/expand` 默认改为「9画幅×1K/2K/4K严格预设」：档位按钮1K/2K/4K、9个画幅卡片（显示当前档位精确W×H）；切档/切画幅/切回旧百分比都会重建本地扩展画布并清空旧结果/校验；仍保留「旧百分比（兼容）」10–40%≤2K路径。
- 严格预设的 `targetSize` 直接来自预设表，生成请求（`/api/user/workshop/edit` FormData）显式带 `size=<targetW>x<targetH>`；沿用尺寸一致性硬校验（尺寸不符阻止入库）。`fit_crop` 仅在尺寸校验失败后显示按钮「裁切适配目标尺寸（fit_crop）」，由用户点击显式授权：本地以 cover 方式居中裁切/缩放到目标像素 → `workshopApi.uploadImage` 保存 → 自动重新校验（仍会校验中心区）；不隐式执行、不调用模型、不扣费。未做 Provider 能力授权表（当前模型仅声明 1024x1024/1024x1536/1536x1024，仍可试用预设）。
- 验证：`tsc --noEmit` 通过；直接导入预设模块断言9个×3组尺寸全部与README一致。线上浏览器：默认 strict 预设=1:1 2K→预览2048×2048、9张画幅卡；切1K→1024×1024；切4:3→1024×768；切旧百分比→恢复4个选择控件并预览90×67；切回预设1:1 1K、选模型 → 请求体确含 `size=1024x1024`；模型返回1254×1254（`gpt-image-2` 未按请求尺寸）→ strict 检查 is-failed、中心区抽检11.0通过→点击 fit_crop → 结果1024×1024、`已显式执行 fit_crop`、is-passed（尺寸一致、中心区10.5通过）；0 JS异常/0 console error。截图 `migration_20261220/verify_248_expand.png`。上线 `qingmeng-gpt:2.8.48`（digest `sha256:8401930a2438040891ab9f68d95664d7fe51d36f288df03ecd11ef73a5542375`，DB快照 `/root/qingmeng_before_328.sql.gz` 142,747,302B，备份 tag `qingmeng/qingmeng-gpt:2.8.48-pre-210-20261229-033118`）。

## [2.8.47] 2026-12-29 11:45 — 无限画布 MCP：外部 Agent 读写 Canvas

- 新增 `POST /api/user/canvas/mcp`（Streamable HTTP、无状态 JSON-RPC 2.0）：实现 `initialize`（serverInfo=`qingmeng-canvas`，协议版本回显，tools 能力）、`ping`、`notifications/initialized`（202 空响应）、`tools/list`、`tools/call`；解析错误 -32700、非法请求 -32600、未知方法 -32601、非法参数 -32602；支持 JSON-RPC batch。
- 认证：复用 `require_identity` 验 Bearer，但**只接受 owner_user_id 非空的 role=user 用户端 API 密钥**且 owner active；拒绝 admin、无 owner legacy key；沿用 allowed_ips/过期/停用校验。每用户120次/分钟（`QINGMENG_CANVAS_MCP_RATE_LIMIT` 可调，429+Retry-After）。
- 8 个工具：`list_canvases`、`read_canvas`、`create_canvas`、`create_node`（text/image）、`update_node`（title/content/prompt/x/y/w/h、image_url 追加主图、reference_url 最多10张）、`connect_nodes`（幂等、禁止自连）、`delete_node`（清连线/组group子引用）、`upload_reference`（base64/DataURL ≤50MB，走现有 `_run_user_upload` 的 magic/尺寸校验并写用户资产；不调用模型、不扣费）。
- 只读写 `canvas_documents` 现有 state；写入带 base_revision 乐观锁，冲突返回 `state_conflict` 并提示重新 read_canvas。image_url/reference_url 只接受本站 `/images/` 地址（相对或本站绝对），拒绝任意外链 fetch。每次 `tools/call` 写用户审计 `user.canvas_mcp.<tool>`（tool/canvas/node/ok/error，无提示词正文）。
- 文档 `docs/canvas-mcp.md`（连接/mcpServers 配置/curl/工具表/冲突/安全边界/当前范围）。未接生成计费、group、视频/音频、删除画布/改名/视口。
- 测试：新增 `tests/test_user_canvas_mcp.py` 4组（认证隔离、工具 round-trip、upload mock+冲突、JSON-RPC错误+限流）；连同 creative_state/portal_auth/workshop/upscale 回归 **58 passed**。
- 线上真实验收（2026-12-29 11:01 CST）：页面登录创建用户 API 密钥200 → 无 auth 401、admin Bearer `tang1314` 403 → initialize 200 `serverInfo={name:qingmeng-canvas,version:2.8.47}` protocol 2025-03-26 回显、notifications/initialized 202 空响应、tools/list 8个 → create_canvas rev1 → create_node text rev2 → upload_reference 64×48 PNG（返回本站 /images/...）→ create_node image rev3 → update_node 文本 rev4 → reference_url attach 1 张 → connect_nodes edge（rev6）→ read_canvas 2节点1连线、list_canvases node_count2/connection_count1 → 打开 `#/canvas/<id>` 页面 2节点1连线、文本为“MCP 更新后的文本”、标题正确；0 JS异常/0 console error。截图 `migration_20261220/verify_247_canvas_mcp.png`。上线 `qingmeng-gpt:2.8.47`（digest `sha256:bbe4176a318df4c72a502c784032b5cb647256bd7ab4b9dcbb19d7a078f6a7f2`，DB快照 `/root/qingmeng_before_327.sql.gz` 141,110,798B，备份 tag `qingmeng/qingmeng-gpt:2.8.47-pre-210-20261229-030025`）。

## [2.8.46] 2026-12-29 00:50 — 无限画布：节点右键菜单

- 节点右键（`contextmenu.prevent.stop`）打开节点菜单；右键同时把该节点设为唯一选中（文字/图片节点显示 ✦ 生成/编辑、扩图、查看原图、下载；所有节点有复制、重命名、居中显示、删除；group 有解组）。
- 菜单按画布边界做 x/y 钳制（防出屏），`pointerdown.stop` 阻止画布平移/框选；点击画布空白/缩放/ Esc 关闭（onSurfacePointerDown/onWheel/onKeyDown）。快捷键弹窗补「右键节点」说明。
- 验证：`tsc --noEmit`、`npm run build` 通过。真实浏览器：右键文本节点菜单为“✦ 生成/复制/重命名/居中显示/删除”（selected1、left160/top150）；Escape 关闭；右键图片节点菜单为“✦ 编辑/扩图/查看原图/下载/复制/重命名/居中显示/删除”；点“居中显示”菜单关闭且 world transform `translate3d(0,0,0)`→`translate3d(-82px,238px,0)`、selected1；点空白后菜单关闭且 selected0；0 JS异常/0 console error。截图 `migration_20261220/verify_246_contextmenu.png`。上线 `qingmeng-gpt:2.8.46`（digest `sha256:2a4525a6130f0a59759b40bea6845ebb7625b36fdbb2bb69c9a47e95523b1104`，DB快照 `/root/qingmeng_before_326.sql.gz` 120,686,497B，备份 tag `qingmeng/qingmeng-gpt:2.8.46-pre-210-20261228-164334`）。

## [2.8.45] 2026-12-28 23:40 — GenBox B1：变体 Variant

- GenBox 对比结果图新增「变体」入口；AppDialog 显示参考原图、原提示词（可编辑）；模型从 `image.edit` 目录选择，可选变体数量1–4、质量；显示所选模型价格，明确当前账号余额计费、失败不扣费。
- 调用 `workshopApi.editByUrl`（现有 `/api/user/workshop/edit` 计费/审核链不变），成功后结果图网格展示、自动 `addGenBoxLibrary({source:'edit'})` 入媒体库，并追加到原对比结果组；重复图由媒体库去重；变体弹窗与超分弹窗互斥（关闭方式各自独立）。
- 复用 `useCreativeCatalog('image.edit', variantModel)`，选原模型若可编辑否则默认首个可用编辑模型。
- 验证：`tsc --noEmit`、`npm run build` 通过；`pytest tests/test_user_workshop.py tests/test_image_upscale.py` 24 passed。真实浏览器：结果卡出现「变体」→弹窗7个 `image.edit` 模型、原prompt/参考原图/数量1默认正确；对话设置数量2后XHR body为`n:2` → 返回2张变体、结果图加载完成、`run.images`1→3、媒体库出现edit来源记录、toast“已生成2张变体，已存入媒体库2张”；0 JS异常/0 console error。截图 `migration_20261220/verify_245_variant.png`。上线 `qingmeng-gpt:2.8.45`（digest `sha256:e682153576cad95690c5f9c77a8190bbb8d98d4145e6964b97c13c93d7cbec8b`，DB快照 `/root/qingmeng_before_325.sql.gz` 133,578,737B，备份 tag `qingmeng/qingmeng-gpt:2.8.45-pre-210-20261228-151846`）。

## [2.8.44] 2026-12-28 22:40 — 无限画布：分组 / 解组 / 组拖动

- **打组/解组**：选中 ≥2 个非组节点，点顶部「分组」或 `Ctrl/Cmd+G`，在选中节点外包一层 `group` 节点（自动 BBox；左/右/下20px、顶部56px留给组标题栏，标题“分组 N”），子节点 `metadata.groupId` 记录组 id；组节点虚线透明框、置于底层、支持独立宽高/resize。选中组节点点「解组」或 `Ctrl/Cmd+Shift+G`：移除组框、清子节点 groupId、清理连到组框的连线并选中释放的子节点。删除组节点时自动清理子节点 groupId。
- **组移动**：拖组标题时记录成员位置并同步移动组内子节点；组节点尊重现有吸附/Alt关闭/undo/保存。组内节点照常可选中/编辑/连参考图。
- 快捷键弹窗补上 Ctrl/Cmd+G 说明。
- 验证：`tsc --noEmit`、`npm run build` 通过。真实浏览器：Ctrl+A选2节点→顶部「分组」→nodes 3、group `left80/top44/w780/h346`（顶部留56px标题栏不遮子节点）→Alt拖组(+47,+33)后group(127,77)、A(147,133)、B(547,163) 全同步、两者 `groupId==group.id` 并保存 → Ctrl+Shift+G解组 nodes2、无组/无groupId、子节点位置不变 → Ctrl+G再次成组；0 JS异常/0 console error。截图 `migration_20261220/verify_244_group.png`。上线 `qingmeng-gpt:2.8.44`（digest `sha256:88c287e0b52771ba78572f33466ffdaff08fe3c620607f5e2862382e1bb9c8fb`，DB快照 `/root/qingmeng_before_324.sql.gz` 136,567,470B，备份 tag `qingmeng/qingmeng-gpt:2.8.44-pre-210-20261228-142822`）。

## [2.8.43] 2026-12-28 22:20 — 无限画布 B1 交互补齐：小地图视口拖动 / 拖动吸附参考线 / 快捷键弹窗 / Ctrl+A

- **小地图**：新增当前视口框（minimapViewport）；点击/按住拖动小地图可定位画布视口（centerMinimapAt/startMinimapPan，pointer capture+pointerup释放）。minimapBounds 现在包含视口与全部节点，点击后能到画布任意位置。
- **对齐吸附**：拖动节点时对其它节点的左/中/右、上/中/下 6 条边计算吸附（阈值8屏幕px）；显示贯穿画布的垂直/水平参考线（snapGuides）；按住 Alt 临时关闭吸附；松手清空参考线。resize 时清空残留 guide。
- **快捷键**：新增「快捷键」按钮打开 AppDialog 展示完整键位说明；`Ctrl/Cmd+A` 全选所有节点；dialog 打开时屏蔽画布键位以免误删。
- 验证：`tsc --noEmit`、`npm run build` 通过。真实浏览器：2节点文档中minimap与viewport框存在；pointerdown/drag/pointerup小地图后world transform `translate3d(0,0,0)`→`translate3d(63.504px,101.088px,0)`，保存state viewport x63.504/y101.088；拖动B从x500到x100（与A左对齐）时出现`.up-cwork__snapguide.is-x` `left:100px`，保存位置a{x100} b{x100}，松手guide=0；再按住Alt拖5px得B.x=105且guide=0（吸附不生效）；按钮打开“画布快捷键”AppDialog全文完整、关闭后Ctrl+A使2/2节点选中；0 JS异常/0 console error。截图 `migration_20261220/verify_243_shortcuts.png`、`verify_243_canvas_b1.png`。上线 `qingmeng-gpt:2.8.43`（digest `sha256:d789c043cd4bf91c3cd664ad9c57fc153665b2ac905f2f257c9d0fc8872824a2`，DB快照 `/root/qingmeng_before_323.sql.gz` 137,058,022B，备份 tag `qingmeng/qingmeng-gpt:2.8.43-pre-210-20261228-140145`）。

## [2.8.42] 2026-12-28 21:30 — 无限画布用户反馈修复：复制粘贴/上传参考图编辑/多图与全图预览

- **复制粘贴**：选中节点按 `Ctrl/Cmd+C` 复制（含选中节点之间的连线，节点/图片ID重映射）；`Ctrl+V` 优先粘贴系统剪贴板图片（自动上传为图片节点），否则粘贴内部节点副本（连续粘贴逐次错位）。dock 增加可见的「复制」「粘贴」按钮。
- **上传参考图/图片编辑**：新 `POST /api/user/workshop/upload`（owner+CSRF，multipart 单张文件，验证PNG/JPG/WebP/GIF magic+Pillow尺寸，≤50MB；保存 `image_storage_service` 并加入用户资产 source=canvas_upload）；dock 的「上传图片」和拖入文件都会上传为新图片节点并自动打开生成面板。`image` 节点或带上游图片的文本节点打开生成面板时切到 `image.edit` 目录并用 `workshopApi.editByUrl`（`image_url=绝对同源URL`，现有 `/api/user/workshop/edit` 计费/失败不扣费边界不变）；面板显示参考图与说明；编辑结果追加到图片节点旧图后（可在缩略图切回）或文本节点新建图片节点；metadata 记 generationType=edit/references。
- **多张只显示一张**：图片节点新增缩略图条，展示 `metadata.images` 全部图片，点缩略图切换 `primaryImageId`（可撤销/保存）；生成结果追加时 `primaryImageId` 指向新第一张。
- **预览被截/需下滑**：图片 `object-fit: cover` 改为 `contain` 全图显示；prompt 从绝对定位覆盖层改为图片下方固定区域，不再遮挡；新增 `imageview` flex 容器让图片完整适配节点。
- **连线参考图 + 文本**：关联改为无向遍历（不要求 image→text 方向）；文本节点自动读取连接的图片节点作参考图走 edit，图片节点自动读取连接的文本节点作提示词并把自己+其它连线图片作参考图（`image_url` 支持单字符串/多图数组）；连接图片节点的 `metadata.images` 全部结果都参与参考。面板提示参考图张数与来源。metadata 记 `references`。
- **最多10张参考图**：`referenceUrlsForNode` 无向遍历取全部连线图片，上限10；参考图区可继续上传额外参考图（每张仍走 owner+CSRF `/api/user/workshop/upload`；保存 `metadata.referenceUrls`，可单个移除），连线4张+上传6张=10可生成，第11张被拒绝；超出10张时只取前10并在面板提示；`/workshop/edit` 请求 `image_url` 为数组支持多图编辑。
- **顶部操作栏**：顶部选中节点工具条统一放「✦ 生成 / ✦ 编辑」「扩图」「下载」「复制」「查看原图」「删除」；节点内重复的生成按钮移除。扩图跳 `/genbox/expand?from=<同源URL>`，GenBoxExpandView 支持从画布带入底图并自动生成扩图预览；下载/查看原图取当前主图。
- **保存失败修复**：画布云保存改为最多3次尝试：网络/408/429/5xx 退避重试；409 revision冲突时用当前画布做一次显式 last-write-wins 重试；失败 toast 显示真实错误（不再只显示泛化“画布保存失败…”）；`creativeStateApi` get/put timeout 从默认45s延长到120s，避免慢响应误判失败。修复保存期间继续编辑被 `lastSaved` 误标已保存的数据丢失（`lastSaved=序列化已保存副本`，仍有新改动则自动 scheduleSave）。
- 验证：`tsc --noEmit`、`npm run build` 通过；`pytest tests/test_user_workshop.py tests/test_image_upscale.py` 24 passed。真实浏览器：① 上传图片→图片节点+编辑面板（参考1/10, 目录image.edit），生成后缩略图2张、`objectFit:contain`、图片bottom583<提示词top628（不遮挡）、图片节点 append edit结果（state rev5 images2/type=edit/refs1）；点缩略图primary切换成功；② Ctrl+C Ctrl+V节点1→2，剪贴板图片paste总节点3；③ 文本节点无向连一个含2图的图片节点→面板「参考图 2/10」；请求 `/api/user/workshop/edit` body `image_url` 是2项数组，生成新图片节点成功（nodes4→5, genType=edit, refs2）；④ 4个连线图片→参考4/10；面板上传6张→10/10、+按钮消失；第7张上传被“最多支持10张”拒绝，metadata.referenceUrls=6；⑤ 同页测revision冲突：外部把rev23改掉，页面添加节点收到409后自动last-write-wins重试成功（state rev24 nodes7、本地标题保留、最终标签“已保存”）；⑥ 顶部选中条显示「✦编辑/扩图/下载/复制/查看原图/删除」，下载/查看原图同主图URL且download名正确，点扩图跳`/genbox/expand`并带入canvas-image.png及扩展预览；全程0 JS异常/0 console error。截图 `migration_20261220/verify_242_canvas_fixes.png`、`verify_242_10refs.png`、`verify_242_expand_src.png`。上线 `qingmeng-gpt:2.8.42`（digest `sha256:a69a37de937cd73eea22f7f83dbf1b04baf6b53c24161c410b24499330fe96f7`，DB快照 `/root/qingmeng_before_322.sql.gz` 139,013,386B，备份 tag `qingmeng/qingmeng-gpt:2.8.42-pre-210-20261228-130728`）。

## [2.8.41] 2026-12-28 19:30 — GenBox B1 第一批：本地 2×/4× 超分

- 新增公开 `image_upscale_service.upscale_to_factor(image_data, factor)`：显式 2×/4×，仅 PNG/JPG/WebP，输出长边上限 8192；复用 sharp→Pillow 回退与 `_UPSCALE_SLOTS` 并发限流；失败抛 `ImageUpscaleError`，**不再静默返回1×原图**。旧 `upscale_image_if_needed` 语义未动。
- 新增 `POST /api/user/workshop/upscale?factor=2|4`（`require_portal_user`，自动CSRF）：**只接受单张 multipart 文件上传**，拒绝 JSON/image_url/data URL/多文件（避免任意URL抓取）；本地处理，不写 LoggedCall、不扣额度/钱包；输出保存 image_storage，并 best-effort 存入用户资产（source=upscale）。
- GenBox 对比结果图新增「超分」入口：AppDialog 2×/4× 选择、预览、错误、结果尺寸/打开原图/继续超分；明确「本地超分，不调用模型，不扣额度、不写调用/计费记录」。`workshopApi.upscale` 前端封装。
- 验证：`tsc --noEmit`、`npm run build` 通过；`pytest tests/test_image_upscale.py` 18 passed（含新2×/4×、bad factor/GIF、>8192拒绝），`tests/test_user_workshop.py + tests/test_image_upscale.py` 24 passed。线上API：64×48 PNG→2× `200`，`data[0]=128×96`（已取回 bitmap 验证128×96）；`factor=3` 400「仅支持2×/4×」；JSON image_url 400「仅支持本地上传」；无CSRF 403；billing summary 前后余额0不变（无扣费/无LoggedCall）；资产表出现 source=upscale 的 `/images/...png`（128×96）。真实浏览器：种子对比结果卡→「超分」按钮→AppDialog 2×/4×→开始超分→`256×192 px · 已存入媒体库`，0 JS异常/0 console error，截图 `migration_20261220/verify_241_upscale_ui.png`。上线 `qingmeng-gpt:2.8.41`（digest `sha256:f624b6c3878f64d71b626547a7338213c8451be286e3b77819ba5c92967f1e9d`，DB快照 `/root/qingmeng_before_321.sql.gz` 125,579,104B，备份 tag `qingmeng/qingmeng-gpt:2.8.41-pre-210-20261228-110609`）。

## [2.8.40] 2026-12-28 18:30 — 用户调用日志 + 当日营收（总日志不变）

- 新增 `services/user_call_log_service.py`：按 `call_id` 把用户域 call log 与持久化 `portal_user_billing_records` 关联，返回每条调用的 `billing{amount_cents,unit,quantity,unit_price_cents,billing_status,description}`；并汇总 `billing_users/billed_calls/free_calls/refund_events/gross_consumption_cents/refund_cents/net_revenue_cents/recharge_paid_cents`（退款按负向计费金额；充值只取 paid 单）。`cost_cents`/`gross_profit_cents` 保持 null，不把未采集成本当0。
- 新增 API：`GET /api/admin/user-call-logs`（旧 `/api/logs`、`/api/admin/user-logs` 原样保留）；`GET /api/admin/user-call-stats`。默认返回 `today_billing_stats`（Asia/Shanghai 当天）和筛选范围 `billing_stats`。
- 后台「用户中心 → 用户调用日志」：新增当日经营指标条（消费/退款/净收入/已支付充值/计费用户/毛利“成本未采集”）；每条调用显示 `¥金额 · 计费状态`（无计费记录明确标注）。原总日志页面不变。
- 验证：`tsc --noEmit`、`npm run build` 通过；`pytest tests/test_user_logs.py` 10 passed。上线后 `/api/admin/user-call-logs` 200：日志记录 UUID 与 billing 的 `call_id` 不同，已补 `call_id` 字段并用它关联（首200条中193条命中billing，抽查免费行`billing_status=free`、金额0）；旧`/api/admin/user-logs`/`/api/logs`仍正常返回全部。全范围 `billing_stats`: 1668行/14用户/1笔计费/1667免费/消费¥0.10/净收入¥0.10/充值¥0；`today_billing_stats`: 320行/5用户/0笔计费/320免费/消费¥0/毛利null(成本未采集)。`/api/admin/user-call-stats` 200。管理员浏览器（真实1440）：用户中心→用户调用日志tab正常，当日经营指标条与每行`¥金额·计费状态`显示，0 JS异常/0 console error（截图 `migration_20261220/verify_240_user_call_logs.png`）。上线 `qingmeng-gpt:2.8.40`（digest `sha256:05eabcdfc019cbd02bd416dba34db305a6a3c97f9974fd510196798a662eb205`，DB快照 `/root/qingmeng_before_320.sql.gz` 116,965,119B，备份 tag `qingmeng/qingmeng-gpt:2.8.40-pre-210-20261228-101134`）。

## [2.8.39] 2026-12-28 15:30 — 无限画布 B2 第三批：助手读取选区/上游

- 底部 dock 新增「✦ 助手」：懒加载 `chat.complete` 模型，输入消息调用现有 `workshopApi.assistant`（owner/CSRF/审核/文本 token 计费不变）。
- 自动读取当前选中节点及沿 `connections` 反向可达的上游节点（文本 content/prompt、图片 URLs、模型）；顶栏显示“读取N个选区 + M个上游节点”；无选区时仅发送用户输入。
- 助手结果展示 reply + 可复制提示词；「插入为文本节点」把 prompt 建为文本节点（title=助手提示词，content/prompt 写入，可撤销/保存）。
- 助手面板与节点生成面板互斥；保留最近8条对话历史（仅组件内、不跨刷新）；按 token 计费提示已写明。
- 验证：`tsc --noEmit`、`npm run build` 通过。线上真实浏览器：选中子节点后助手头显示「读取 1 个选区 + 1 个上游节点」，加载2个文本模型；请求体同时含上游「雨夜霓虹街头的橘猫」与选区「水彩绘本风格」(len156)；模型返回 reply + 207字提示词；点「插入为文本节点」→节点2→3，标题「助手提示词」；保存 rev3，0 JS异常/0 console error（截图 `migration_20261220/verify_239_assistant_context.png`）。上线 `qingmeng-gpt:2.8.39`（digest `sha256:d95a632158790652b54deed732482a9c58cc2c6f2a9202c81837ba2a0c78aadd`，DB快照 `/root/qingmeng_before_319.sql.gz` 96,264,290B，备份 tag `qingmeng/qingmeng-gpt:2.8.39-pre-210-20261228-071545`）。

## [2.8.38] 2026-12-28 14:30 — 无限画布 B2 第二批：资产 / 提示词库侧栏

- 左栏新增三个 tab：**画布 / 资产 / 提示词库**；共享搜索框（节点/资产/提示词各自过滤）。
- 资产 tab：`assetsApi.list({limit:50})`懒加载，缩略图/提示词/模型；点「插入」在当前 viewport 中心创建图片节点并写入 `metadata.images[0]`/`primaryImageId`/prompt/model，记 undo/600ms保存。
- 提示词库 tab：`workshopApi.itemsCompact({limit:120})` 懒加载；点「插入」按需 `workshopApi.item(id)` 取 full prompt 后创建文本节点（title/content/prompt/fontSize）。
- 不新增空 tab；加载/失败态有文字；`setSideTab` 切换清空搜索；所有插入动作沿用 owner cookie/CSRF，不计费。
- 验证：`tsc --noEmit`、`npm run build` 通过。线上真实浏览器：侧栏显示3个 tab；资产tab懒加载1条资产（缩略图+prompt+模型），点插入→创建 image 节点且img src=`/images/...png`；提示词tab加载120条，点第一条→`workshopApi.item`取完整216字prompt→文本节点出现；0 JS异常/0 console error。重建后修新节点完全重叠：再点「文本」，新节点 left634/top516（原节点418/348），不再叠在一起（截图 `migration_20261220/verify_238_prompt_sidebar.png`）。上线 `qingmeng-gpt:2.8.38`（digest `sha256:a826779fd60b3df77523e6aed34df33e7f2a08c12375e24a19cc8e312d2d8d61`，DB快照 `/root/qingmeng_before_318.sql.gz` 95,229,542B，备份 tag `qingmeng/qingmeng-gpt:2.8.38-pre-210-20261228-061212`）。

## [2.8.37] 2026-12-28 13:00 — 无限画布 B2 第一批：节点内生成

- 节点标题栏新增「✦ 生成」按钮；打开节点生成面板（模型/尺寸/张数/质量/提示词）。模型来自 `ensureCreativeCatalog('image.generate')`，能力用 `normalizeModelCapabilities` 限制；生成走现有 `workshopApi.generate`（owner/CSRF/审核/计费不变），UI 明示“按次计费；失败不扣费”。
- 图片节点：生成到当前节点，images/primaryImageId/status 写回节点，结果直接显示；失败写 errorDetails。
- 文本节点：生成成功后自动在右侧创建图片节点并连文本→图片边，选中新节点并切换生成面板；原文本节点保留。
- 节点生成状态「生成中…」、失败详情、按钮禁用防重复提交；生成前记 undo 快照，600ms自动保存/刷新仍保留。
- 验证：`tsc --noEmit`、`npm run build` 通过。线上真实浏览器：文本节点打开生成面板→加载7个图像模型（含尺寸/张数/质量共4个select）；提交后显示“生成中…”→成功生成1张图并自动新建 `生成图片` 节点 + 文本→图片连线（2节点/1边/1张图），保存 rev3 且两节点 status=success；0 JS异常/0 console error（截图 `migration_20261220/verify_237_b2_generated.png`）。上线 `qingmeng-gpt:2.8.37`（digest `sha256:fe7b01073bc182954cfb2c88dff0339cb19194e42c73692fc40760aaddef73e9`，DB快照 `/root/qingmeng_before_317.sql.gz` 96,160,097B，备份 tag `qingmeng/qingmeng-gpt:2.8.37-pre-210-20261228-054156`）。

## [2.8.36] 2026-12-28 13:00 — 无限画布 B1：连接点拖线 / 四角 resize / 框选

- 节点右侧新增连接点：从圆点 **pointerdown→window move→up** 拖到另一节点即在 world 坐标创建 `CanvasConnection`；拖线中显示贝塞尔虚线预览；禁止自连和重复边；新边自动选中、可 Delete 删除、可撤销。
- 选中节点四角出现 resize 手柄（nw/ne/sw/se）：按当前 `viewport.k` 换算屏幕位移→world 尺寸，最小 180×100；按 Shift 保持原宽高比；改动前记 undo 快照，可 Ctrl+Z。
- 空白处 **Shift/Ctrl/Cmd+拖动** 显示选择框，松开按 world 矩形命中节点（与已选合并）；不带修饰键仍为平移（B0行为）。
- 键盘 Esc 同时取消拖线/缩放/框选状态；新连线/调整尺寸纳入现有600ms保存。
- 验证：`tsc --noEmit`、`npm run build` 通过；线上浏览器1440×1000：从A右侧连接点拖到B→1条边并选中；选中B后拖SE手柄→340×240→400×280；Ctrl+Z→340×240、Ctrl+Y→400×280；Shift拖空白框选后2节点全选/8个手柄；保存后 rev2 边1/400×280，刷新后仍1条边/400×280；0 JS异常/0 console error（截图 `migration_20261220/verify_236_b1_workbench.png`）。上线 `qingmeng-gpt:2.8.36`（digest `sha256:2aa13206dba57d6827bbf0c4022bfca73fadb9c832b7dd64b74b6eb107aaaddb`，DB快照 `/root/qingmeng_before_316.sql.gz` 96,895,362B，备份 tag `qingmeng/qingmeng-gpt:2.8.36-pre-210-20261228-044100`）。

## [2.8.35] 2026-12-28 00:20 — 无限画布对齐原项目 B0：画布库 + 全屏工作台

- 按原项目 basketikun/infinite-canvas (MIT, d9394509) 语义新建独立文档模型 `web-vue/src/user/canvas/{types,document,viewport,store}.ts`：`CanvasDocument{schemaVersion, nodes(type/title/position/width/height/metadata), connections, viewport{x,y,k}, backgroundMode}`；规范化丢弃坏节点/悬空边，`k`夹5–500；旧 `canvas_projects/rounds/notes` 一次迁移为 `canvas_documents`（旧数据保留不删）。
- 新增 `/canvas` **画布库**（卡片网格/新建/重命名/复制/删除/批量导出删除/导入 JSON/旧版画布入口），点卡片进 `/canvas/:id` **全屏工作台**；原 `/workshop/studio` 保留旧画布页（生图等旧功能仍可回退）。
- 全屏工作台：左栏节点列表+搜索；顶部项目名/保存状态/重置视图；底部 dock（新文本/图片、撤销重做、外观、删除）；缩放条5–500%、小地图、点阵/网格/空白；世界坐标滚轮绕指针缩放、空白拖拽平移、节点头部拖动、Shift/Ctrl 多选、双击空白新建、贝塞尔连线渲染（含16px hit、点选/Delete删边）、脏变更600ms自动保存+离开flush。
- 新增 creative state namespace `canvas_documents`（后端允许白名单+1 / 前端 union +1），沿用现有 owner cookie/CSRF/2MiB/revision。
- 重开顶部导航 `/canvas` 为画布库；工坊/对话画师带入画布的 `qm_canvas_prefill` 会新建画布文本节点（不再丢）；移动端侧栏抽屉+44px级按钮/无页面纵向滚动。
- 验证：`tsc --noEmit`、`npm run build` 通过；`pytest tests/test_user_creative_state.py tests/test_user_workshop.py tests/test_vane_workshop.py` 25 passed。线上真实浏览器1440×1000：旧 `canvas_projects`（2 rounds含parentId + 1 note）只迁移一次为1 doc/3节点/1连线，`canvas_documents` rev1、旧state保留；库显示「旧版迁移测试」「3节点·1连线」；工作台无页面纵向滚动（scrollH1000=innerH1000）、侧栏264px、滚轮100%→120%、添加文本后4节点、Ctrl+Z→3、Ctrl+Y→4、600ms自动保存rev2、刷新后4节点仍在；390×844无横向溢出、顶部栏不重叠、侧栏收起可菜单打开；0 JS异常/0 console error。原 `/workshop/studio` 仍保留旧版画布可回退。上线 `qingmeng-gpt:2.8.35`（digest `sha256:32a43e1830ddb31bfc4968c7f9101846cd822c69951620ab4107105bf40da7f2`，DB快照 `/root/qingmeng_before_315.sql.gz` 79,503,331B，备份 tag `qingmeng/qingmeng-gpt:2.8.35-pre-210-20261227-162426`）。

## [2.8.34] 2026-12-27 21:40 — 创意工坊首屏分页 + 后台加载（内容更快出现）

- `GET /api/user/workshop/items` 新增 `limit`/`offset`（0..200，默认0兼容旧响应）以及 `total` 返回；`compact=1` 时同样可分页。
- `WorkshopView` 首屏只请求48条轻量摘要（约8KB gzip），实测 `1.8–3.6s` 出现首屏24张卡片（改前整包约5.6s）；`totalCount`显示1036。其余点击“加载更多”按200条分页追加（`loadMore`，带loading态）；浏览器实测后台整包会与封面图片抢连接并挂60s+，因此不自动拉全量。刷新有 loadSeq 防旧请求覆盖。`KlongPromptsView` 之前已改compact。
- 验证：`tsc --noEmit`、`npm run build`、`pytest tests/test_user_workshop.py tests/test_vane_workshop.py` 12 passed。

## [2.8.33] 2026-12-27 21:12 — 展示图全量轻压缩（加载更快，省 50% 存储）

- 将 `data/workshop_covers` 全部 **1288 张**展示图从 640×640 WebP q82 重新编码为 **480×480 WebP q76**；文件名/`cover_url` 不变，数据库无需改动。
- 实测：总大小 **83.46MB → 41.73MB（-50%）**，平均 **63.2KB → 31.6KB**，最大 **195KB → 95KB**，单张最小3.4KB；480px 对当前260px卡片（约2x）与详情预览仍清晰，压缩克制。
- 另：2.8.32 的工坊列表已改摘要响应（gzip 98.7KB/5.6s）+ 详情懒取 full prompt；本次压缩进一步降低首屏24张图的传输量，解决“图看不到/加载太慢”。
- 验证：`pytest tests/test_vane_workshop.py tests/test_user_workshop.py` →12 passed；tsc/build通过；上线后页面首屏第一行4张封面全部 naturalWidth=480、dataURL 为本地 `/api/user/workshop/covers/...`，0 JS/console error；原640图备份保留在 `migration_20261220/workshop_covers_before_compress/`。
- 线上 `/data/workshop_covers` 还清理了2788张未被当前1036条作品引用的旧/重复图，目录由 `608MB` 降至 `34MB`（压缩1036张有效图+移除旧图）；GitHub仓库1288张压缩后约41.7MB（原83.5MB）。2026-12-27 21:15 CST 上线 `qingmeng-gpt:2.8.33`（`sha256:f879dcea4cddd43b030d660af587b9381030e17d116fe73db053cf414df313ce`），DB快照 `/root/qingmeng_before_313.sql.gz`（61,758,290B），备份 tag `qingmeng/qingmeng-gpt:2.8.33-pre-210-20261227-131504`。

## [2.8.32] 2026-12-27 20:30 — 修复创意工坊加载超时（无法连接服务器）

- **原因**：扩容后 `/api/user/workshop/items` 返回1036条含完整中文 prompt 的响应约2.36MB（gzip后约664KB）；在慢链路约需22s，超过用户端 axios 25s 超时，前端返回 `status=0`，显示“创意工坊加载失败 无法连接服务器，请检查网络后重试”。服务端日志均为200，非接口异常。
- **修复**：`GET /api/user/workshop/items?compact=1` 返回卡片轻量列表（仅卡片展示字段，prompt 为空、`compact:true`；实测 gzip `98,669B` / 5.6s，原完整响应 gzip `664KB` / 22s）。前端 WorkshopView / KlongPromptsView 用轻量列表；点开详情、复制完整提示词、带入画布/对话画师时，按需调用 `GET /api/user/workshop/items/{id}` 取完整 prompt。默认无 `compact` 参数仍返回完整旧格式，兼容原有 API。
- `workshopApi.itemsCompact()` + 列表 `compact` 类型；用户端 axios 总超时25s→45s（工坊轻量列表60s）；KlongPromptsView 同样懒取完整 prompt。
- 验证：`tsc --noEmit`、`npm run build` 通过；`pytest tests/test_user_workshop.py tests/test_vane_workshop.py` 12 passed。20:31 上线后用户端实测：`?compact=1` HTTP200、gzip `98,669B`、5.6s；页面24张首屏卡片加载成功，点开详情打开并显示完整 prompt，0 JS/console error。首版2.8.32“prompt截220字”仍gzip350KB/15s，已改为纯摘要字段；镜像 digest `sha256:6871a8794260c8a8f53efa020fc36787e8a1f7c82a10e8f578542bfb96301cca`，DB快照 `/root/qingmeng_before_312.sql.gz`（58,387,406B），备份 tag `qingmeng/qingmeng-gpt:2.8.32-pre-210-20261227-123120`。

## [2.8.31] 2026-12-27 19:50 — 创意工坊扩容：1036条中文作品 / 1036张独立本地封面

### Changed — 创意工坊不再只有28条、不再同主题共用拼图封面
- 接入系统内置提示词库中文条目：同步 DavidWu 提示词源（494条，含「UI与界面/信息图设计/海报设计/摄影/插画/3D」等分类；分类写入 `category` + `tags` 供页面筛选），启用已缓存但停用的 freestylefly 中文源；提示词库 1747条中共筛出 **1203条中文标题+中文 prompt**（不翻译英文条目，英文 prompt 541条、英文标题3条排除）。
- 按提示词内容批量判定 `image_mode`：最终 **270 edit / 766 generate**（1203候选中原 blank 的通过 gpt-6 文本分类；DavidWu 分类原样保留；8条失败批走关键词 fallback）；UI 显示 图片编辑/图片生成 徽章并按模式可用。
- 封面本地化：原预览可用的 1082 条下载并转 640×640 WebP；没有有效预览的用号池 `gpt-image-2`（auto-fill 提示词）生成；再按图片内容 sha256 去重（949 unique），对60条重复封面重新用号池生成59张新封面，最终保留 **1008条提示词作品 + Vane 28条 = 1036条**，**1036张封面内容全部唯一**，全部为 `/api/user/workshop/covers/<hash>.webp` 本地 URL。未上架：12条无封面、183条内容重复（避免“图全一样”）。
- Vane 28条每条改用按该模板 prompt 由号池生成的独立封面（原7张拼图联系表→28张各自封面）；`build_vane_workshop_skills.py` 改为按 `prompt_item_id` 生成稳定 md5 cover 名，`themes.cover_url` 指到各主题首条。
- `.gitignore` 增加例外：`data/workshop_covers/*.webp` 纳入 Git；1288张封面 WebP（约80MB）随仓库/部署包分发，staging 会复制进镜像并同步到 `/data/workshop_covers`。`tests/test_vane_workshop.py` 增加28条独立封面断言。

### Verification
- `pytest -q tests/test_vane_workshop.py` → 6 passed；最终全量 pytest / tsc / build 见部署记录。
- 线上数据：1036条全部 published、`image_mode` 无空、cover_url 全部本地且文件存在；封面 sha256 1036个唯一；分类：UI与界面147 / 人像/角色146 / 摄影136 / 信息图设计93 / 场景/叙事82 / 海报设计77 / 动漫/插画63 / 插画/艺术50 / 3D/手办/潮玩49 / 产品展示图47 / 古风/历史33 / 文档设计29 / 其他20 / Logo设计16 / 建筑/空间8 + Vane主题。
- 2026-12-27 19:57 CST 上线 `qingmeng-gpt:2.8.31`（`sha256:b39a0cd6b3c1acce5fe74b7d93e6b781626ecb6bc97d16bf247d12d90e3e7c76`），`/version=2.8.31` healthy；DB 快照 `/root/qingmeng_before_311.sql.gz`（56,924,999B）；备份 tag `qingmeng/qingmeng-gpt:2.8.31-pre-210-20261227-115657`。临时用户实测：用户端 `/api/user/workshop/items` total=1036、uniqueCovers=1036、allLocal=true，抽10张封面 HTTP 200/640×640（含0/27/28/300/700/1035），页面首屏24张图自然加载；0 JS/console error。临时用户已清理。

## [2.8.30] 2026-12-27 17:50 — G07 异步创作任务 / 任务历史 + G15 后台窄屏（正式版）

### Added — G07 统一图片生成任务 / 历史 / 重试
- 新表 `portal_creative_tasks`（id 32hex、user_id、kind=image.generate、status queued/running/succeeded/failed、request_json、result_json、error/error_code、call_id、retry_of、request_key、created_ns、时间戳）；新 `services/creative_task_service.py`（进程内 ThreadPoolExecutor，默认2 worker，状态机、异常脱敏、结果压缩<900KB、请求大小上限、stale recovery、并发/重试幂等）。
- `api/user_workshop.py` 抽出 `prepare_workshop_generate_request()` / `run_workshop_generate_core()`，同步 `/api/user/workshop/generate` 与异步 worker 共用同一计费/内容审核/渠道/owner 日志/资产捕获；原同步接口保留。新增：`POST /api/user/workshop/tasks`（202；同 owner 同请求进行中合并返回200同 task）、`GET /api/user/workshop/tasks`（owner/status/limit/offset分页倒序）、`GET .../tasks/{id}`、`POST .../tasks/{id}/retry`（仅failed→新子task；重复retry返回同一子task）。owner隔离404、CSRF、错误码、stale中断→failed `task_interrupted`/可重试。
- 前端 `workshopApi.generate` 透明异步：提交 task→每1.2s轮询→succeeded 返回原 generate 结果形状（所有现有生成入口不改即走异步）；failed 抛 `WorkshopTaskError`（中文+code）；瞬断0/429/5xx最多5次、404 fatal、poll Promise 去重、页面卸载取消。新 `/user/#/tasks`「任务历史」：全部/运行中/成功/失败筛选、分页/加载更多、2s 自动跟踪、刷新续查、缩略图/原图、error+error_code、失败重试防连点、390px；侧栏入口。

### Fixed — G15 后台 P2 窄屏
- `ConsoleSegmentedTabs` 新增 `wrap`（≤1200px 自动 grid 换行；用户中心 390→4行12tab全可见，1440单行）；`userCenterResponsive.ts` ResizeObserver 按内容宽切换；后台用户日志/模型价格在窄屏转卡片（390/768 可读、全部操作可达；1440 无内滚），搜索/详情/同步dialog/能力modal 保留；task69 QA 三视口 allError0。

### Validation
- `pytest -q` → **1545 passed, 1 skipped**；`tsc --noEmit`、`npm run build` 通过；G07 static 57/57、browser 326/326（原285+41新；0 JS/console error）；新 `tests/test_creative_tasks.py` 10 passed（create/worker/失败→重试/去重/owner/CSRF/stale/压缩/全量回归）。

### Verification — 2.8.30
- 真实线上临时用户：`POST /api/user/workshop/tasks`（gpt-image-2）→202 queued；立即同请求重发→200 同 task（running，不重复建）；轮询→succeeded，result data[0].url 为 `https://free.317ak.cc/images/...` 本地 URL；对 succeeded 调 retry→400 `task_not_retryable`；list total=1。`/user/#/tasks` 任务历史页加载 1 张任务卡（成功 / gpt-image-2 / 1024x1024 / 打开原图），0 JS/console error。临时用户已连同 `portal_creative_tasks`/资产/钱包等清理。
- 部署：2026-12-27 17:51 CST `qingmeng-gpt:2.8.30`（`sha256:2eb03a39aff4e5edc6e27002012d0c4f54ed1a540746c4170040306c016e8cde`），`/version=2.8.30`、healthy；DB 快照 `/root/qingmeng_before_310.sql.gz`（53,948,726B）；备份 tag `qingmeng/qingmeng-gpt:2.8.30-pre-210-20261227-095156`。

## [2.8.29] 2026-12-27 17:00 — 创意深化：G10 批注、G08 云同步、G15 响应式修复（正式版）

### Added — G08 创意状态服务端持久化
- 新表 `portal_creative_state(user_id, namespace, state_json, revision, updated_at, created_at)` + `services/user_creative_state_service.py` + `api/user_creative_state.py`（cookie+CSRF）：`GET/PUT/DELETE /api/user/creative/state/{namespace}`，13 个白名单 namespace，2MiB/层深32/仅JSON，revision 乐观锁/409 current、LWW（base_revision=null）、幂等 delete、owner隔离。
- 前端云同步 `useCreativeCloudState`/`CreativeCloudStatus`：`genbox_library`、`klong_chat`、`klong_sessions`、canvas 六 namespace；远端有则替换并写 scoped local；远端空而本地有→ seed PUT(base0)；本地改动 500ms 去抖 PUT（带 revision+CSRF），防 echo/循环/旧用户串；409 保留 local、停止自动重试并提示；404/离线本地仍可用。三页显示云同步状态。

### Added — G10 GenBoxEdit 批注补全
- `DrawShape.text`（矩形/椭圆/箭头/画笔通用文字输入、舞台标签、导出PNG fillText、prompt 带图形文字）；全页撤销栈 `{prompt,annotations,shapes,versions,activeId}`，350ms防抖+Ctrl/Cmd+Z/Ctrl+Shift+Z/Ctrl+Y，undo/redo 与 G03 localStorage 持久化兼容；8点拖拽/缩放手柄（390/1440 坐标验证）；橡皮整形状 bbox 擦除（保留文字批注）；顶部撤销重做工具栏。

### Fixed — G15 QA 验收修复
- QA 报告确认 0 P0 / 2 P1 / 8 P2，0 JS error，42 次页面加载无页面级横向溢出。已修：768 用量表格被裁（`user.css` 表格卡片断点 720→900）；≤900 模型广场筛选墙改为默认收起（390 首卡 top 2205→758 <844，768 1992→545，1440 不变）；多处触控目标补≥24px；画布便签 textarea 加 aria-label；warning badge 对比度4.36→≥4.5；后台 `<html lang>` 改 zh-CN。
- 未做（记录）：后台可选 P2 窄屏内部滚动（用户日志/模型价格/segmented tabs）；G07 异步任务表/视频等仍在 backlog。

### Validation
- `pytest -q` → **1535 passed, 1 skipped**；`tsc --noEmit`、`npm run build` 通过。
- G10 browser 239/239（含旧205+34）、G08 static 47/47、browser 285/285（含旧239+46）；G15 sweep 3视口×13用户路由 tiny/unlabeled/noName/contrast/clipped/errors全0（allError0/unhandled[]）。

### Verification — 2.8.29
- 真实线上临时用户：`klong_chat` 初始 exists=false/revision0；PUT(base_revision0) 200→rev1；stale PUT(base0) 409 `state_conflict`；正确 base PUT→rev2；GET state 同步；DELETE 200 deleted=true；0 JS/console error。G08 云同步三页 UI 与 G10 批注/撤销（239/239）、G15 390/768/1440 sweep 结果以合并前 mock 验收为准。
- 部署：2026-12-27 17:02 CST `qingmeng-gpt:2.8.29`（`sha256:f3624d7c6d2fd757960c661b9cc27711e85491b5eb6bbcab77737fc77bad2a02`），`/version=2.8.29`、healthy；DB 快照 `/root/qingmeng_before_309.sql.gz`（51,504,776B）；备份 tag `qingmeng/qingmeng-gpt:2.8.29-pre-210-20261227-090154`。

## [2.8.28] 2026-12-27 15:32 — 企业化升级第一批：Vane 中文工坊、用户日志、个人资产、渠道本地化、安全加固（正式版）

### Phase 1 — 内容 / 用户日志 / 清理 / 界面
- **Vane 中文工坊**：新增 `services/vane_workshop_skills.json`（7 主题×4=28 条中文模板，固定 commit `82cce895...`，MIT 来源/credit/original_path/license）+ 7 张本地 640px WebP 封面；`import_vane_workshop_skills(replace)` 幂等 upsert/同事务删旧；`export_snapshot/restore_snapshot` 可回滚；admin `POST /api/admin/workshop/import-vane`。旧 2536 条已备份到 `migration_20261220/workshop_items_backup_before_vane.json`，部署后由 CLI `workshop_vane_migrate.py` 备份校验+替换（详见报告）。
- **用户日志**：新 `call_record_owners(call_record_id, sequence, owner_user_id, caller_scope)` 附属索引（create_all 自动建，不改旧表列）；LoggedCall / image_task / editable_file 所有写路径记录 owner+scope；旧记录可从 billing.call_id、user key owner、payload reliable 回填（`scripts/backfill_call_record_owners.py`，dry-run/idempotent，不猜 key_name）。新 `GET /api/admin/user-logs`（admin）只返回 caller_scope=user，same CallSummaryPage，多 user_id/user_email；总 `/api/logs` 和统计仍全量不变。后台用户中心新增独立「用户日志」tab（筛选/分页/详情）。
- **清理**：实际调度正常每 30 分钟；`/api/system/load` 之前未透出 cleanup，已补 `cleanup`/`retention_cleanup`；新只读 `GET /api/images/retention-cleanup/audit`；真实 `_delete_local_copies` 接入用户资产引用保护；旧 preview 改纯只读 audit（不再写 index、不再把 pending 算可删）；每次图片清理写 `image_auto_cleanup_done` 日志。pending257/2.47GB 历史 imagebed 上传遗留只审计未删（需确认后处理）。
- **侧栏**：`.up-topnav__actions` 加 margin-left:auto，<1180 折叠导航后菜单/主题/头像按钮组靠右，不再贴品牌。

### Phase 2 — 用户资产库 / 渠道本地化
- 新 `portal_user_assets` 表 + `services/user_asset_service.py` + `api/user_assets.py`：list/add/delete/export ZIP，owner 隔离（他人 404）、URL 只允许同源/`/images/` 本地前缀、sha256/URL 去重、默认 2GB/用户配额、单次 ZIP 100 张/500MB、原始 master 文件不删。
- 前端 `/user/#/assets`「我的资产」页：quota、搜索/prompt/model/来源筛选、加载更多、分页多选/全选已加载、单张下载、批量 ZIP 下载、删除、390px。
- 创意 `workshop/generate` / `edit` 成功后 best-effort 自动 capture 同源本地结果到用户资产（owner、call_id、model、prompt；失败不影响响应）；旧 localStorage 媒体库仍保留。
- openai-compatible 渠道图本地化：新 `services/creative_media_localizer.py` 下载上游 URL（SSRF 防护：仅 http(s) 公网、拒绝 private/loopback/metadata、禁重定向或逐跳重验、60s、30MB、magic bytes png/jpeg/webp/gif）→ `image_storage_service` 本地落盘 → 返回本地 `/images` URL；b64 也落本地；失败明确错误不回退临时外链；upstream URL 仅服务端审计。

### Phase 3 — 注册、认证与安全
- 认证：重置密码码 5 次失败作废+600s 锁+IP/email 限流；2FA 防 TOTP 重放/5 次失败锁/IP限流；发码/注册/登录/passkey 限流与枚举统一；可选强制邮箱验证 env、弱密码策略；`services/auth_rate_limit.py` 共享限流器。
- 安全：`openai_tool_bridge` 普通文本 echo→tool_calls 默认关闭（`OPENAI_TOOL_BRIDGE_ECHO_TOOLCALLS` 可开回，显式信封仍保留）；`QINGMENG_TRUSTED_PROXIES` 可信 XFF（默认 only loopback），统一 `request_client_ip`；`/v1` 非图片错误脱敏；`/docs` `/redoc` `/openapi.json` 默认关闭（flags 可开）；登录/注册/创意小 JSON body 2MiB 限制；安全头 + Report-Only CSP；`.dockerignore` 排除 `scripts/_*`/敏感文件、Dockerfile `--forwarded-allow-ips 127.0.0.1`（新镜像 stage 也覆盖 CMD）、scripts/_* 凭据字面量改 env（S-01）。
- **生产必须**：compose 透传 `QINGMENG_TRUSTED_PROXIES=127.0.0.1/32,::1/128,172.19.0.1/32` 等 5 个 env；已随本版部署脚本注入生产 compose。`email_verification_required` 保持 true。

### Phase 4 — 定价同步 UI
- 后台定价页占位「价格来源与同步」→ 真入口「同步官方价格」`ModelPriceSyncDialog`：LiteLLM 价格 / models.dev 介绍两 tab，读 settings/fx/markup，preview→选择→确认→apply；默认不选、manual_locked 禁选、显式覆盖 manual、run_id/元数据/警告/结果展示、成功后刷新价格表。

### Validation
- `pytest -q` → **1522 passed, 1 skipped**；`tsc --noEmit`、`npm run build` 通过；新建测试覆盖 Vane 导入/用户资产/日志归属/清理审计/渠道本地化/2FA/限流/安全头等。

### Verification — 2.8.28
- 真实线上：Vane 迁移 `plan` 检到备份指纹不一致（API对照2536相同），用 `replace --apply --overwrite-backup` 重写当前DB备份（2536）后原子删旧→导入 **28条 / 7主题 / 100%中文**，7封面进 `/data/workshop_covers`，用户端工坊/封面200；真实用户资产 POST 200→export application/zip 1,907,289B→delete200；seedream-5.5 在 huihua 组生成 HTTP200，返回 `https://free.317ak.cc/images/...` 本地URL（非r2外链）并自动进入「我的资产」1条（source workshop）。后台用户日志回填 dry-run `scanned7569 filled724`，apply后 `GET /api/admin/user-logs total=724`（success691/text28/failed0/limited5）、总 `/api/logs total=7569` 仍全量。
- 安全/清理：`email_verification_required=true`；`/openapi.json,/docs,/redoc`=404；`/user/` 安全头 nosniff/SAMEORIGIN/Referrer-Policy/Permissions-Policy + CSP Report-Only；`QINGMENG_TRUSTED_PROXIES` 生效（user.login 审计 IP=真实112.33.25.159，不是网桥IP）；`/api/system/load cleanup.at=2026-12-27 15:34:59`、retention state error null。清理审计确认调度每30分正常；pending257/2.47GB历史遗留未删（待确认）。
- 部署：2026-12-27 15:34 CST `qingmeng-gpt:2.8.28`（`sha256:00f50e6cda6461ebed157654d36f464c7d214768b08314d4d6a2860f488b1497`），`/version=2.8.28`、healthy；DB 快照 `/root/qingmeng_before_308.sql.gz`（56,380,828B）；备份 tag `qingmeng/qingmeng-gpt:2.8.28-pre-210-20261227-073432`。compose备份 `docker-compose.yaml.before-2.8.28`。

## [2.8.27] 2026-12-27 12:37 — 模型能力元数据：尺寸/张数/蒙版按模型约束（G12）

### Added — 后端模型能力元数据
- 新 ORM/表 `portal_model_capabilities`（model PK, size_options_json, max_n, supports_mask, supports_stream, output_formats_json, updated_at，create_all 自动建）；`default_model_capabilities()` 默认：自动+1024x1024+1024x1536+1536x1024、max_n 4、supports_mask true、supports_stream false、output_formats ["png"]。
- `model_profile_service`：`get_detail()` 永远带 capabilities；保存/删除 profile 同步；`normalize_model_capabilities` 严格校验（size_options≤12×60、max_n 1..8、bool、output_formats≤8×32、未知字段拒绝）；部分更新保留其余字段。
- `ModelProfilePayload.capabilities` 可选；普通资料保存未提交 capabilities 不改能力行；无记录用默认。`/api/user/pricing`、`/api/user/creative/catalog` items 都透出 capabilities；catalog revision 纳入 capabilities。

### Changed — 前台按能力生成约束
- 新 `useModelCapabilities`：缺省回退旧四档/max_n=4/supports_mask=true；尺寸不在新选项时回退自动或首项；count clamp 1..max_n（无选中项时不误改）；GenBox 多选取 size_options 交集+min max_n。
- GenBox、Klong、WorkshopStudio、WorkshopCreate 的尺寸/张数 option 由 capabilities 生成；Klong `supports_mask=false` 时隐藏/禁用蒙版上传与在线画蒙版、清已选蒙版并双重 guard，true 时保留现功能；提交/重跑时校验 size/n（旧节点不合法会报错不发请求）。
- 管理端 `ModelProfileEditorModal` 新增「模型能力」区：尺寸选项 `value|label` 文本、最多12项，最大张数1–8，支持蒙版/流式，输出格式，解析预览，恢复默认只填表单，保存后回填；仅能力字段变更才提交 capabilities，普通资料保存不重置。

### Validation
- 全量 `pytest -q` → **1341 passed, 1 skipped**（127.47s）；`npx tsc --noEmit`、`npm run build` 通过。
- 单测/验收：capabilities 26 passed + related66；前台 static 38/38、browser 158/158（含旧 136）、旧回归17/40/56/25/34/28；管理端 mock 29/29；0 JS/console error。

### Verification — 2.8.27
- 线上管理员 `GET /api/admin/model-profiles/gpt-image-2` 返回默认 capabilities：4 个 size_options（自动 + 3 档）、max_n4、supports_mask true、supports_stream false、output_formats ["png"]。真实临时用户 `GET /api/user/creative/catalog?operation=image.generate` 与 `/api/user/pricing` 所有 item 均含 capabilities（allHave=true）；Klong 页尺寸下拉显示 `自动/1024 × 1024/1024 × 1536/1536 × 1024`、张数 `1–4`；0 JS/console error。
- 部署：2026-12-27 12:39 CST `qingmeng-gpt:2.8.27`（`sha256:26ed192490c5a166fb74df3c7aed3a03572e00aad0845e707897a945765d3dff`），`/version=2.8.27`、healthy；DB 快照 `/root/qingmeng_before_307.sql.gz`（49,109,107B）；备份 tag `qingmeng/qingmeng-gpt:2.8.27-pre-210-20261227-043915`。

## [2.8.26] 2026-12-27 12:12 — 四个创意菜单中文化：图像工坊 / 对话画师（正式版）

### Changed — 中文菜单名
- 侧栏：`GenBox` → **图像工坊**；`Klong` → **对话画师**；保留 `创意工坊`、`无限画布`。
- 路由/页面标题：GenBox 系列 → `图像工坊 · 多模型对比`（创作台路由标题 `图像工坊`）、`图像工坊 · 精准改图 / 媒体库 / 扩图 / 抠图`；Klong → `对话画师 · 智能体工作台 / 提示词画廊 / 蒙版编辑`。
- 同页可见文案同步：跨功能带入按钮/toast/确认框、页面说明/eyebrow、来源标签、参考图/蒙版/模型设置/历史会话等；用户端界面不再显示 `GenBox` / `Klong` 品牌名（路由、存储键、代码标识符、文件名未改，旧数据/深链不受影响）。
- 验证：`npx tsc --noEmit`、`npm run build` 通过；替换只落在 13 个 `.vue`/router 文件（44 行），未改 API/计费/后端。

### Verification — 2.8.26
- 真实线上 Edge 验收：`/user/#/genbox` 页面标题「图像工坊」；子页标题「图像工坊 · 精准改图 / 扩图 / 媒体库 / 抠图」；`/klong` 为「对话画师 · 智能体工作台」、提示词画廊「对话画师 · 提示词画廊」；各页 `document.title` 也同步中文，正文无 `GenBox`/`Klong` 旧品牌名，0 JS 异常/0 console error。路由地址（`/genbox*`、`/klong*`）和 localStorage 键未变，深链/旧数据继续可用。
- 部署：2026-12-27 12:13 CST `qingmeng-gpt:2.8.26`（`sha256:2d66ac874edf900e4c2463a0be3e697241e4287be238eee88cb204082c4ce2d8`），`/version=2.8.26`、healthy；DB 快照 `/root/qingmeng_before_306.sql.gz`（48,440,229B）；备份 tag `qingmeng/qingmeng-gpt:2.8.26-pre-210-20261227-041305`。

## [2.8.25] 2026-12-27 11:20 — 创意深水区：刷新可恢复、在线蒙版、扩图校验、画布对齐（正式版）

### Added / Changed — 四个并行前端任务合并
- **G03 持久化**：新 `genboxHistory.ts`；GenBox 对比 runs（max12）和改图 versions+activeId（max20）按用户 scoped localStorage 持久化。刷新恢复顺序/图片/提示词；`running` 恢复为“页面刷新导致中断，可点重试”，不自动重跑，rerun 可用；blob/超大 data URL 安全降级；新增清空历史 confirm（清版本+activeId，不影响媒体库/其他用户/后端）。
- **G09 Klong 在线蒙版**：新 `KlongMaskEditor.vue`（AppDialog 900px，参考图底图）；画笔/橡皮、笔刷大小、24 步撤销/重做、清空、反选；按自然尺寸导出同尺寸 RGBA PNG（蓝色覆盖=透明=重绘，未覆盖=白=保留），写回现有 maskFile/maskPreview（`在线蒙版.png`），清除蒙版联动；尺寸不一致 alert+禁用应用、重开可从 alpha 反演已有蒙版、DPR2/CSS 缩放坐标正确；无参考图或生成中禁用。`workshopApi.edit` 格式未动。
- **G11 扩图结果校验**：新 `genboxExpandCheck.ts`；生成后比较目标/实际 naturalWidth/Height 必须 exact，中心 50% 区域缩放 64×64 比 RGB 平均通道差（阈值 24/255）；尺寸/中心不通过显示 badge 并阻止存媒体库，提供重新校验/重新生成/“仍要保存…”二次确认；跨域只做尺寸校验并 warning 不阻断；缺画布数据 skipped 不误报。
- **G13 画布增强**：WorkshopStudio 多选≥2 显示 6 种对齐 + 水平/垂直等距分布（等距需≥3；按节点包围盒/DOM尺寸，保持选择，进入现有 undo，notes/未选不动）；悬停/选中直接上下游节点与连线高亮（is-upstream/is-downstream/is-lineage/is-dimmed），其余边淡化，不改 parentId/schema。
- 验证：各任务 mock browser 136/136（G03）、49/49（G09）、78/78（G11）、182/182+静态27（G13），旧回归全部通过；合并后 `tsc --noEmit`、`npm run build` 通过（user bundle 含全部新 class/文案）。0 JS/console error。

### Verification — 2.8.25
- 真实线上临时用户登录后五页冒烟：`/user/#/genbox`、`genbox/edit`、`genbox/expand`、`klong`、`canvas` 均加载 `.up-view`，Klong 页面已出现「在线画蒙版」；0 未捕获 JS 异常/0 console error。详细交互断言由合并前的 headless mock 验收完成（G03 136/136、G09 49/49、G11 78/78、G13 182/182 + 静态 27），状态已清理。
- 部署：2026-12-27 11:22 CST `qingmeng-gpt:2.8.25`（`sha256:7a6638f860408fd08ed2182f7d13ba888072285c1ce0daaef41afea10516577c`），`/version=2.8.25`、healthy；DB 快照 `/root/qingmeng_before_305.sql.gz`（48,407,832B）；备份 tag `qingmeng/qingmeng-gpt:2.8.25-pre-210-20261227-032201`。

## [2.8.24] 2026-12-27 10:44 — 修复创意入口绘制中的转圈加载动画（正式版）

### Fixed — loader 图标从不旋转
- 根因1：四入口所有等待态都使用 `<UiIcon name="loader">`，但 `UiIcon` 只是静态 SVG，没有绑定旋转动画；仅 `WorkshopCreateView` 有一条指向不存在类名 `.up-iconglyph` 的无效 CSS，其余按钮/画布等待/GenBox/Klong 等待都没有动画。
- 根因2：Windows「减少动画」会让 `prefers-reduced-motion: reduce` 匹配，旧 CSS 对 loader 也设 `animation:none`；本机 Edge `matchMedia` 实测 `reduce=true`，就绪态 `computed animationName=none`（2.8.23 线上中间热修的遗漏）。
- 修复：`UiIcon` 在 `name === 'loader'` 时自动加 `up-icon--spin`；`user.css` 增加 `up-spin 0.85s linear infinite` + `transform-origin`；小尺寸 loader 加载指示器在 reduced-motion 下仍保持旋转（本次用户明确反馈静态转圈无反馈），其余装饰动画照旧尊重 reduced-motion；删除 WorkshopCreate 里失效的局部 CSS。
- 覆盖所有复用 `UiIcon loader` 的位置：四个功能的主按钮、画布节点等待、GenBox 并排对比等待、Klong 生成中等待、助手/提示词优化中状态；其它用户端页面共用此图标也一起生效。
- 验证：`tsc --noEmit`、`npm run build` 通过；build 产物包含 `up-icon--spin` / `up-spin`；部署后 Edge（`prefers-reduced-motion: reduce` 仍为 true 的本机）实测生成中 `.up-icon--spin` 的 computed `animationName=up-spin`、`animationDuration=0.85s`、`animationPlayState=running`。

### Verification — 2.8.24
- 10:43 CST 上线后，真实临时用户在 Klong 发送消息期间：`busy=true`，页面 `.up-icon--spin` 数量1，getComputedStyle 返回 `animationName=up-spin`、`0.85s`、`running`；本机 matchMedia(`prefers-reduced-motion: reduce`) 仍为 `true`，说明修复不再被 Windows“减少动画”吞掉。页面 0 JS 异常/0 console error；loader 全局共用 `UiIcon`，四入口的按钮/等待块均同步生效。
- 部署：`qingmeng-gpt:2.8.24`（`sha256:41f6844ebea6492ac1c5b5ab7666b43318e63fe9489a36a7e04a025b265c2e73`），`/version=2.8.24`、healthy；DB 快照 `/root/qingmeng_before_304.sql.gz`（48,316,761B）；备份 tag `qingmeng/qingmeng-gpt:2.8.24-pre-210-20261227-024312`。注：2.8.23 是 10:35 CST 的线上中间热修（未推送 git），发现 `prefers-reduced-motion: reduce` 仍把 loader 设 animation:none 后，由 2.8.24 修正并正式推送。

## [2.8.22] 2026-12-27 10:05 — 四个创意入口加“使用分组”下拉（切组自动重载模型）（正式版）

### Added — 分红可选（6 个创意视图）
- 新 `components/CreativeGroupSelect.vue` + `composables/useCreativeGroups.ts`：加载 `/api/user/pricing/groups`，`<select>` 显示「分组名 · 倍率」；切换调 `selectPricingGroup` → `portal.refresh()` → 重载 catalog；期间禁用 + aria-busy + 状态文案，失败 inline role=alert 并回滚选中值。
- `WorkshopCreateView`、`WorkshopStudioView`、`GenBoxView`、`GenBoxEditView`、`GenBoxExpandView`、`KlongView` 六个入口都放置「使用分组」下拉；默认组看不到的 huihua 模型，在创意入口内切换后即可选择，不需要先跳模型广场。
- `useCreativeCatalog` 增加全局 revision / epoch / pendingLoads：分组切换时活动的 composable 自动重新请求；旧组在途响应按 epoch 丢弃；catalog autoLoad:false 的 WorkshopCreate 也会随后重载；已选模型自动 fallback 到新组首个可调用模型/空态；logout/401 的 reset 不触发重载，避免 401 loop。
- 验证：`tsc --noEmit`、`npm run build` 通过；子代理 headless 92/92（切组/fallback/GenBox多选/chat/Klong/失败回滚/空组/六页可见）、static 34/34、旧回归 40/40/56/56/25/25/28/28 全过；0 JS/console error。

### Verification — 2.8.22
- 真实线上 Edge：临时用户进入 Klong，看到「使用分组」下拉 `默认分组 · x1 / 绘画 · x1`；切到 `绘画` 后 `current_group_id=2`，同一页下模型选项出现 `seedream-5.5 · ¥0.10 / 张`、`seedream-5.5-b · ¥0.10 / 张`（catalog hasSeed=true），无需去模型广场；切回默认分组后 `current_group_id=1`、seedream 消失；无 JS 异常/控制台错误。
- 部署：2026-12-27 10:07 CST `qingmeng-gpt:2.8.22`（`sha256:78ca99d874897ccf17aa6f0a6a27b0eb4c02732d5e3758f4cc2dd1b61ce1d863`），`/version=2.8.22`、healthy；DB 快照 `/root/qingmeng_before_302.sql.gz`（48,042,722B）；备份 tag `qingmeng/qingmeng-gpt:2.8.22-pre-210-20261227-020721`。

## [2.8.21] 2026-12-27 09:17 — 创意四入口接通 OpenAI 兼容渠道（huihua seedream）+ 模型选择下拉框（正式版）

### Added — P1 OpenAI-compatible creative adapter
- 新增 `services/creative_adapters/openai_compat.py` 并注册 `protocol=openai`：支持 chat.complete、image.generate、image.edit；按 channel base_url 归一化到 `/v1/chat/completions|/v1/images/generations|/v1/images/edits`（兼容末尾 `/` 或已有 `/v1`）；`api_key_sealed` 只在 server-side Authorization 头解密使用，不进日志/响应。
- creative catalog eligibility 增加 adapter_is_ready：openai 渠道必须有 key + http(s) base_url，capability 决定 operation（id2 当前 caps=`image` → 只开放 image.generate；无 image_edit 不开放 edit）；official 优先；`resolve` 返回 channel_id/protocol，`LoggedCall` 记 route metadata（无 secret）。
- 错误映射：401/403 → 502 upstream_auth_error，429 → 503 upstream_rate_limited，5xx → 502 upstream_error，timeout → 504 upstream_timeout，坏 JSON → 502 upstream_error；失败经 LoggedCall 记录且不扣费。
- 当前生产 id2（base_url=https://api.klong.lat/，groups=[huihua]，models=seedream-5.5/5.5-b，capabilities=image）将只在 huihua 分组的 creative catalog / image.generate 中出现；default 组看不到。测试全部 mock HTTP：19 passed；全量 pytest 1315 passed, 1 skipped。

### Changed — 模型选择统一改下拉框
- WorkshopCreateView、WorkshopStudioView 平铺模型按钮改 `<select>`（显示名 · 单价/免费）；GenBoxView 多模型对比改默认收起的 `<details>` 下拉勾选清单 + 已选 chips/summary（支持 Esc、至少1个、最多4个、运行中禁用）；GenBoxEdit/Expand/Klong 原本已是 select 未改。目录 loading/error/empty、fallback、operation 切换（编辑/生成/助手）、价格/预估文案均保留。
- 验证：`tsc --noEmit`、`npm run build` 通过；子代理截图 / 交互 60/60、静态 25/25、旧回归 40/40/56/56/28/28 通过；0 JS 异常/0 console error。

### Verification — 2.8.21
- 真实线上：临时用户 default 组 catalog `image.generate` 为 7 个官方模型、不含 seedream；模型广场将当前使用分组切到 `绘画 huihua` 后 catalog 为 9 个（官方 7 + `seedream-5.5` / `seedream-5.5-b`），`hasSeed=true`。调用 `/api/user/workshop/generate` model=`seedream-5.5` 返回 **HTTP 200 + 1 张图 URL**（r2 图床 URL，生成端点 `https://api.klong.lat/v1/images/generations`）；无 JS 异常/控制台错误。测试临时用户的 10 元测试余额和用户记录已清理。
- 部署：2026-12-27 09:19 CST `qingmeng-gpt:2.8.21`（`sha256:55f870fe306b9cdb0867a4b3b80f8e2c5a3c0d4713804b7f3f6c88200f4bec71`），`/version=2.8.21`、healthy；DB 快照 `/root/qingmeng_before_301.sql.gz`（50,707,819B）；备份 tag `qingmeng/qingmeng-gpt:2.8.21-pre-210-20261227-011926`。

## [2.8.20] 2026-12-27 08:46 — 创意统一能力目录(P0)、模型价格同步预览、无配额账号文本可用（正式版）

### Added — 创意四入口统一能力目录（P0）
- 新 `GET /api/user/creative/catalog?operation=chat.complete|image.generate|image.edit`（cookie portal 用户）与 `services/creative_catalog_service.py`：统一 eligibility = 价格启用 × 分组可见 × 启用渠道/分组命中 × 模型绑定 × 渠道能力 × adapter 已实现 × 计费单位/模型类型；返回 callable items、operations、价格、empty_reason。
- 新增 `services/creative_adapters/{__init__,official}.py`、`services/creative_invocation_service.py`、`api/user_creative.py`；`api/user_workshop.py` 三个 cookie 端点（generate/edit/assistant）改走 catalog + official adapter，不再调用 `ensure_image_model`/`ensure_chat_model`（`/v1/*` 保持原样）。
- `ensure_official_channel()` 幂等补 `text,image,image_edit`；`ChannelEditorModal` 支持「图片编辑」能力，保存不会丢 image_edit。
- 前端 `useCreativeCatalog` composable；Workshop/Create/Studio、GenBox/Edit/Expand、Klong 全部改从 catalog 选模型，按操作（生图/编辑/助手）切换，取消参考图回到 image.generate；不再本地按 kind 过滤 pricing。**P1 OpenAI-compatible 渠道适配器未做**：seedream 等渠道模型暂不进 creative catalog/不会发实际调用（不再走旧 400）。

### Added — 模型价格/介绍同步后端 MVP
- 新 `services/model_price_sync_service.py` 与 `/api/admin/model-price-sync/*`：LiteLLM 价格 JSON（USD→CNY，fx/markup 显式可配）+ models.dev 模型介绍 preview；默认任何已存在价格行/资料视为人工锁定，preview 不写库，apply 需 confirm+显式模型清单+run_id；支持手工覆盖显式参数、同 run 幂等、live 重查锁；未接前端 UI。

### Fixed — 无绘画配额账号不再占用图片请求（文本仍可用）
- 根因：成功扣到最后额度后/confirmed zero 经 `_normalize_account` 被设成 `image_quota_unknown=True`，而 index 与 gateway-trust 路径把 unknown 当可用账号，导致图片请求直打无配额账号。
- 修复：`limits_progress` 的新证据可覆盖旧的 unknown；已确认 `quota=0` 不再被改成 unknown；`image_quota_exhausted` 失败写 quota=0/image_quota_unknown=false（不改 status=正常，不删账号，文本索引仍可用）；`_remote_check_fresh` 与 gateway-trust `_local_candidate_usable` 必须确认正配额或 Pro/Prolite 无限额度，unknown 配额不再直接复用；`list_quota_probe_tokens` 也探测 unknown 以在额度恢复后自动回收。新增配额/选号测试，全量 `pytest` 1305 passed, 1 skipped；`tsc --noEmit`/`npm run build` 通过。

### Verification — 2.8.20
- 上线后线上：`/api/system/load.account_index` tracked `9396`、image_ready `3961`、text_ready `9382`（confirmed zero/unknown 配额账号退出图片候选，仍留在文本候选）；启动日志见 `probing 10 stale quota-0 accounts`。
- Edge 登录后实测：`GET /api/user/creative/catalog?operation=...` 返回 chat.complete `2`（gpt-6/auto）、image.generate `7`（gpt-image-2 系列）、image.edit `7`；默认分组 Klong 模型下拉不再出现不可调用的 seedream，仍有 GPT Image 2；`/api/admin/model-price-sync/settings` 返回 200（fx_rate=7.3，sources 字段存在）；页面无 JS 异常/控制台错误。全量 `pytest` 1305 passed, 1 skipped；`tsc --noEmit`/`npm run build` 通过。
- 部署：2026-12-27 08:48 CST `qingmeng-gpt:2.8.20`（`sha256:f55bfef1b823afcf075bb7fc2838d8c1f43d830f02e76aa744aa0aeb26763070`），`/version=2.8.20`、healthy；DB 快照 `/root/qingmeng_before_300.sql.gz`（51,205,496B）；备份 tag `qingmeng/qingmeng-gpt:2.8.20-pre-210-20261227-004815`。

## [2.8.19] 2026-12-27 00:36 — 创意四入口：错误原文、Klong 计费提示与用户隔离（正式版）

### Changed — 创意四入口快赢（G02/G04/G05）
- **错误信息**：`web-vue/src/user/api.ts` 解析 OpenAI 顶层 `{error:{message,type,code}}` 与 `detail.error` 对象，展示 message 原文（≤200字，空白折叠，密钥/JWT 脱敏）；补充 `unsupported_model/model_endpoint_mismatch` 等 code 文案。
- **Klong 计费口径**：Agent 改写实际按 token 用量计费；图像/文本模型下拉显示单价或免费，按张数显示预估（≤文案提示实际以账单为准）；去掉“点生成图片才扣费”等错误文案；Workshop、GenBox 同步显示单价/助手计费提示。
- **用户隔离**：creative localStorage（genboxLibrary、Klong 会话、画布 rounds/chat/bg/notes/projects）改为 `<key>@<encodeURIComponent(user.id)>`；`creativeStorage.ts` 统一读写；启动清旧无前缀键、登出/401 清当前用户作用域键；同用户刷新仍恢复。
- 验证：`npx tsc --noEmit`、`npm run build` 通过；子代理 Node 逻辑 40/40、mock API + headless Edge 28/28（390px 无横向溢出、无 JS 异常）通过。

### Verification — 2.8.19
- 真实线上 Edge 登录后 `/user/#/klong`：页面出现「Agent 改写按文本模型 token 计费，生成图片另按图像模型计费」，旧的「点生成图片才扣费」文案不再出现；选择器显示「GPT-6 · 免费」「GPT Image 2 · 免费」等价格；localStorage 新写入 `qm_klong*` 键已验证带 `@user` 作用域（`scoped:[true]`）；0 JS 异常/0 控制台错误。当前默认组的限时免费活动仍生效，所以实测单价显示「免费」是预期。
- 部署：2026-12-27 00:38 CST `qingmeng-gpt:2.8.19`（`sha256:7db2b206c17f9f922cd2fc2d87ba7348c99041710e766f41dc1e8250ac4ee02d`），`/version=2.8.19`、healthy；DB 快照 `/root/qingmeng_before_299.sql.gz`（51,168,396B）；备份 tag `qingmeng/qingmeng-gpt:2.8.19-pre-210-20261226-163829`。

## [2.8.18] 2026-12-27 00:29 — 后台模型价格界面按 NewAPI 信息结构重排（正式版）

### Changed — 模型价格页（仅前端）
- `UserCenterModelPricesPanel.vue` 重排：顶部概览卡（目录/已定价/未定价/渠道模型、已上架/已下架、供应商、资料份数）；搜索覆盖模型 ID/显示名/厂商/标签/描述/备注；供应商、用户分组（按 `allowed_models`，空=全）、单位、状态筛选。
- 表格行改为 NewAPI 式信息结构：厂商图标 + 显示名 + 模型 ID + 厂商/类型/渠道能力 + 标签；基础价/单位 + `0.1 元 / 1M tokens` 预览 + 备注；**只读的分组倍率**（基础倍率 × 特殊倍率，来自 groups / group-special-rates）；上架勾选、模型资料、逐行保存/撤销、保存全部、渠道模型徽标均保留。
- 新增只读「价格来源与同步」面板（当前显示手工价格表/未接外部同步；为后续价格同步接入口，不伪造数据）；没有恢复「一键初始化0.1元」。
- `userCenterAdmin.ts`：新增 `listModelProfiles()`（GET /api/admin/model-profiles）；修复 `saveModelPrice()` 解包后端 `{item}`，修复立即上/下架读取 unit/price_cents 为 undefined 的问题。
- 验证：`tsc --noEmit`、`npm run build` 通过；模板编译静态绑定检查0个未解析引用。只改前端两个文件，未改后端。

### Verification — 2.8.18
- Edge 实测 `/admin/#/user-center` → 模型价格：新概览「模型目录 13 · 已定价13 · 未定价0 · 渠道模型13 / 已上架11 / 已下架2 / 供应商2 / 模型资料3」；供应商筛选（OpenAI 11、字节跳动2）、用户分组筛选、计价单位、状态筛选均渲染；行内单位选中值正确（gpt-6/auto=每 1M tokens；gpt-image-* / seedream=每张图片）；「分组倍率（只读）」显示默认分组1倍/绘画1倍；「价格来源与同步」只读面板存在；「保存全部更改（0）」按钮存在；**页面无「一键初始化」**；无 JS 异常/控制台错误。截图 `migration_20261220/model_prices_218.png`。
- 部署：2026-12-27 00:30 CST `qingmeng-gpt:2.8.18`（`sha256:1a601a4f7d2fc1cb92966051cfcd549f07ac25977e64f143ddb32adf5eb540ae`），`/version=2.8.18`、healthy；DB 快照 `/root/qingmeng_before_298.sql.gz`（51,111,607B）；备份 tag `qingmeng/qingmeng-gpt:2.8.18-pre-210-20261226-163047`。

## [2.8.17] 2026-12-26 21:28 — 本地模型迁入「官方渠道」，渠道控制模型上架（正式版）

### Added / Changed — 官方渠道管理
- 新增渠道协议 `official`（前端标签「官方号池（本地模型）」）；应用启动 `ensure_official_channel()` 幂等创建**官方渠道**，把当前本地目录/价格里尚未绑定其它渠道的本地模型迁入该渠道，并绑定所有已启用用户分组 code；首次创建后不会重复建。
- `user_pricing` 的模型可见性改为**严格按所选分组下已启用渠道**：`group_code` 存在时必须命中同组且启用渠道的模型，否则不返回（不再保留“无渠道模型直接显示”的旧兜底）。
- 这样可统一用渠道启停、渠道内模型绑定、渠道分组及模型价格「上架」控制模型是否在用户端上架；官方渠道接管目前本地目录模型（gpt-6/auto/7个gpt-image系列等）。
- 测试：`ensure_official_channel` 幂等并迁入本地模型（11 passed）；`tsc --noEmit` 通过。

### Verification — 2.8.17
- 启动后自动创建 `官方渠道`（id3，protocol=official，enabled=true，groups=`default,huihua`，11 个本地模型）；既有 `恐龙-字节绘画`（id2，groups=`huihua`，seedream-5.5/5.5-b）保留。
- Edge/API 实测默认组：pricing `9` 条（仅官方渠道本地模型，seedream 被分组隐藏），promo=true；huihua 组：`11` 条（本地9 + seedream2），promo=false。个人资料现在显示「待验证」，发送验证码入口正常；无 JS 异常/控制台错误。
- 已用后台接口开启 `email_verification_required=true`，admin/public 同为 true；`tsc --noEmit`、相关 51 项测试通过。
- 部署：2026-12-26 21:24 CST `qingmeng-gpt:2.8.17`（`sha256:5c07cfa20a692de5e957f5c2dddb4ec543affb0b7dd65563f6525087a2db3c69`），`/version=2.8.17`、healthy；DB 快照 `/root/qingmeng_before_297.sql.gz`（52,399,164B）；备份 tag `qingmeng/qingmeng-gpt:2.8.17-pre-210-20261226-132342`。

## [2.8.16] 2026-12-26 21:14 — 用户自选分组、移除一键初始化、补邮箱验证入口（正式版）

### Changed — 分组/价格/邮箱验证
- **用户可使用所有已启用分组**：新增 `POST /api/user/pricing/group`（`select_user_group`），模型广场分组下拉下出现「切换为当前使用分组」；切换立即写回 `portal_users.group_id`，之后计费按新分组倍率与实际分组活动。实测切换 huihua 后无默认组限时免费（promo 仅 group_id=1 生效）。
- **移除模型价格页「一键初始化全部模型 0.1 元」按钮**及相关 seeding 状态/函数/文案（不再作为价格入口）。
- **新增登录后邮箱验证**：`POST /api/user/profile/email-code`（purpose=`email_verify`）与 `POST /api/user/profile/verify-email`，个人资料页未验证邮箱显示「发送验证码 + 6位码 + 验证邮箱」；验证成功后写 `email_verified_at`。当前线上 `email_verification_required=true`；之前已登录但未验证邮箱的老用户可用此入口补验证。
- 测试：`test_user_registration_email` 新增登录后邮箱验证闭环（含 CSRF 头）；`select_user_group` 加入模型分组测试；相关 51 passed，`tsc --noEmit` 通过。

### Verification — 2.8.16
- Edge 实测自选分组：临时用户初始 group=1 default → 模型广场选 `绘画 huihua` → 点击「切换为当前使用分组」→ `/api/user/pricing/groups` current=2、`auth/status` user.group_id=2、pricing 11 条含 seedream-5.5、无 `promotion_name`、页面不含「限时免费」→ 再切回默认组 current=1。无 JS 异常/控制台错误。
- 个人资料页未验证邮箱显示「发送验证码 / 6位验证码 / 验证邮箱」入口。发现公开 `/api/user/auth/config` 与后台设置不一致（后台=true、公开=false），已通过后台接口重新设置 `email_verification_required=true`，复核 admin/public 均为 true。
- 后台模型价格页「一键初始化全部模型 0.1 元」按钮已删除（`tsc --noEmit`、`npm run build` 通过）。
- 部署：2026-12-26 21:15 CST `qingmeng-gpt:2.8.16`（`sha256:28e3f18b5b6fa4a0fde806d8b673c0489f364f4529fcfcd13d61a29afa45df7e`），`/version=2.8.16`、healthy；DB 快照 `/root/qingmeng_before_296.sql.gz`（54,460,813B）；备份 tag `qingmeng/qingmeng-gpt:2.8.16-pre-210-20261226-131550`。

## [2.8.15] 2026-12-26 18:17 — 修复渠道分组保存不生效（正式版）

### Fixed — 渠道分组保存被 API schema 丢弃
- 复现：编辑渠道勾选 `绘画 huihua` → 保存→ `/api/admin/channels` 仍为 `["default"]`。根因：`ModelChannelPayload` 没有 `groups` 字段，Pydantic `extra="ignore"` 把前端发来的 groups 丢弃，服务层/数据库兼容本身正常。
- 修复：`api/user_model_admin.py` 的 `ModelChannelPayload` 增加 `groups: Any = None`；API 层测试补 PUT groups 断言（create groups default、PUT 后 default+vip）。
- 测试：`test_user_model_admin_api + test_user_model_management + test_user_billing` 30 passed；待浏览器端复测「勾选-保存-读回-恢复」闭环。

### Verification — 2.8.15
- Edge 复测 2.8.15：编辑渠道 id2 → 勾选「绘画 huihua」→ 保存 → `/api/admin/channels` 读回 `groups:["default","huihua"]` → 用 API 恢复 `["default"]`；无 JS 异常/控制台错误。修复前同一操作读回仍是 `["default"]`（`ModelChannelPayload` extra=ignore 丢弃 groups）。
- 部署：2026-12-26 18:20 CST `qingmeng-gpt:2.8.15`（`sha256:4f9af64883170452914ad384814f462de1ad77c1e03b0e3d3f1db938470b4768`），`/version=2.8.15`、healthy；DB 快照 `/root/qingmeng_before_295.sql.gz`（57,529,977B）；备份 tag `qingmeng/qingmeng-gpt:2.8.15-pre-210-20261226-101917`。

## [2.8.14] 2026-12-26 15:29 — 按渠道分组过滤模型可见性（正式版）

### Changed — 渠道分组开始参与模型广场可见性
- `ModelChannelService.enabled_model_counts(group_code?)`：可选按分组过滤；
- `/api/user/pricing` 先取用户当前分组（或 `group_id` 所选分组的 code），对有渠道绑定的模型要求同组渠道存在，否则不返回；无渠道绑定的旧目录模型仍显示（避免影响现有号池模型）；
- `channel_count` 改为该分组下已启用渠道数（有 group_code 时）。
- 测试：渠道分组过滤断言加入 `test_user_model_management.py`（30 passed）。

### Verification — 2.8.14
- Edge 实测：临时启用已有渠道（id2 `恐龙-字节绘画`，groups=`default`，models=`seedream-5.5 / seedream-5.5-b`）→ 默认组 `/api/user/pricing` 含 seedream（11条，channel_count=1）→ 切到 `huihua` 组后 9 条、**不含 seedream**、channel_count 空 → finally 恢复 `enabled=false` 并确认恢复成功；无 JS 异常/控制台错误。
- 部署：2026-12-26 15:31 CST `qingmeng-gpt:2.8.14`（`sha256:b4a461ac24efade7effd9232a65c4921ff253ab859bf3674d392cd5d49836244`），`/version=2.8.14`、healthy；DB 快照 `/root/qingmeng_before_294.sql.gz`（77,400,054B）；备份 tag `qingmeng/qingmeng-gpt:2.8.14-pre-210-20261226-073142`。

## [2.8.13] 2026-12-26 15:08 — 渠道分组（NewAPI 对齐，正式版）

### Added — 渠道「分组」字段
- 新增 `portal_model_channel_groups` 关联表（channel_id + group_code 唯一，自动建表）；`ModelChannelService` 列表/详情返回 `groups`，创建/更新支持 `groups`（默认 `["default"]`，至少选一个，删除清关联）。
- 渠道编辑弹窗新增「渠道分组」多选（数据来自后台用户管理分组 `listUserGroups`），渠道列表显示分组。对照 [NewAPI 渠道管理](https://docs.newapi.ai/zh/docs/guide/feature-guide/admin/channel)：分组表示「可以使用该渠道的用户分组」。
- 备注：本版先落渠道分组的数据结构与后台维护；按分组过滤模型/请求路由尚未接入，下一步沿 NewAPI 的 `channel.groups + models` 口径补齐。

### Verification — 2.8.13
- Edge 实测后台 `/admin/#/channels`：既有渠道 `id2 恐龙-字节绘画`（2 个模型）API 返回 `groups:["default"]`，列表显示「分组：default」；编辑弹窗「渠道分组」多选列出既有用户分组「默认分组 default」「绘画 huihua」，勾选状态正常；无 JS 异常/控制台错误。后端相关 30 passed、`tsc --noEmit`、`npm run build` 通过。
- 部署：2026-12-26 15:10 CST `qingmeng-gpt:2.8.13`（`sha256:eb5df5afac1dd88658b766e1e9163da3c851c9acc5c1f0e474cd7e2ced731d91`），`/version=2.8.13`、healthy；DB 快照 `/root/qingmeng_before_293.sql.gz`（78,160,869B）；备份 tag `qingmeng/qingmeng-gpt:2.8.13-pre-210-20261226-071010`。

## [2.8.12] 2026-12-26 14:39 — 模型价格并入渠道模型（正式版）

### Fixed — 模型价格看不到渠道获取的模型
- 模型价格页现在额外加载 `listModelChannels()`，将各渠道绑定的模型并入模型目录行并显示「渠道模型」徽标；即使模型不在默认 11 项目录中，也能逐行定价、上架、编辑模型资料。
- 模型价格页头部显示渠道模型数量；渠道模型默认计价单位按名称推断（`image/seedream/nano-banana/flux/midjourney/… → image`，`video/seedance → video_second`），仍可手动调整。
- 后端 `seed_defaults`（一键初始化 0.1 元）现在也把渠道绑定模型纳入，并复用上述单位推断；不会覆盖已有价格。
- 测试：新增 seed_defaults 纳入渠道图片/文本模型用例；相关 `test_user_model_management + test_user_billing + test_user_model_admin_api` 30 passed；`tsc --noEmit`、`npm run build` 通过。

### Verification — 2.8.12
- Edge 实测后台 `/admin/#/user-center` → 模型价格：已有渠道 `seedream-5.5`、`seedream-5.5-b` → 页面由「模型目录0」变为 **模型目录 13 个（渠道模型 2 个）· 已定价 11 · 未定价 2**，两行带「渠道模型」徽标；无 JS 异常/控制台错误。
- 部署：2026-12-26 14:41 CST `qingmeng-gpt:2.8.12`（`sha256:69f2cfe3e044e01bcb23b31e3575fa52cbf85b8a34d1234cea1df610f7f371f5`），`/version=2.8.12`、healthy；DB 快照 `/root/qingmeng_before_292.sql.gz`（78,566,373B）；备份 tag `qingmeng/qingmeng-gpt:2.8.12-pre-210-20261226-064136`。

## [2.8.11] 2026-12-26 14:23 — 渠道获取模型按供应商分组（NewAPI vendor + 模型名推断，正式版）

### Added — 参考 NewAPI 的模型供应商
- 后端 `fetch_models` 解析 NewAPI `/api/pricing` 的 `vendors[]` 与每条模型的 `vendor_id`，返回附加 `model_details:[{name,vendor,vendor_id}]`（保持 `models` 兼容；未匹配的供应商为「未标注」）。
- 无 vendor 元数据时按模型名称自动识别供应商（gpt/sora→OpenAI、claude→Anthropic、gemini/nano-banana→Google、deepseek、qwen/wan→阿里巴巴、seedream/seedance→字节跳动、minimax、moonshot、grok、kling、glm 等）；NewAPI vendor_id 映射优先，缺失才用名称规则。
- 渠道模型选择器按供应商分组显示（每个供应商标题 + 数量），新增「按供应商筛选」下拉（含各供应商数量），可与搜索叠加、全选当前筛选只勾当前过滤结果。
- 测试：新增 NewAPI vendors 映射（Google/OpenAI/未知 fallback）与 6 个模型名推断用例；渠道相关 11 passed；tsc/build 通过。

### Verification — 2.8.11
- Edge 实测后台渠道弹窗：默认 NewAPI 获取 108 个模型 → 供应商筛选显示 `Google(40) / OpenAI(27) / 字节跳动(15) / Anthropic(14) / 阿里巴巴(3) / xAI(2) / 快手(1) / 未标注(1)` 等 13 组 → 选 Google 后只剩 40 个；取消勾选筛选并切 OpenAI；分别勾 `gemini-2.5-flash-image` 与 `gpt-6` → 「填入所选 (2)」→ 模型绑定最终正好这两个（count2）；无 JS 异常/控制台错误。
- 部署：2026-12-26 14:26 CST `qingmeng-gpt:2.8.11`（`sha256:cc9b11bd4226acc33ff7ac8cec0e1dc0c519ec17d4fbb1b642f2039d9a102c66`），`/version=2.8.11`、healthy；DB 快照 `/root/qingmeng_before_291.sql.gz`（79,904,492B）；备份 tag `qingmeng/qingmeng-gpt:2.8.11-pre-210-20261226-062613`。

## [2.8.10] 2026-12-26 13:28 — 渠道 NewAPI 获取模型：勾选填入（正式版）

### Changed — 获取模型后不再自动全部填入
- 渠道编辑弹窗获取模型默认改用 **NewAPI `/api/pricing`**（仍可切自动探测 / OpenAI / Gemini）；获取后改为展开模型选择器：支持搜索、勾选、「全选当前筛选」、「填入所选 (N)」「仅保留所选」「关闭」。
- 获取后不再直接改 `modelsText`；只有点「填入所选」才与原有手填模型合并（已绑定标记），或「仅保留所选」替换。避免把 108 个模型一次性全塞入绑定。

### Verification — 2.8.10
- Edge 实测 `/admin/#/channels` → 添加渠道 → 默认获取方式为 `NewAPI /api/pricing` → 填 base_url/Key → 获取到 **108** 个模型，选择器显示「已选 0」不写 textarea → 勾选 `gpt-6` 与 `gemini-2.5-flash-image` → 「填入所选 (2)」→ textarea 最终正好 `gpt-6, gemini-2.5-flash-image`（count2，不是108），选择器关闭；无 JS 异常/控制台错误。
- 部署：2026-12-26 13:29 CST `qingmeng-gpt:2.8.10`（`sha256:fad382979c1576fd690225d9d0386b9e623b5f5eacce83263e65e37d8ded83db`），`/version=2.8.10`、healthy；DB 快照 `/root/qingmeng_before_290.sql.gz`（80,126,644B）；备份 tag `qingmeng/qingmeng-gpt:2.8.10-pre-210-20261226-052943`。

## [2.8.9] 2026-12-26 12:33 — GenBox 对比结果「去改图」+ 渠道获取模型多协议自动探测（正式版）

### Added — 对比 → 改图
- GenBox 多模型对比结果每张图 figcaption 新增 `/genbox/edit?from=<url>` RouterLink；复用改图页 from query 自动回填底图。
- 与媒体库「去改图」一致，无新接口、不计费；进入改图页仍需用户自行点生成。本批 2.8.8 后累积至 2.8.9 再升版。

### Fixed — 渠道获取模型失败（NewAPI / Gemini / GPT 兼容）
- 修复 OpenAI 渠道只填域名（不带 `/v1`）时只试 `/models` 拿到 HTML 而失败：根地址归一化后优先 `/v1/models`；Gemini 的 base_url 带 `/v1` 或 `/v1beta` 也会正确归一到 `/v1beta/models`。
- `POST /api/admin/channels/fetch-models` 新增 `mode`：`auto`（默认）/ `openai` / `gemini` / `newapi`。auto 先按渠道协议，再依次探测 OpenAI `/v1/models`、Gemini `/v1beta/models`、NewAPI 公开 `/api/pricing`、Anthropic `/v1/models`；返回 `source`，NewAPI fallback 会在 `warning` 带上一次鉴权错误。
- 渠道编辑弹窗「从上游获取模型」旁新增「获取模型方式」下拉（自动探测/OpenAI/Gemini/NewAPI），提示中显示实际来源；NewAPI `/api/pricing` 支持 `model_name` 字段解析。
- 测试：新增 OpenAI 裸域名→`/v1/models`、Gemini `/v1` 归一 + 401 后 NewAPI `/api/pricing` 回退；渠道相关 9 passed。

### Verification — 2.8.9
- Edge 实测 `/user/#/genbox`：只勾1个模型生成 → 对比卡 figcaption 出现「原图 / 去改图」→ 点「去改图」→ hash `/genbox/edit?from=...png`、底图 naturalWidth 1278；无 JS 异常/控制台错误。
- 线上实测 `POST /api/admin/channels/fetch-models`（api.klong.lat、用户所给 Key、mode auto）：OpenAI `/v1/models` 与 Gemini `/v1beta/models` 均返回 HTTP 401 Invalid token；自动回退 NewAPI `/api/pricing` 成功，返回 **108 个模型**（含 `gemini-2.5-flash-image`、`gpt-image-2`）、`source=newapi`，warning 带 401。运营机与本机直测同为 401 → **请确认该 Key 是否有效/分组/白名单**；模型列表已可获取但 Key 调用的前置条件未满足。
- 部署：2026-12-26 12:34 CST `qingmeng-gpt:2.8.9`（最终热修 image `sha256:a434cbf14017a8cef7aa182276ff6e9bf510e56ada1edec4c1cdd173fc7d3a47`），`/version=2.8.9`、healthy；DB 快照 `/root/qingmeng_before_289.sql.gz`（79,645,650B）；备份 tag `qingmeng/qingmeng-gpt:2.8.9-pre-210-20261226-043418`。验收临时用户（含1条计费记录）/会话/审计已清理，邮箱验证恢复 true。

## [2.8.8] 2026-12-26 12:11 — 画布便签纳入撤销 / 重做（正式版）

### Added — 便签 undo/redo
- 撤销快照从 rounds 数组改为 `{rounds, notes}` JSON，`historySnapshot()`/`restoreHistorySnapshot()` 共用且兼容旧数组；`watch(notes, scheduleHistory,{deep:true})` 350ms 防抖，便签添加/删除/拖动/编辑进 50 步 undo/redo。
- undo/redo 同时恢复节点与便签并 saveState；进度文档同步改为「便签纳入撤销/重做」。
- 本批 2.8.7 后累积至 2.8.8 再升一次版本。

### Verification — 2.8.8
- Edge 实测 `/user/#/canvas`：清空→添加便签→输入「撤销测试」→ 撤销1 回空文本（note仍1）→ 撤销2 回无便签 → 重做2 恢复便签+文本「撤销测试」；无 JS 异常/控制台错误。
- 部署：2026-12-26 12:13 CST `qingmeng-gpt:2.8.8`（`sha256:302e02da5a91b794e5fed45bcd92f701b8d73ea53141858200c2145c3bf00990`），`/version=2.8.8`、healthy；DB 快照 `/root/qingmeng_before_288.sql.gz`（79,627,687B）；备份 tag `qingmeng/qingmeng-gpt:2.8.8-pre-210-20261226-041320`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.8.7] 2026-12-26 12:03 — GenBox 媒体库批量选择 / 删除选中（正式版）

### Added — 媒体库批量管理
- 卡片左上新增复选框；工具条新增「全选当前 / 取消全选」「删除选中 (N)」。删除前确认，逐个 removeGenBoxLibrary 后 reload，并剔除已失效 selectedIds。
- 导出仍为全部 items；新增导入不改变选中状态；顺带把进度文档里已迁的「框选/Shift 连选」从 未迁列表修正，文本便签标注为已迁（非组节点）。
- 本批 2.8.6 后累积至 2.8.7 再升一次版本。

### Verification — 2.8.7
- Edge 实测 `/user/#/genbox/library`：3条种子 → 首项勾选后 `删除选中 (1)` → 点「全选当前」→ checked3 且按钮变「取消全选」→ 取消首项 → 删除选中2（确认）→ 剩1条 `bulk 0`，localStorage 同步剩1；无 JS 异常/控制台错误。
- 部署：2026-12-26 12:04 CST `qingmeng-gpt:2.8.7`（`sha256:e6259c21201b486a9e0fad474a079bf58a4a67b8894c9762f12f9c88d0f920ee`），`/version=2.8.7`、healthy；DB 快照 `/root/qingmeng_before_287.sql.gz`（79,671,671B）；备份 tag `qingmeng/qingmeng-gpt:2.8.7-pre-210-20261226-040446`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.8.6] 2026-12-26 11:52 — GenBox 媒体库导出 / 合并导入 JSON（正式版）

### Added — 媒体库备份
- 工具条新增「导出媒体库」（format `qingmeng-genbox-library`, version1, exportedAt, items）和「导入媒体库」。
- `importGenBoxLibrary(raw)` 按 URL 去重、最多200条，source 仅 compare/edit/canvas/klong、prompt限20000、model缺省「未知模型」；缺 items/解析失败 toast错误；导入前确认，跳过数量会提示。
- 本批 2.8.5 后累积至 2.8.6 再升一次版本。

### Verification — 2.8.6
- Edge 实测 `/user/#/genbox/library`：预置2条 → 点导出捕获 JSON `{format:'qingmeng-genbox-library',version:1,count:2,keys:[format,version,exportedAt,items]}`；用 DataTransfer 导入2条（1 URL 重复跳过 + 1 新 source=klong）→ 3条，新增文本「new imported」来源 Klong；无 JS 异常/控制台错误。
- 部署：2026-12-26 11:54 CST `qingmeng-gpt:2.8.6`（`sha256:355f0c2020629d8d67bf2f77ea4f44877b581c9c374c43498b352666f458ed1b`），`/version=2.8.6`、healthy；DB 快照 `/root/qingmeng_before_286.sql.gz`（79,708,823B）；备份 tag `qingmeng/qingmeng-gpt:2.8.6-pre-210-20261226-035422`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.8.5] 2026-12-26 11:43 — 无限画布便签拖动（正式版）

### Added — 便签拖动
- 便签新增「便签 · 拖动」把手（便签空白区域也可拖，textarea 内仍编辑）；`startNoteDrag`/`onNoteDrag` 按 client 位移 ÷ `zoom.value` 更新 x/y，pointerup 后 saveState；window listeners 在卸载时清理。
- 本批 2.8.4 后累积至 2.8.5 再升一次版本，不提前占号。

### Verification — 2.8.5
- Edge 实测 `/user/#/canvas`：空画布添加便签 → 记录初始 `{x:30,y:24}` → 拖把手 client +100/+50 → localStorage 坐标变 `{x:130,y:74}`；随后 textarea 输入「拖动后文本仍可编辑」→ UI 与 storage 同步；无 JS 异常/控制台错误。
- 部署：2026-12-26 11:45 CST `qingmeng-gpt:2.8.5`（`sha256:2f30a4db01bb24ee531d64f4876195c122e383393bbc5cd2508ad0731f365465`），`/version=2.8.5`、healthy；DB 快照 `/root/qingmeng_before_285.sql.gz`（79,739,709B）；备份 tag `qingmeng/qingmeng-gpt:2.8.5-pre-210-20261226-034513`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.8.4] 2026-12-26 11:34 — 无限画布文本便签（正式版）

### Added — 便签
- 项目条新增「添加便签」：在视口中心放 220px 黄色 textarea 便签，可编辑（≤2000字符）、可删除；便签不进入生成/计费。只有便签时画布也显示；`canvasHeight/Width` 计入便签范围。
- `notes` 按项目独立存 `qm_workshop_canvas_notes_v1`/CanvasProject，进 canvas 导出/导入 JSON；newCanvas 清空 notes。
- 注意：便签不进入节点 undo 栈，也无拖拽；已支持编辑文本/删除。本批 2.8.3 后累积至 2.8.4 再升版。

### Verification — 2.8.4
- Edge 实测 `/user/#/canvas`：空画布项目条「添加便签」→ 出现 1 个 `.up-canvasnote`（rows3、placeholder 正确）→ 编辑为「便签测试内容」→ localStorage `qm_workshop_canvas_notes_v1` 与 projects[0].notes 同步 → 刷新后便签仍在、文本保留 → 删除后 notes0；无 JS 异常/控制台错误。
- 部署：2026-12-26 11:36 CST `qingmeng-gpt:2.8.4`（`sha256:0f9f6b2207d6ba6fa56aaf5fd43635ee6dafefe227db16cbbd0b083ebb8563bc`），`/version=2.8.4`、healthy；DB 快照 `/root/qingmeng_before_284.sql.gz`（79,956,492B）；备份 tag `qingmeng/qingmeng-gpt:2.8.4-pre-210-20261226-033622`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.8.3] 2026-12-26 11:25 — 无限画布 Shift+拖拽空白框选（正式版）

### Added — 框选节点
- 画布空白处按住 Shift 拖拽显示虚线选择矩形；松手按 `.up-canvasnode` 的实际 DOM 矩形（offsetWidth/offsetHeight）与框选区域相交计算，把命中节点写入 selectedIds；普通拖拽仍是平移，互不干扰。
- 工具栏增加「Shift+拖拽空白框选」提示；框选矩形用 `.up-studioselection` 覆盖层（pointer-events:none），不写入项目数据。
- 本批在 2.8.2 后累积至 2.8.3 验收后统一升一次版本。

### Verification — 2.8.3
- Edge 实测 `/user/#/canvas`：3 节点（上排 A/B，下排 C）→ 在上排节点外包框 Shift 拖拽 → 松手后 selected2，选中提示词正好 `box A`、`box B`，overlay 不残留；普通点击不清空选择；无 JS 异常/控制台错误。
- 部署：2026-12-26 11:27 CST `qingmeng-gpt:2.8.3`（`sha256:5454467647e92c92aef5f0b59feab05bf454dbe8e97fd5d96e0d4404303173de`），`/version=2.8.3`、healthy；DB 快照 `/root/qingmeng_before_283.sql.gz`（80,159,165B）；备份 tag `qingmeng/qingmeng-gpt:2.8.3-pre-210-20261226-032709`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.8.2] 2026-12-26 11:16 — 无限画布 Ctrl/Shift + 点击多选（正式版）

### Added — 节点修饰键多选
- 画布节点卡片（非按钮/链接/输入元素）支持按住 Ctrl/Cmd 或 Shift 点击切换选中，不需要再去点头部勾选框；普通点击不改变选择。与勾选框、全选、批量删除/复制/重试共用同一 selectedIds。
- 本批 2.8.1 后只积这一项，仍统一在验收后从 2.8.1 升到 2.8.2。

### Verification — 2.8.2
- Edge 实测 `/user/#/canvas`：2 节点 → Ctrl 点击第2个 → selected1；Shift 点击第1个 → selected2；普通点击 → selected2 不变；Ctrl 再点第2个 → selected1；无 JS 异常/控制台错误。
- 部署：2026-12-26 11:18 CST `qingmeng-gpt:2.8.2`（`sha256:474ee54dcaed1c5b2561b271a350879246a4f45b8787fbe6bd1f773afb44dc46`），`/version=2.8.2`、healthy；DB 快照 `/root/qingmeng_before_282.sql.gz`（80,435,080B）；备份 tag `qingmeng/qingmeng-gpt:2.8.2-pre-210-20261226-031811`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.8.1] 2026-12-26 11:07 — Klong 历史会话（正式版）

### Added — 本地会话保存 / 载入 / 删除
- Klong 对话标题旁「历史会话」按钮展开面板：保存当前对话（prompt 名称，最多20条、名称60字符）、载入（替换前确认）、删除；存储 localStorage `qm_klong_sessions_v1`。
- 载入时 clone 消息并重置 `generating=false/error=''` 后写回 `qm_klong_agent_chat_v1`；不调用后端，不影响计费规则。
- 本批从 2.8.0 累积到 2.8.1 后再统一升版本，不提前占版本号。

### Verification — 2.8.1
- Edge 实测 `/user/#/klong`：预置 2 条对话 → 历史会话→保存 → localStorage `qm_klong_sessions_v1` 1条 `{title:'测试历史',count:2}` → 清空对话 rows0 → 点历史行载入 → rows2、首条文本「历史会话测试问题」、sessions 保留1 → 删除后 sessions0、当前对话仍2；无 JS 异常/控制台错误。
- 部署：2026-12-26 11:10 CST `qingmeng-gpt:2.8.1`（`sha256:1c5057100d12c7e446b87e96a54eb1008aba79feac98b76f9074d363bf87b0b0`），`/version=2.8.1`、healthy；DB 快照 `/root/qingmeng_before_281.sql.gz`（81,704,126B）；备份 tag `qingmeng/qingmeng-gpt:2.8.1-pre-210-20261226-030933`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.8.0] 2026-12-26 10:57 — 无限画布重试选中 / 清空当前画布（正式版）

### Added — 批量重试
- 画布多选后工具条显示「重试选中 (N)」：过滤 running 节点，确认后并行 `runRound` 重新提交（沿用现有钱包/审核/错误状态），避免误点扣费需确认；生成结束后保存。

### Added — 清空当前画布
- 画布项目条新增「清空当前画布」：复用 `newCanvas` 的确认逻辑清空当前项目的 rounds/chat/reference（保留项目列表、不换项目）；可撤销。
- 2.8.0 是 2.7.9 后集中一批功能完成并验收后再统一升的 minor（从 2.7.9 进位）；不逐个小改动占版本号。

### Verification — 2.8.0
- Edge 实测 `/user/#/canvas`：种子 error 节点+done 节点 → 勾选 error 节点 → 出现「重试选中 (1)」→ 确认后 `running=1/error=0` → 最终 `done=2/error=0`、结果图片1张（真实重试成功）；点「清空当前画布」→ nodes0、项目仍为「画布 1（0 节点）」、prompt 为空；无 JS 异常/控制台错误。
- 部署：2026-12-26 10:59 CST `qingmeng-gpt:2.8.0`（`sha256:760ef8e46025f28b9eb65374954590a2992a1e7dc7b4b3a2c93b29101e4a1b6a`），`/version=2.8.0`、healthy；DB 快照 `/root/qingmeng_before_280.sql.gz`（83,904,937B）；备份 tag `qingmeng/qingmeng-gpt:2.8.0-pre-210-20261226-025931`。验收临时用户/会话/1条计费记录已清理，邮箱验证恢复 true。

## [2.7.9] 2026-12-26 10:49 — Klong 结果存 GenBox 媒体库 + 工坊带入 Klong（正式版）

### Added — Klong 结果进入 GenBox 媒体库
- Klong 生成结果 figcaption 新增「存媒体库」：`addGenBoxLibrary` 写 `source:'klong'`；GenBox 媒体库来源筛选/标签新增「Klong」；沿用 URL 去重，不调用后端、不重新上传。

### Added — 创意工坊带入 Klong 对话
- 创意工坊作品卡新增「带入Klong对话」：写 `sessionStorage.qm_klong_prefill` 后跳 `/klong`，由 Klong onMounted 消费并填入输入框（与提示词画廊既有「带入对话」一致）。
- 本批把「Klong 结果存媒体库」「工坊带入 Klong」合并为一个正式版后一次升版（2.7.9），不逐功能提前占版本号。

### Verification — 2.7.9
- Edge 实测 `/user/#/klong`：预置结果图前有「作为参考图」「存媒体库」→ 点存媒体库 → localStorage 新增 `{prompt:'Klong 存库提示词',source:'klong',model:'klong'}`；跳转 `/genbox/library` → 1 条媒体、来源标签「Klong」、筛选 option 含「Klong」；`/workshop` 点「带入Klong对话」→ `/klong` 输入框 1202 字符、session key 已清空；无 JS 异常/控制台错误。
- 部署：2026-12-26 10:50 CST `qingmeng-gpt:2.7.9`（`sha256:6d9d20bfab53997850db9c25d696400ff259b3a02bec571e1933dc72b20b0170`），`/version=2.7.9`、healthy；DB 快照 `/root/qingmeng_before_279.sql.gz`（85,732,529B）；备份 tag `qingmeng/qingmeng-gpt:2.7.9-pre-210-20261226-025039`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.7.8] 2026-12-26 10:38 — 跨菜单带入画布 + GenBox 媒体库去改图（正式版）

### Added — 提示词 → 画布
- Klong 提示词画廊每张卡片新增「带入画布」；创意工坊作品卡片也新增「带入画布」。两者写 `sessionStorage.qm_canvas_prefill` 后跳 `/canvas`，画布 onMounted 读取后填入 `newPrompt` 并移除该 session key、聚焦输入框；用户仍自行点击生成。

### Added — GenBox 媒体库 → 精准改图
- GenBox 媒体库卡片新增「去改图」链接到 `/genbox/edit?from=<item.url>`；改图页 onMounted 读取 `from`，把该图设为底图（sourceName 显示「来自 GenBox 媒体库」），并可用现有批注/扩图/改图流程继续。
- 本批（2.7.8）统一在功能完整和浏览器验收后再升一次版本号；2.7.7 之后没有逐功能提前占版本。

### Verification — 2.7.8
- Edge 实测：`/klong/prompts` 第一张提示词 1202 字符 → 点「带入画布」→ `/canvas` 的 `#studio-prompt` 值 trim 后完全相等（1202），`qm_canvas_prefill` 已清空；`/workshop` 卡片「带入画布」→ 画布输入框 1202 字符且 session key 已清空。
- GenBox 媒体库 1 条 → 点「去改图」→ hash `/genbox/edit?from=<cover>` → 底图预览 naturalWidth 1080、底图来源提示「来自 GenBox 媒体库」；无 JS 异常/控制台错误。
- 部署：2026-12-26 10:40 CST `qingmeng-gpt:2.7.8`（`sha256:e0c9aceff30c61101ef2bb5be5dedeeb2e5730c505cfa719d22195c4fe71cab4`），`/version=2.7.8`、healthy；DB 快照 `/root/qingmeng_before_278.sql.gz`（86,816,354B）；备份 tag `qingmeng/qingmeng-gpt:2.7.8-pre-210-20261226-024021`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.7.7] 2026-12-26 10:26 — Klong 提示词复制/编辑 + 画布断开来源（正式版）

### Added — Klong 提示词可直接调整
- Klong assistant 消息的提示词操作区新增「复制提示词」和「编辑提示词」：复制走 Clipboard API；编辑用 prompt 弹窗把提示词改到最多50000字符，保存后写回 localStorage，用户仍须点「生成图片」才调用模型/扣费。
- 与既有「生成图片」「让 Agent 修改」「作为参考图」「下载」「导出/导入对话」并存；编辑不改原始消息内容与对答记录。
- 仍未迁移：多行可视化提示词编辑器、版本化提示词历史、提示词变量/模板等。

### Added — 无限画布断开来源连线
- 有 parentId 的节点 meta 下方显示「来自上游节点」和「断开来源」按钮：清空 parentId、移除 SVG 连线并进入撤销/重做历史；参考图 refUrl 保留（节点仍是编辑来源），仅删除可视/记录父子关系。
- 本版按用户要求合并上一批未发布改动一起升一次正式版本号；2.7.6 上线后未发布改动不再单独占版本。

### Verification — 2.7.7
- Edge 实测 `/user/#/klong`：assistant 提示词操作区 4 个按钮（生成图片 / 让 Agent 修改 / 复制提示词 / 编辑提示词）；复制捕获旧提示词，编辑后 UI 与 localStorage 变「新提示词」。
- Edge 实测 `/user/#/canvas`：2 节点且 B.parentId=A → 1 条连线 + 1 个「来自上游节点 / 断开来源」标签；点断开 → edges0/linkmeta0；等历史防抖后点撤销 → edges1/linkmeta1 恢复；无 JS 异常/控制台错误。
- 部署：2026-12-26 10:27 CST `qingmeng-gpt:2.7.7`（`sha256:c5de6c21c38a45068bd6d0db5287583dfcf76df821093de0d96b447a3337caa4`），`/version=2.7.7`、healthy；DB 快照 `/root/qingmeng_before_277.sql.gz`（86,913,636B）；备份 tag `qingmeng/qingmeng-gpt:2.7.7-pre-210-20261226-022751`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.7.6] 2026-12-26 10:14 — Klong 对话导出 / 导入（迁移继续）

### Added — Klong 会话数据可携带
- Klong 对话标题旁新增「导出对话」「导入对话」：导出 JSON（format `qingmeng-klong-chat`, version 1, exportedAt, messages），文件名 `qingmeng-klong-chat-<ISO>.json`；导入接受该格式或旧的消息数组，校验 role、残留 id/content/prompt/images，最多 40 条，替换前确认，重置 generating/error 后可继续对话/生图。
- 导出/导入仅操作当前用户浏览器里的对话（localStorage `qm_klong_agent_chat_v1`），不调用后端、不扣费；未使用图片/视频引用做额外处理。
- 仍未迁移：对话导出图片打包、云端历史、跨设备同步、视频任务历史等。

### Verification — 2.7.6
- Edge 实测 `/user/#/klong`：预置2条对话 → 点「导出对话」→ 捕获 `qingmeng-klong-chat-2026-12-26T02-17-20-968Z.json`，format `qingmeng-klong-chat`、version1、2条、首条「导出测试问题」；导入 JSON「导入的问题/导入的回答」→ 确认后界面2条、localStorage 同步首条「导入的问题」；无 JS 异常/控制台错误。
- 部署：2026-12-26 10:16 CST `qingmeng-gpt:2.7.6`（`sha256:09bdef5f9ad3243be300c6af2d444c9fe3c2d83164f8863f818de6f843a6f5cc`），`/version=2.7.6`、healthy；DB 快照 `/root/qingmeng_before_276.sql.gz`（87,643,515B）；备份 tag `qingmeng/qingmeng-gpt:2.7.6-pre-210-20261226-021625`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.7.5] 2026-12-26 09:19 — 迁移进度台账更新 + 全量回归记录（迁移继续）

### Docs / QA
- 更新 `docs/creative-suite-progress.md` 至 2.7.4：补批注撤销/重做、画布项目复制、2.7.4 当前版本；修正“批注仍未撤销”和“将补复制”的旧描述，并写入全量回归结果。
- 全量 `pytest -q`：**1272 passed, 1 skipped**（skip = 测试环境 console assets 未构建）；本版 `npx tsc --noEmit`、`npm run build` 通过。验收仍以真实 Edge 测过的版本为准。
- 迁移仍**未全部完成**：仍需继续的视频/高级图像能力、插件市场、多智能体 Skills/CLI、画布音频/video 节点等；不把本版当作最终验收。

### Verification — 2.7.5
- `pytest -q` → **1272 passed, 1 skipped** in 125.53s；本版 `tsc --noEmit` / `npm run build` 通过；线上 `/version=2.7.5`、changelog API `current=2.7.5` / top release `2.7.5` / totals `202`。
- 部署：2026-12-26 09:21 CST `qingmeng-gpt:2.7.5`（`sha256:163edc2401a3c3d1fe52cd319a42a0d781bb5bcf3a0e8b7b7d07d6781fedae50`），`/version=2.7.5`、healthy；DB 快照 `/root/qingmeng_before_275.sql.gz`（85,045,937B）；备份 tag `qingmeng/qingmeng-gpt:2.7.5-pre-210-20261226-012127`。本版无临时用户/数据变更，邮箱验证保持 true。

## [2.7.4] 2026-12-26 09:09 — GenBox 改图批注撤销 / 重做（迁移继续）

### Added — 批注历史
- `/genbox/edit` 批注模式工具行新增「撤销 / 重做」：对编号点、文字内容、矩形/椭圆/箭头/画笔的形状/位置做 350ms 防抖快照（最多50步）；点击、绘制、移除、清空、编辑文字均可回退。
- 上传新底图、切换到上一张结果、生成成功后重置批注历史（避免旧底图标注被恢复）；未使用快捷键，避免在输入文字时抢键。已有生成版本列表/对比不变。
- 这是 GenBox 批注层的最小撤销重做；对象移动/缩放/橡皮、整个编辑视图（提示词/版本）的撤销重做仍未迁移。

### Verification — 2.7.4
- Edge 实测 `/user/#/genbox/edit`：上传工坊图 → 启用批注 → 工具行 7 个按钮（编号/矩形/椭圆/箭头/画笔/撤销/重做），初始撤销重做都 disabled → 点图加编号 → rows1、撤销可用 → 点撤销 → rows0、重做可用 → 点重做 → rows1；无 JS 异常/控制台错误。
- 部署：2026-12-26 09:11 CST `qingmeng-gpt:2.7.4`（`sha256:9bfe982d8a928f4bcb448a4ea2c1d8bf4ffd7b9b0ebb5d61a87d0041d9f6c2e5`），`/version=2.7.4`、healthy；DB 快照 `/root/qingmeng_before_274.sql.gz`（84,556,946B）；备份 tag `qingmeng/qingmeng-gpt:2.7.4-pre-210-20261226-011120`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.7.3] 2026-12-26 09:00 — 无限画布复制画布 + 迁移进度台账（迁移继续）

### Added — 多画布项目复制
- 项目条新增「复制」：把当前画布 rounds/chat/background 深拷贝到新项目 `原名 副本`（重名自动编号），新 id、重命名并切换过去；当前有 running 节点时拒绝复制；旧项目保持不动，复制后清空 undo 历史。

### Docs — 迁移进度台账
- 新增 `docs/creative-suite-progress.md`：截至 2.7.3 的三菜单已上线、部分迁移、未迁移清单，发布/验证约束，以及原始蓝图链接（蓝图顶部也加了进度链接）。明确标注**尚未完成全量迁移**，不是最终验收。
- 仍未迁移：项目级导入导出/排序/云端同步；画布框选/音视频节点/插件市场；GenBox 视频/扩展中心/改图撤销；Klong 视频/GIF/SVG/精确像素等。

### Verification — 2.7.3
- Edge 实测 `/user/#/canvas`：2 节点画布 → 点「复制」→ 出现 `画布 1（2 节点）` 与 `画布 1 副本（2 节点）` 且切换到副本；在副本删除 1 个节点 → 副本1节点；切回原画布 → 仍是 2 节点 `duplicate A/B`；再切回副本 → 1 节点 `duplicate B`，确认两份数据独立；无 JS 异常/控制台错误。
- 文档：新增 `docs/creative-suite-progress.md`（2.7.3 已上线/部分/未迁快照），原蓝图顶部加入口链接。
- 部署：2026-12-26 09:02 CST `qingmeng-gpt:2.7.3`（`sha256:e242e492c3e71a5643c90017043d898d794c3d2d072202c77c155888f0641909`），`/version=2.7.3`、healthy；DB 快照 `/root/qingmeng_before_273.sql.gz`（84,233,547B）；备份 tag `qingmeng/qingmeng-gpt:2.7.3-pre-210-20261226-010214`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.7.2] 2026-12-26 08:51 — 无限画布多画布项目（迁移继续）

### Added — 多个画布项目
- 画布页顶部新增「画布项目」条：下拉切换、新建、重命名、删除。新存储 `qm_workshop_canvas_projects_v1`（每项存 rounds/chat/background/updatedAt）+ `qm_workshop_canvas_active_project_v1`；顶部原「新画布」改为新建画布项目。
- 首次加载把已有单画布数据迁移为「画布 1」；保留原 top-level 三个 key 同步作为当前画布兼容层。切换时先保存当前项目、重置 undo 栈、清空选择/参考图/素材面板并重置视口；有节点 running 时禁止切换/新建/删除以免丢结果。重命名用浏览器 prompt；删除需确认且至少保留 1 个。
- 已修复：项目快照里的 running 节点载入时转成可重试 error，避免刷新后假运行。
- 仍未迁移：独立项目图标/排序/复制项目、项目级导入导出、云端同步、多设备、框选/音视频节点/插件等；继续按 M4。

### Verification — 2.7.2
- Edge 实测 `/user/#/canvas`：种子 2 节点且无 projects 存储 → 自动迁移 `画布 1（2 节点）`；顶部「新建画布」→ 出现 `画布 2（0 节点）` 且当前为空；刷新后仍选中 `画布 2` 并保留 2 个项目；切回 `画布 1` → 2 节点提示词 `project A/B node`；切到 `画布 2` 后重命名 `项目二` 成功；确认删除当前 `项目二` → 只剩 `画布 1（2 节点）` 且节点完整；无 JS 异常/控制台错误。
- 部署：2026-12-26 08:53 CST `qingmeng-gpt:2.7.2`（`sha256:adaa6712fbd17d00b672ec42ebb863f9052cea44a5381f3e1ed057a33254f769`），`/version=2.7.2`、healthy；DB 快照 `/root/qingmeng_before_272.sql.gz`（84,228,477B）；备份 tag `qingmeng/qingmeng-gpt:2.7.2-pre-210-20261226-005258`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.7.1] 2026-12-26 08:42 — Klong 结果图作为参考图继续改 + 下载（迁移继续）

### Added — Klong 对话编辑闭环
- Klong 每张生成结果图新增「作为参考图」与「下载」（`klong-result-N.png`）。作为参考图会 fetch 该图 blob → 写入 `referenceFile/referencePreview`（名称「上一张生成结果」）并清空旧蒙版；随后点「让 Agent 修改」即可继续对话改图，仍按用户点击生成才计费。
- 提示词画廊带入/ Agent Skills / 参考图+蒙版 / 张数等原有能力保留；此版不改变后端接口。
- 仍未迁移：生成结果直接进入参考图时的蒙版自动继承、视频结果、GIF/SVG/精确像素等。

### Verification — 2.7.1
- Edge 实测 `/user/#/klong`：种子 1 张生成结果 → figcaption 有「作为参考图」「打开原图」「下载」（`download=klong-result-1.png`）；点作为参考图 → 预览图 naturalWidth 1080、名称「上一张生成结果」、蒙版上传 UI 重新出现（旧蒙版已清）；无 JS 异常/控制台错误。
- 部署：2026-12-26 08:44 CST `qingmeng-gpt:2.7.1`（`sha256:eabff66647f9d8d3279b7dcbc15a006f8eee0a6b33780f415a5b984ecdc42343`），`/version=2.7.1`、healthy；DB 快照 `/root/qingmeng_before_271.sql.gz`（84,218,760B）；备份 tag `qingmeng/qingmeng-gpt:2.7.1-pre-210-20261226-004346`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.7.0] 2026-12-26 08:33 — 无限画布快捷键与一键整理布局（迁移继续）

### Added — 画布键盘工作流
- 新增快捷键（输入框/textarea/select/contenteditable 内不抢键）：`Ctrl/Cmd+C` 复制选中、`Ctrl/Cmd+V` 粘贴副本、`Ctrl/Cmd+A` 全选/取消全选、`Delete/Backspace` 删除选中（带确认）、`Esc` 取消选择；既有 `Ctrl/Cmd+Z` / `Ctrl/Cmd+Shift+Z` / `Ctrl/Cmd+Y` 撤销重做保留。
- 工具条新增「整理布局」：按当前 x/y 顺序把全部节点整理成 3 列网格（x=30+386*i%3，y=24+384*floor(i/3)），进入撤销/重做历史。
- 仍未迁移：真正框选/Shift 连选、分组/折叠、对齐/等距、自定义列数、音视频节点、插件市场等；继续按 M4。

### Verification — 2.7.0
- Edge 实测 `/user/#/canvas`：3 节点乱序位置 → 点「整理布局」→ 按 y/x 顺序排成 `key-b(30,24)、key-a(416,24)、key-c(802,24)`；`Ctrl+A`→selected3、`Esc`→0；点选1节点后 `Ctrl+C`/`Ctrl+V`→4节点且选中副本；等历史防抖后按 `Delete`（确认覆盖true）→3节点，`Ctrl+Z`→恢复4节点；无 JS 异常/控制台错误。
- 部署：2026-12-26 08:35 CST `qingmeng-gpt:2.7.0`（`sha256:ae0f983bc45de621412a3b558e49a8ef0e3047d1a9269a11b48b42642b5dc07a`），`/version=2.7.0`、healthy；DB 快照 `/root/qingmeng_before_270.sql.gz`（84,214,150B）；备份 tag `qingmeng/qingmeng-gpt:2.7.0-pre-210-20261226-003458`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.6.9] 2026-12-26 07:29 — 无限画布结果下载/存媒体库 + 张数显示修复（迁移继续）

### Added — 画布结果图片工作流
- 画布节点每张结果图新增「存媒体库」：写入 GenBox 媒体库，`source='canvas'`、保留提示词/模型；GenBox 媒体库来源筛选/标签新增「无限画布」，并复用既有去重逻辑。
- 结果图新增「下载」链接（`qingmeng-canvas-节点-图片.png`），保留「原图」打开与「作为参考图」。仍未迁移：上传/拖入替换、裁剪、多角度变换、批量结果组主图等。

### Fixed — 节点张数显示
- 画布节点 meta 原先读 `round.count`（CanvasRound 实际字段是 `n`），`张数` 一直为空；已改回 `round.n` 并随生成/复制/导入正确显示。

### Note
- 2.6.9 为 2.6.x 最后一个补丁版；下一功能版本进入 2.7.0。

### Verification — 2.6.9
- Edge 实测 `/user/#/canvas`：种子 1 节点（n=2、1 张工坊图）→ meta 正确显示 `gpt-image-2 · 2 张`（原空白已修为 round.n）；结果按钮有「作为参考图」「存媒体库」，下载链接 `qingmeng-canvas-1-1.png`；点存媒体库 → localStorage 新增 `{prompt:'save result prompt',model:'gpt-image-2',source:'canvas'}`；跳转 `/genbox/library` 显示 1 条媒体且来源标签「无限画布」、筛选 option 含「无限画布」；无 JS 异常/控制台错误。
- 部署：2026-12-26 07:31 CST `qingmeng-gpt:2.6.9`（`sha256:e9686c453fec7c6642115ff6e6dd26801733628fe4c31912e9589ab1b6781121`），`/version=2.6.9`、healthy；DB 快照 `/root/qingmeng_before_269.sql.gz`（84,096,948B）；备份 tag `qingmeng/qingmeng-gpt:2.6.9-pre-210-20261225-233135`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.6.8] 2026-12-26 07:21 — 无限画布素材库（读取 GenBox 媒体库）（迁移继续）

### Added — 画布素材资产入口
- 画布工具条与空画布状态新增「素材库」入口：打开面板列出最多12项 GenBox 本地媒体库素材（读取 `qm_genbox_library_v1`，缩略图/提示词），一键「作为参考图」或「填入提示词」；另有「管理媒体库」链接到 GenBox 媒体库页。
- 素材库数据与 GenBox 媒体库共用，不复制、不写入用户画廊；未新增后端调用。空画布状态也能打开（不用先有节点）。
- 仍未迁移：独立上传文件到画布素材库、素材分类/搜索/收藏、拖入画布生成节点、音视频/3D 素材、插件市场、SDK 等；继续按 M4。

### Verification — 2.6.8
- Edge 实测 `/user/#/canvas`：空画布状态可见「从素材库选择」→ 读 `qm_genbox_library_v1` 的 1 条素材，面板显示提示词「素材库里的提示词 A」→ 点「填入提示词」→ `#studio-prompt` 值变为该提示词、面板关闭；再次打开点「作为参考图」→ `.up-studiorref img` naturalWidth 1080、input 清空、面板关闭；无 JS 异常/控制台错误。
- 部署：2026-12-26 07:23 CST `qingmeng-gpt:2.6.8`（`sha256:19bf4530a2f802510497c8fe86b6a1e7435e2596b72e84ab510a117dc93ebd41`），`/version=2.6.8`、healthy；DB 快照 `/root/qingmeng_before_268.sql.gz`（84,109,560B）；备份 tag `qingmeng/qingmeng-gpt:2.6.8-pre-210-20261225-232258`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.6.7] 2026-12-26 07:10 — 无限画布复制选中 / 粘贴副本（迁移继续）

### Added — 节点复制粘贴
- 多选后点「复制选中」将选中节点快照放入本次页面内存剪贴板；工具条「粘贴 (N)」把副本放到原节点右下方（偏移 36px + 每个22px），自动生成新 id，重新选中副本。
- 若父节点也在同批复制中，parentId 会映射到新 id 并正确连线；引用外部父节点则保持原 parentId。运行中节点复制为可重试 error，避免出现两个 running 节点。复制/粘贴进入现有撤销/重做历史；剪贴板不跨刷新/标签页。
- 仍未迁移：系统剪贴板/跨标签页、Ctrl+C/V 快捷键、复制为图片/导出节点、分组、音频/视频节点等；继续按 M4。

### Verification — 2.6.7
- Edge 实测 `/user/#/canvas`：2 节点（B.parentId=A）→ 全选 → 点「复制选中」→「粘贴 (2)」→ 4 节点、2 条连线、新选中复制出的 2 个；localStorage 中 4 个 id 唯一，副本 B 的 parentId 指向副本 A（共同复制时 parentId 已重映射）；等历史防抖后点撤销 → 回到 2 节点 / 1 条连线；无 JS 异常/控制台错误。
- 部署：2026-12-26 07:12 CST `qingmeng-gpt:2.6.7`（`sha256:92829cb9ca0ce7521dd6aff3f72931a803bc80c003e336bedb183305c4636121`），`/version=2.6.7`、healthy；DB 快照 `/root/qingmeng_before_267.sql.gz`（84,150,309B）；备份 tag `qingmeng/qingmeng-gpt:2.6.7-pre-210-20261225-231234`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.6.6] 2026-12-26 06:59 — Klong Agent 技能预设（迁移继续）

### Added — Klong Agent Skills v1
- Klong 设置区新增「Agent 技能」下拉：通用创作、电商主图、品牌 Logo、绘本插画、电影分镜、产品摄影；每项显示简短说明，选择后会把技能指令块（【技能：…】）放在送给 Agent 的消息最前（不改变用户输入显示）。
- 技能与参考图/蒙版提示会一起传递，Agent 生成的 prompt 继续由用户点击「生成图片」才计费；技能为本地预设提示词，不是外部工具/CLI 调用。
- 仍未迁移：真正的可执行 Agent Skills/CLI、第三方技能包安装、多智能体编排等；继续按 M3。

### Verification — 2.6.6
- Edge 实测 `/user/#/klong`：技能下拉 6 项 `通用创作/电商主图/品牌 Logo/绘本插画/电影分镜/产品摄影`；选电商主图显示说明「主体突出、干净背景、留出标题区、商业摄影光线。」；输入「做一张夏季青柠气泡水的主图」→ 发送 → assistant 返回 299 字提示词。CDP 检查 assistant 请求含 `【技能：电商主图】`、`电商主图设计` 技能指令与用户输入三部分；无 JS 异常/控制台错误。
- 部署：2026-12-26 07:00 CST `qingmeng-gpt:2.6.6`（`sha256:db3a013b51d3be272984b0d853a366190a8ea1608369124bf8fda781e37ea88f`），`/version=2.6.6`、healthy；DB 快照 `/root/qingmeng_before_266.sql.gz`（84,071,142B）；备份 tag `qingmeng/qingmeng-gpt:2.6.6-pre-210-20261225-230058`。验收临时用户/会话/1 条计费记录已清理，邮箱验证恢复 true。

## [2.6.5] 2026-12-26 06:51 — Klong 蒙版局部重绘（Mask）接入（迁移继续）

### Added — Klong 蒙版上传
- 选参考图后新增「选择蒙版（可选）」：PNG/JPG/WebP ≤50MB，预览/文件名/移除；替换参考图或移除参考图会自动清空蒙版，避免尺寸不匹配。
- 生成时若同时有蒙版，`FormData` 追加 `mask`（不改后端，接口本来已走 `parse_image_edit_request` → `mask_sources`），prompt 追加「仅重绘蒙版透明区域，其他保持原样」；Agent 上下文也会说明有蒙版，提示词要求只改蒙版区域。
- 仍未迁移：蒙版在线绘制/反选/羽化、与参考图尺寸校验、模型是否支持蒙版的自动提示，以及 GIF/SVG/精确像素等；继续按 M3。

### Verification — 2.6.5
- Edge 实测 `/user/#/klong`：预置带提示词的 assistant 消息 → 选 304,602B 参考图 → 生成 1080×1080 蒙版 PNG（27,172B，中心透明）→ 蒙版预览加载、两个名称可见 → 点生成 → 1 张结果图成功、无错误。CDP 解码 edit 请求：`hasMask=true`（含 `name="mask"`）、`hasMaskFilename=true`（`mask-test.png`）、`hasMaskPrompt=true`（追加「已上传蒙版…」）；无 JS 异常/控制台错误。
- 部署：2026-12-26 06:52 CST `qingmeng-gpt:2.6.5`（`sha256:52e4dacb2e46224be97bc2a7d47d80fa03315d5c48243bc589888af72dc3cd43`），`/version=2.6.5`、healthy；DB 快照 `/root/qingmeng_before_265.sql.gz`（84,044,297B）；备份 tag `qingmeng/qingmeng-gpt:2.6.5-pre-210-20261225-225236`。验收临时用户/会话/1 条计费记录已清理，邮箱验证恢复 true。

## [2.6.4] 2026-12-26 06:42 — GenBox 本地纯色背景抠图（迁移继续）

### Added — GenBox 独立子页「抠图」
- 新路由 `/user/#/genbox/cutout`；GenBox 多模型对比与精准改图顶部可进入。上传图片后浏览器本地处理：四角取样背景色、从四边向内泛洪相近颜色（容差 1–100 可调），输出透明 PNG（长边≤1024）和去除比例，支持下载；不调用模型/不消耗额度。
- 这是纯色/近似纯色背景的本地抠图；复杂背景 ONNX 抠图、发丝级边缘、手动擦除/恢复画笔、透明图继续改图等尚未迁移，不等同于 GenBox 原版模型抠图。

### Verification — 2.6.4
- Edge 实测 `/user/#/genbox/cutout`：合成 200×200 白底+红圆 PNG → 自动抠图，`bg=rgb(255 255 255)`、结果 `200×200 · 去除 75% 边缘背景`、下载名 `solid-test-cutout.png`；读取结果像素 `corner_alpha=0 / inner_alpha=255 / inner_rgb=[225,29,72]`，透明背景和中心红圆保留正确；无 JS 异常/控制台错误。
- 部署：2026-12-26 06:43 CST `qingmeng-gpt:2.6.4`（`sha256:96e033e7e309e421778fefa385367dbdbaf6e276c8315fe13fbbbec3d522b0bd`），`/version=2.6.4`、healthy；DB 快照 `/root/qingmeng_before_264.sql.gz`（84,048,905B）；备份 tag `qingmeng/qingmeng-gpt:2.6.4-pre-210-20261225-224351`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.6.3] 2026-12-26 06:32 — 无限画布小地图 / 视口 / 点击跳转（迁移继续）

### Added — 画布小地图
- 画布工具条下方新增小地图：按画布实际宽高缩放显示所有节点（节点缩略块可点击跳转）；蓝色视口框随 scroll/缩放/缩放改变实时更新，点击小地图空白处把视口中心跳到点击位置。
- 监听 canvas 的 scroll 与 zoom/rounds 变化做同步；`onMounted` 后初始化视口大小。小地图为纯展示，不改变节点数据或导出。
- 仍未迁移：小地图拖拽视口、折叠/隐藏开关、节点缩略图内容、音频/视频节点、插件市场、素材资产库等；继续按 M4。

### Verification — 2.6.3
- Edge 实测 `/user/#/canvas`：2 节点（远距离）→ 小地图 `163×108`、2 个节点缩略块，视口框 `left:0 top:0 width95.06 height109.79`；把画布 scrollLeft 设 400 → 视口 `left:41.51`（同步）；点第2个缩略块 → `scrollLeft=674`（贴滚动边界）；点小地图左上角 → 回到 `scrollLeft=0 / scrollTop=0`；无 JS 异常/控制台错误。
- 部署：2026-12-26 06:34 CST `qingmeng-gpt:2.6.3`（`sha256:3b9ef02b0ef5f60d49606de30b43972db2d964d59cb612824aed3aa88d9a4c76`），`/version=2.6.3`、healthy；DB 快照 `/root/qingmeng_before_263.sql.gz`（84,046,357B）；备份 tag `qingmeng/qingmeng-gpt:2.6.3-pre-210-20261225-223434`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.6.2] 2026-12-26 06:24 — 无限画布多选 / 全选 / 批量删除（迁移继续）

### Added — 节点多选与批量操作
- 每个节点卡片头部有勾选按钮；选中后节点有主色描边。工具条新增「全选/取消全选」「删除选中 (N)」，删除前需确认，批量删除同样进入撤销/重做历史。
- 节点列表变化会自动清理失效选择；选中状态不写入 localStorage/导出（属 UI 临时状态）。
- 仍未迁移：真正拖拽框选、Shift 连选、复制/粘贴/分组、小地图、音频/视频节点、插件市场、素材资产库等；继续按 M4。

### Verification — 2.6.2
- Edge 实测 `/user/#/canvas`：3 节点种子 → 勾选第1/第3个（`selected=2`、按钮「删除选中 (2)」）→ 确认删除 → 剩1个节点且选中清0 → 等历史防抖后撤销 → 3 节点恢复；「全选」→ `selected=3` 且按钮变「取消全选」；再点 → `selected=0` 回到「全选」；无 JS 异常/控制台错误。
- 部署：2026-12-26 06:26 CST `qingmeng-gpt:2.6.2`（`sha256:0c1eabc7dc8df376004d9c01984ce8b207bb656e6c3b615da0e0ea80c1070bd1`），`/version=2.6.2`、healthy；DB 快照 `/root/qingmeng_before_262.sql.gz`（84,039,826B）；备份 tag `qingmeng/qingmeng-gpt:2.6.2-pre-210-20261225-222553`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.6.1] 2026-12-26 06:15 — 无限画布「作为参考图」生成节点连线（迁移继续）

### Added — 节点上下游连线
- 从结果图点「作为参考图」时同时记住 `referenceSourceId`；创建新节点时写入 `parentId`。无限画布在 `.up-studiocanvas__inner` 内用 SVG 为有 parentId 的节点画带箭头的连线（仅当父节点仍在时），节点拖动/撤销/重做时随坐标自动更新。
- 导出画布自然带上 parentId；导入画布恢复 parentId 并重建连线。移除参考图会清空来源，避免错误连线。
- 仍未迁移：节点任意端口手工连线/选择多重引用、上下游高亮、连线删除、小地图、框选多选、音视频节点、插件市场、素材资产库等；继续按 M4。

### Verification — 2.6.1
- Edge 实测 `/user/#/canvas`：种子 2 节点（child.parentId=parent）→ 1 条 SVG 连线，坐标 `x1=207,y1=169 → x2=627,y2=175`；删父节点 → 节点1/连线0；点撤销 → 节点2/连线1 恢复；无 JS 异常/控制台错误。
- 部署：2026-12-26 06:17 CST `qingmeng-gpt:2.6.1`（`sha256:60f9982065d9b0a89de0b494869cb3a65ba111ce1bf280c3114aea31999856e4`），`/version=2.6.1`、healthy；DB 快照 `/root/qingmeng_before_261.sql.gz`（84,030,729B）；备份 tag `qingmeng/qingmeng-gpt:2.6.1-pre-210-20261225-221700`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.6.0] 2026-12-26 06:06 — GenBox 扩图（迁移继续）

### Added — GenBox 独立子页「扩图」
- 新路由 `/user/#/genbox/expand`（`GenBoxExpandView`），从 GenBox 多模型对比/精准改图顶部进入。
- 上传底图 → 选扩展方向（四周/左右/上下）与幅度（10%–40%）→ 本地 Canvas 生成扩展画布（模糊缩放背景 + 中心原图，长边≤2048）→ 显示扩展预览 → 「生成扩图」用现有图片编辑接口（multipart）。
- 提示词追加「只补全新增的扩展区域，保持原图主体/构图/细节，不得出现边框、白边或重复画面」；结果可存 GenBox 媒体库/打开原图。
- 这是 GenBox 扩图的画布占位+图片编辑实现；真正的模型侧精确扩图能力/约束、原图局部像素级保留与 GenBox 的尺寸能力校验未迁移。其它 GenBox 空白仍为批注每形状文字、改图撤销重做、抠图、视频、扩展中心。

### Verification — 2.6.0
- Edge 实测 `/user/#/genbox/expand`：上传 304,602B 工坊图 → 生成 1512×1512 扩展预览（四周20%）→ 改「左右扩展 / 30%」→ 预览变 1728×1080；填要求生成 → 结果图加载成功（1586×992），Network 只有 `items → covers/… → edit`，确认走现有图片编辑接口；无 JS 异常/控制台错误。
- 部署：2026-12-26 06:07 CST `qingmeng-gpt:2.6.0`（`sha256:69acb30f5c427a6fa7737fd0ef4294ec71e25f43a9abf9fb0cc6f5873a2db413`），`/version=2.6.0`、healthy；DB 快照 `/root/qingmeng_before_260.sql.gz`（84,034,538B）；备份 tag `qingmeng/qingmeng-gpt:2.6.0-pre-210-20261225-220741`。验收临时用户/会话/1 条计费记录已清理，邮箱验证恢复 true。

## [2.5.9] 2026-12-26 05:54 — GenBox 图形批注：矩形/椭圆/箭头/画笔（迁移继续）

### Added — GenBox 精准改图的完整图形批注
- `/genbox/edit` 批注模式新增工具：编号、矩形、椭圆、箭头、画笔（SVG 实时预览）；拖拽绘制，画笔为折线轨迹；状态存 `shapes`，与文字编号共用清除/切换源清理。
- 生成时 `annotatedFile()` 除红色编号圆点外在画布上绘制矩形/椭圆/箭头/画笔（≤1600px PNG），并在 prompt 后追加图形标注说明；无任何批注时仍走原始文件/URL 路径。
- 编号批注仍是「点图+文字」；图形的每个形状尚未绑定独立文字说明（用总修改要求描述），整图撤销/重做也尚未加入 GenBox 改图。扩图/抠图/视频/扩展中心仍待迁移。
- 2.5.9 是 2.5.x 系列最后一个补丁版本；遵循用户版本号规则，下一个（含新功能）将进入 2.6.0。

### Verification — 2.5.9
- Edge 实测 `/user/#/genbox/edit`：上传 304,602B 底图 → 批注工具可见 `编号/矩形/椭圆/箭头/画笔` → 画矩形、椭圆、箭头、画笔 → SVG 数量 `rect1/ellipse1/line1/polyline1`，提示「图形批注 4 个」→ 填修改要求并生成 → 对比出现、图形已清空、无错误。CDP 解码 `Network.getRequestPostData`：`hasShapeNote=true`（prompt 含「图中还有 4 个红色图形标出的修改区域」）、`hasPngName=true`（上传 `genbox-annotated.png`），证明图形真的画进 PNG 并提交。
- 部署：2026-12-26 05:56 CST `qingmeng-gpt:2.5.9`（`sha256:a76b3e851e55f51b522c3334208341750207f841fad64968fdc933617227c9f6`），`/version=2.5.9`、healthy；DB 快照 `/root/qingmeng_before_259.sql.gz`（84,025,617B）；备份 tag `qingmeng/qingmeng-gpt:2.5.9-pre-210-20261225-215637`。验收临时用户/会话/1 条计费记录已清理，邮箱验证恢复 true。

## [2.5.8] 2026-12-26 05:45 — Klong 参考图编辑 + 多张生成（迁移继续）

### Added — Klong 对话绘画接入参考图图片编辑
- `KlongView` 设置区新增「选择参考图（可选）」上传（PNG/JPG/WebP/GIF ≤50MB、预览/文件名/移除），有参考图时生成走 `workshopApi.edit(FormData)`（图片编辑接口），没有时仍走文生图；Agent 提示词会附加“基于参考图编辑，保留/修改要写清”的上下文。
- 设置区新增「张数 1–4」，文生图与图片编辑都按所选张数提交；继续使用当前用户钱包、现有审核与 `LoggedCall`，参考图不会泄漏给别处。
- 未迁移仍是 Klong 的全系模型专有参数（GIF/SVG/Mask/精确像素）、视频、Agent Skills 等；继续按 M3。

### Verification — 2.5.8
- Edge 实测 `/user/#/klong`：上传 304,602B 工坊图作参考图 → 预览加载成功 → 张数选 2 → Agent 返回 291 字提示词 → 点生成图片 → **2 张结果图均加载成功**；CDP Network 捕获到的 workshop 请求顺序为 `items → covers/… → assistant → edit`，确认走图片编辑接口而非 `/generate`；无 JS 异常/控制台错误。
- 部署：2026-12-26 05:46 CST `qingmeng-gpt:2.5.8`（`sha256:8518aacbf3c477f86305f6267e728c4d248adf026563f3cbd973c0922a26f25d`），`/version=2.5.8`、healthy；DB 快照 `/root/qingmeng_before_258.sql.gz`（84,020,022B）；备份 tag `qingmeng/qingmeng-gpt:2.5.8-pre-210-20261225-214640`。验收临时用户/会话/2 条计费记录已清理，邮箱验证恢复 true。

## [2.5.7] 2026-12-26 05:36 — 无限画布撤销 / 重做（迁移继续）

### Added — 画布撤销重做
- 画布工具条新增「撤销 / 重做」按钮；快捷键支持 `Ctrl/Cmd+Z` 撤销、`Ctrl/Cmd+Shift+Z` 或 `Ctrl/Cmd+Y` 重做（输入框/textarea 内不抢快捷键）。
- 节点列表变更（新建、删除、生成/重试状态、拖拽位置、导入等）350ms 防抖后记录快照，栈上限 50；新操作会清空 redo 栈；撤销后即使最后一个节点被删，工具条也会因为 canUndo 保留。
- 仍未迁移：小地图、节点连线、框选多选、音频/视频节点、插件市场、素材资产库等；继续按 M4。

### Verification — 2.5.7
- Edge 实测 `/user/#/canvas`：删除唯一节点后 `nodes=0` 但工具条仍在且「撤销」可用；点撤销 → `nodes=1 / prompt=history test prompt`、重做可用；`Ctrl+Z` 在 JS 按键事件中无异常（此时 undo 栈已到底，所以 no-op 正确）；点重做 → `nodes=0`、工具条保留可 undo。无 JS 异常/控制台错误。
- 部署：2026-12-26 05:38 CST `qingmeng-gpt:2.5.7`（`sha256:91b8a3080c34729c75abc9a78fa9d7bf4f3fd4f3098adc9c6169cdcb20472b3c`），`/version=2.5.7`、healthy；DB 快照 `/root/qingmeng_before_257.sql.gz`（84,008,214B）；备份 tag `qingmeng/qingmeng-gpt:2.5.7-pre-210-20261225-213815`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.5.6] 2026-12-26 05:27 — 修复站内更新日志缺版本（2.2.0–2.5.5 全部补回）

### Fixed — “更新日志”弹窗只显示到 2.1.0
- 根因：`services/changelog_service.py` 的 `_RELEASE_PATTERN` 要求 `## [版本] 日期 时间` 后直接行尾；2.2.0 起标题带有 `— 迁移说明` 后缀，解析器直接把整个 release 跳过，前端 `/api/system/changelog` 因此看不到 2.2.0–2.5.5（9 个版本，内容原本已在 CHANGELOG.md）。
- 修复：标题日期/时间后允许显示用短标题（捕获逻辑仍取方括号里的版本）；同时补回归 `test_release_heading_with_title_suffix_is_parsed`。解析后 `changelog_service.view(50).totals.releases` 从 173 变 182，最新列表现在包含 `2.5.5, 2.5.4, 2.5.3, 2.5.2, 2.5.1, 2.5.0, 2.4.0, 2.3.0, 2.2.0`，再往下接 2.1.0；之前各版本的正文/验证/部署记录都补回。
- 测试：`tests/test_changelog_service.py` 11 passed（新增 1 条）；本次无前端构建变更，仍按既有 dist 部署，`/version=2.5.6`。
- 注：以后每次发布都继续在 CHANGELOG.md 写对应版本记录，并保持 `## [版本] 日期 时间`（标题后缀现在也支持）。

## [2.5.5] 2026-12-26 05:19 — 无限画布平移 / Ctrl 滚轮缩放 / 重置视图（迁移继续）

### Added — 画布基础操作
- `.up-studiocanvas` 空白区域按住拖动可平移画布（改 scrollLeft/scrollTop，排除节点/按钮/输入控件避免抢事件）。
- 在画布上按 `Ctrl/Meta + 滚轮` 以 0.25 步长缩放（普通滚轮仍保持页面滚动）；中心百分比重置为 100% 并滚回左上角（`resetView`）。
- 仍未迁移：小地图、节点连线、撤销重做、框选多选、音频/视频节点、插件市场、素材资产库等；继续按 M4。

### Verification — 2.5.5
- Edge 实测 `/user/#/canvas`：两节点种子后画布 `scrollWidth 1590 > clientWidth 916`；空白拖拽 `pointerdown/move` → `scrollLeft 200→250`（竖向内容仅多 2px，浏览器把 `scrollTop` 钳到 2，属正常滚动边界）；`Ctrl+wheel deltaY=-100` → 缩放 `125% / scale(1.25)`；点重置 → `100% / scale(1) / scrollLeft=0 / scrollTop=0`；无 JS 异常/控制台错误。
- 部署：2026-12-26 05:20 CST `qingmeng-gpt:2.5.5`（`sha256:5988f30cb8ff12c9dff186aa94ef4464a3f7b9540da9c8462b53c75b5519c0e9`），`/version=2.5.5`、healthy；DB 快照 `/root/qingmeng_before_255.sql.gz`（84,017,102B）；备份 tag `qingmeng/qingmeng-gpt:2.5.5-pre-210-20261225-212051`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.5.4] 2026-12-26 05:11 — 无限画布缩放（迁移继续）

### Added — 画布缩放与按缩放比例拖拽
- 画布工具条增加「− / {{缩放%}} / ＋」按钮，缩放范围 0.5–2.0（步长 0.25，中心按钮重置 100%）。
- 节点放进 transform 缩放内层；节点拖动把像素位移除以 `zoom`，缩放后拖拽不会漂移；画布外框高度随缩放调整。
- 仍未迁移：滚轮缩放、拖动画布/平移、小地图、节点连线、撤销重做、框选多选、音频/视频节点、插件市场、素材资产库等；继续按 M4。

### Verification — 2.5.4
- Edge 实测 `/user/#/canvas`：初始 `100% / transform:scale(1) / height:620px`；点放大 → `125% / scale(1.25) / height:775px`；在 125% 下拖拽 100px → 节点 `left` 从 30px 变 **110px**（+80 = 100/1.25，按缩放换算正确）；点重置回 `100% / scale(1)`；无 JS 异常/控制台错误。
- 部署：2026-12-26 05:13 CST `qingmeng-gpt:2.5.4`（`sha256:f5a59ab205fcdedb139a4a14903c79475803d12c716fd2113d1f07f58ca59746`），`/version=2.5.4`、healthy；DB 快照 `/root/qingmeng_before_254.sql.gz`（84,039,706B）；备份 tag `qingmeng/qingmeng-gpt:2.5.4-pre-210-20261225-211300`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.5.3] 2026-12-26 05:03 — 无限画布导出/导入/背景（迁移继续）

### Added — 无限画布基础能力补齐
- 画布节点 ≥1 时显示工具条：背景切「点阵 / 网格 / 空白」；导出画布 JSON（format/version/exportedAt/rounds/chat）；导入画布 JSON。
- 导入会校验 rounds 数组、过滤非字符串图片、最多 60 节点、恢复 chat；运行中的节点导入后标成可重试的 error；导入前确认会替换当前节点/对话。
- 背景选择存 `localStorage` (`qm_workshop_canvas_bg_v1`)；导出文件下载为 `qingmeng-canvas-YYYY-MM-DDTHH-MM-SS.json`。
- 无限画布仍缺：缩放/拖动画布/小地图、节点连线、撤销重做、框选多选、音频/视频节点、插件市场、素材资产库等；继续按 M4。

### Verification — 2.5.3
- Edge 实测 `/user/#/canvas`：种子 1 个节点后工具条显示点阵/网格/空白/导出画布/导入画布；点「网格」class 变 `is-bg-grid`；导出 blob 420 字节、`format=qingmeng-workshop-canvas`、rounds=1、文件名 `qingmeng-canvas-2026-12-25T21-06-12.json`；用另一个 JSON 导入后节点 prompt 变 `imported canvas prompt`、localStorage 同步、背景 `grid` 保留；无 JS 异常/控制台错误。
- 部署：2026-12-26 05:05 CST `qingmeng-gpt:2.5.3`（`sha256:4627b23b7f86f71d7ccc57aa6183a52715a31803e4aa5a0ec2bc10227ab4f775`），`/version=2.5.3`、healthy；DB 快照 `/root/qingmeng_before_253.sql.gz`（84,023,045B）；备份 tag `qingmeng/qingmeng-gpt:2.5.3-pre-210-20261225-210520`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.5.2] 2026-12-26 04:52 — GenBox 编号批注 v1（迁移继续）

### Added — GenBox 精准改图可点图加编号批注
- `GenBoxEditView` 新增「编号批注」开关：点底图任意位置加 1..N 红色编号，每条可填写该处修改说明、单个移除，或清除全部；`以此结果继续改图`/换底图会清空批注。
- 生成时若存在批注：把编号圆点绘到原图（最长边≤1600 的 PNG）上传给现有图片编辑接口，并在修改要求后追加编号说明（图片中红色编号 = 对应文案）。无批注时仍走原始文件 / URL 的路径。
- 本版是 GenBox 批注功能的 **编号点选 v1**；箭头、矩形、椭圆、画笔、文字块与撤销重做仍未迁移。扩图、抠图、视频、扩展中心等亦未迁移。

### Verification — 2.5.2
- Edge 实测 `/user/#/genbox/edit`：选 304,602B 底图 → 开「编号批注」点图 45%/40% → 出现 1 个红编号 pin 及说明输入 → 填「把这里换成一只小帆船」→ 生成成功 → 对比图出现，pins 清除，无异常。CDP `Network.getRequestPostData` 取到的编辑请求体为 **2,721,324 字符**（原图仅 304KB），说明走了带标注 PNG 的 multipart 上传而不是原 URL JSON 路径。
- 部署：2026-12-26 04:54 CST `qingmeng-gpt:2.5.2`（`sha256:d830af99a9790be4d388f6ff2303a82719a0f242828be5b015f9b12a41e68dd9`），`/version=2.5.2`、healthy；DB 快照 `/root/qingmeng_before_252.sql.gz`（84,039,243B）；备份 tag `qingmeng/qingmeng-gpt:2.5.2-pre-210-20261225-205414`。验收临时用户/会话/3 条计费记录已清理，邮箱验证恢复 true。

## [2.5.1] 2026-12-26 04:43 — GenBox 提示词辅助（迁移继续）

### Added — 多模型对比 / 精准改图均可让助手优化提示词
- `GenBoxView` 提示词区新增「让助手优化提示词」按钮；`GenBoxEditView` 修改要求区新增「让助手优化修改要求」按钮。
- 两个按钮调用现有文本模型助手 `/api/user/workshop/assistant`（`LoggedCall` 文本计费，非图像计费），收到的 prompt 写回输入框让用户自己确认；优化中禁用防重复提交，超过 4000 字符先提示缩短，失败显示原错误并保留输入。
- 输入框到模型调用前仍走现有内容审核；不会自动生成/自动扣图像费用或覆盖历史版本。
- 未迁移仍是 GenBox 批注画笔/箭头/矩形/椭圆/文字、扩图、抠图、视频、扩展中心等。
- 版本号规则按用户要求调整：补丁位递增（2.5.0 → 2.5.1 → … → 2.5.9 才进 2.6.0），本次使用 2.5.1；后续每次更新 +1。

### Verification — 2.5.1
- Edge 实测 `/genbox` 提示词 9 字 → 点「让助手优化提示词」→ 写回 196 字；`/genbox/edit` 修改要求 → 点「让助手优化修改要求」→ 写回 202 字；两次均无 JS 异常/控制台错误。验收临时用户/会话/2 条计费记录已清理，邮箱验证恢复 true。
- 部署：2026-12-26 04:46 CST `qingmeng-gpt:2.5.1`（`sha256:01d8168454685c11a5e933fe6bd8e47f1694b0cfd67c9686a995d8fb352d92d0`），`/version=2.5.1`、healthy；DB 快照 `/root/qingmeng_before_251.sql.gz`（84,013,258B）；备份 tag `qingmeng/qingmeng-gpt:2.5.1-pre-210-20261225-204604`。

## [2.5.0] 2026-12-26 04:35 — GenBox 本地媒体库（迁移继续）

### Added — GenBox 媒体库子页
- `/user/#/genbox/library`（`GenBoxLibraryView`），GenBox 顶部增加「媒体库」入口；空态、搜索（提示词/模型）、按来源筛选（多模型对比 / 精准改图）、数量统计。
- 多模型对比的每个模型卡片新增「存入媒体库」；精准改图的当前版本也有「存入媒体库」；去重基于图片 URL，图片、提示词、模型、来源、时间存 `localStorage` 的 `qm_genbox_library_v1`。
- 媒体库卡片可打开原图、复制提示词、删除；最多保留 200 张本地记录。**不额外扣费、不写入用户画廊/后台图片索引**，删除仅影响本地媒体库。
- 未迁移：GenBox 批注画笔/箭头/矩形/椭圆/文字、扩图、抠图、视频、扩展中心等；继续按 M2。

### Verification — 2.5.0
- Edge 实测 `/user/#/genbox/library` 空态正确；多模型对比生成后点第一张结果的「存入媒体库」，库内出现 1 张卡片（1/1 张），封面加载成功、显示提示词与模型来源；搜索 `nomatch` 后卡片为 0；无 JS 异常/控制台错误/横向溢出。测试只点了第一张卡片的存入，未点第二个模型，所以库内为 1 张，符合按钮语义。
- 部署：2026-12-26 04:36 CST `qingmeng-gpt:2.5.0`（`sha256:e79d1dfdbd4d897274ace5d709001b435f2647c41c6ee63e8105139d520f1c33`），`/version=2.5.0`、healthy；DB 快照 `/root/qingmeng_before_250.sql.gz`（84,046,208B）；备份 tag `qingmeng/qingmeng-gpt:2.5.0-pre-210-20261225-203657`。验收临时用户/会话/2 条计费记录已清理，邮箱验证恢复 true。

## [2.4.0] 2026-12-26 04:25 — Klong 提示词画廊 / 带入对话（迁移继续）

### Added — Klong 独立菜单的提示词画廊子页
- 新路由 `/user/#/klong/prompts`（`KlongPromptsView`），从 Klong 菜单顶部「提示词画廊」进入；不并入创意工坊菜单。
- 复用工坊 2536 条提示词：搜索标题/提示词/作者/标签、按标签筛选、每页 24 条加载更多、封面失败占位、复制提示词。
- 每条卡片的「带入对话」把提示词通过 `sessionStorage` 送到 `/klong` 的输入框，不自动发送/生图；用户在 Klong 对话里明确发送与点「生成图片」后才发生计费。KlongView 添加对应的 prefill 读取与「提示词画廊」入口。
- 仍未迁移的 Klong 功能：全系图像（GIF/SVG/Mask/精确像素等）、视频生成/首尾帧/多模态参考、Agent Skills/CLI 等；继续按 M3。

### Verification — 2.4.0
- Edge 实测 `/user/#/klong/prompts`：显示 24 张卡 / 2536 条 / 15 个标签、无横向溢出；用首条标题搜索得到 2 条（无匹配词返回 0，符合预期）；选第一条点「带入对话」→ 跳回 `/klong` 且输入框预填 1202 字提示词；无 JS 异常/控制台错误。
- 部署：2026-12-26 04:27 CST `qingmeng-gpt:2.4.0`（`sha256:80c81c4b234f44e18505fd4446dfd4d77a1bb2c3b41e1f07f32b570ef3b0b611`），`/version=2.4.0`、healthy；DB 快照 `/root/qingmeng_before_240.sql.gz`（84,068,784B）；备份 tag `qingmeng/qingmeng-gpt:2.4.0-pre-210-20261225-202720`。验收临时用户/会话/审计已清理，邮箱验证恢复 true。

## [2.3.0] 2026-12-26 04:16 — GenBox 精准改图 / 版本对比（迁移继续）

### Added — GenBox 菜单内新增「精准改图」独立子页
- 新路由 `/user/#/genbox/edit`（`GenBoxEditView`），GenBox 顶部新增「精准改图」入口，独立于多模型对比；不合并到其它菜单。
- 上传底图（PNG/JPG/WebP/GIF，≤50MB）→ 写修改要求 → 选图像模型/质量 → 调既有 `/api/user/workshop/edit` 的 FormData multipart；使用既有 `LoggedCall` 钱包预检/扣费/失败不扣。
- 改图结果保留「改图前 / 改图后」并排版本；支持「以此结果继续改图」（切到 JSON `image_url` 编辑接口，不需要重新上传）、打开结果原图、多个历史版本缩略图切换。
- 本版只覆盖 GenBox 的「精准改图基本版 + 版本对比」：尚未迁移画笔/箭头/矩形/椭圆/文字批注、扩图、抠图、视频、媒体库；继续按 blueprint 的 M2 分期推进。

### Verification — 2.3.0
- Edge 实测 `/user/#/genbox/edit`：从工坊取一张 304602B 的 webp 底图 → 文件选择/预览 `naturalWidth>0` → 输入 24 字修改要求 → 生成成功 → 前后两张对比图均加载（1080² / 1254²），无错误无 JS 异常；点「以此结果继续改图」后底图来源切换为上一张结果 URL，可继续编辑。
- 验收中发现测试等待条件被「质量」选项提前满足（模型尚未加载完），但实际生成完成说明模型在选择前已就绪；无需改代码。临时用户/会话/1 条计费记录已清理，`email_verification_required` 恢复 true。
- `npx tsc --noEmit`、`npm run build` 通过；部署 2026-12-26 04:18 CST `qingmeng-gpt:2.3.0`（`sha256:c5148620445a4fbd6a756b89cec7af2aa19346aa880c2ab9e1be681e13104d12`），`/version=2.3.0`、healthy；DB 快照 `/root/qingmeng_before_230.sql.gz`（84,065,070B）；备份 tag `qingmeng/qingmeng-gpt:2.3.0-pre-210-20261225-201854`。

## [2.2.0] 2026-12-26 04:00 — 三独立创作菜单 M1（迁移进行中）

### Added — 独立菜单与首个可运行切片
- 三套独立菜单不再合在一个页面：
  - **GenBox 创作台** `/user/#/genbox`（顶部菜单 `GenBox`，新 `GenBoxView`）
  - **Klong 智能体工作台** `/user/#/klong`（顶部菜单 `Klong`，新 `KlongView`）
  - **无限画布** `/user/#/canvas`（顶部菜单 `无限画布`；2.1.0 的 `/workshop/studio` 保留别名跳转）
- **GenBox 菜单**：已迁移 GenBox 的首个核心切片——同一提示词多模型并排对比：2–4 个图像模型复选、每个模型独立生成/失败/耗时、图片结果、重新生成；复用 `billingApi.pricing` 的供应商图标与价格和 `workshopApi.generate` 的 `LoggedCall` 计费。精准改图/扩图/版本对比/素材库仍未迁入，属“迁移进行中”，不是全量完成。
- **Klong 菜单**：已迁移 Agent 对话→图像生成第一切片：文本模型对话（`/api/user/workshop/assistant`）、对话历史带上上一轮提示词、每条助手 prompt 有「生成图片 / 再生成一张 / 让 Agent 修改」、可选图像模型/尺寸/质量；同样用户显式点「生成图片」后才调用图像模型并计费。全系图像、视频、提示词画廊、Skills/CLI 仍未迁入。
- **无限画布**：2.1.0 的画布节点/参考图继续编辑/画布助手迁到独立 `/canvas` 菜单，标题改为「无限画布」；GenBox/Klong 不再混在此页的入口。完整节点连线/插件/资产/音频等按 blueprint 继续。
- 蓝图文档 `docs/creative-suite-migration-blueprint.md`：M0 已完成，M1 本版开始。三套菜单分别路由、分别导航、分别视图；不共享一个页面，仅共享用户登录/钱包/任务/存储基础设施。

### Status — 尚未完成
- GenBox 的精准改图批注、扩图、版本对比、抠图、媒体库、视频等；Klong 的图像全套、视频、提示词画廊、Agent Skills；无限画布的全量画布/节点/插件/素材。以上均未标记完成，继续按 M2–M4 迁移。

### Verification — 2.2.0
- 真实浏览器（Edge）：顶部导航可见 `GenBox`、`Klong`、`无限画布`；`/user/#/genbox` 7 个模型、默认选 2 个，并排对比 → 2 个卡片 `is-done`、2 张图片 `naturalWidth>0`、0 error；`/user/#/klong` Agent 对话回复并给出 206 字提示词 → 点「生成图片」后 1 张图片且加载成功（`loaded=1`）；`/user/#/canvas` 标题为「无限画布」、7 个模型按钮；无 JS 异常、无控制台错误、无横向溢出。
- 初测发现 Klong 的等待条件会被"尺寸/质量"option 提前满足（页面尚未载入模型）；更正等待 `chatModel/imageModel` 值后完成全流程。属于验收脚本问题，不是页面缺陷。
- 部署：2026-12-26 04:02 CST `qingmeng-gpt:2.2.0`（`sha256:a9f2450f3179c1bd5d5aad5748b77b0e1d57c08a9640eec348e3cbd8101e6f6c`），`/version=2.2.0`、healthy；DB 快照 `/root/qingmeng_before_220.sql.gz`（84,089,295B）；备份 tag `qingmeng/qingmeng-gpt:2.2.0-pre-210-20261225-200222`。验收临时用户/会话/6 条计费记录已清理，`email_verification_required` 已恢复 true。

## [2.1.0] 2026-12-26 03:38

### Added — 画布 P1 + 对话创意助手
- 新页面 **画布与创意助手**：`/user/#/workshop/studio`（route name `workshop-studio`），创意工坊右上角新增「画布 · 助手」入口。页面不引入新前端依赖，直接复用现有网关：生图走 `/api/user/workshop/generate`，参考图继续编辑走 `/api/user/workshop/edit`（JSON + `image_url`）。
- 画布节点：输入提示词→选图像模型（保留供应商图标/价格）→生成节点；节点可拖动位置、单删、重试、重新生成，显示参考图、模型/尺寸/张数、生成中/失败状态和结果缩略图。点结果图「作为参考图」会带着该 URL 生成下一个编辑节点；节点、参考图关系、位置和对话存 `localStorage`（刷新后 running 的节点转为可重试的 error）；「新画布」清空节点与对话。
- 创意助手：`POST /api/user/workshop/assistant` 用现有 `LoggedCall` + 文本 `/v1/chat/completions` 调用（不是图像接口，不会自动生图/扣费）。系统提示要求返回 JSON `{reply,prompt}`；对话历史会带上上一轮提示词。前端展示气泡与提示词，「带入画布」/「直接生成」由用户显式点击；支持对话清空、文本模型选择、失败回滚输入与错误提示。
- 开源参考（按用户指定逐个看过）：[liwei9745/GenBox](https://github.com/liwei9745/GenBox)（GPL-3.0：同提示词多模型并排对比、精准改图批注/扩图/版本对比、提示词辅助、媒体库——下一轮工坊优先借鉴）、[yukkcat/klong-studio](https://github.com/yukkcat/klong-studio)（MIT：Vue3 + Python 多智能体工作台、全系图像/视频、提示词画廊一键带入 Agent 创作——下一轮对话绘画/视频借鉴）、[basketikun/infinite-canvas](https://github.com/basketikun/infinite-canvas)（MIT：无限画布 + 提示词节点 + 参考图编辑 + Agent 助手）。本版画布采用同构的最小交互：提示词节点→结果→作为参考继续编辑；助手只给提示词、用户确认后再生成。GenBox 为 GPL-3.0，不复制其代码，仅借鉴交互概念；其余为 MIT。

### Verification — 2.1.0
- Edge 实测：`/user/#/workshop/studio` 正常加载（7 个图像模型、2 个对话模型，无 JS 异常/横向溢出）；输入提示词生成 → 节点 `is-done`、1 张结果图、`img_ready=true`；点击「作为参考图」→ 下一节点带 `ref=true` 调 JSON image_url 编辑并 `is-done`、1 张结果图；创意助手真实调用文本模型返回 `reply` + 414 字符 `prompt`，点「带入画布」后 textarea 自动填入 414 字符。两次验收后临时用户/会话/4 条计费记录已清理，`email_verification_required` 已恢复 true。
- 单元测试：`tests/test_user_workshop.py` 6 passed（新增 assistant JSON/纯文本降级 2 条）；`npx tsc --noEmit`、`npm run build` 通过（新增 `WorkshopStudioView-*.js`）。
- 部署：2026-12-26 03:40 CST `qingmeng-gpt:2.1.0`（`sha256:9b6addeb9a9b997a2359d30c8db583a23a59c8b305fc35ba16880882c9e3c937`），`/version=2.1.0`、healthy；DB 快照 `/root/qingmeng_before_210.sql.gz`（84,105,067B）；备份 tag `qingmeng/qingmeng-gpt:2.1.0-pre-210-20261225-194037`。

## [2.0.4] 2026-12-26 02:55

### Added — 创意工坊扩充至 2500+ 且封面全部本地可显示
- 重建 `portal_workshop_items`：从 `yukkcat/image-prompts` 聚合源（7 个来源，1747 条）与 `jau123/nanobanana-trending-prompts`（1446 条）合并，按 normalized prompt 去重、逐张 HTTP 下载并校验为图片后，将 **2536 条**有效作品写入并替换旧的 276 条（旧坏图/重复/仅占位项一并删除）。
- 所有 2536 个封面下载到持久目录 `/data/workshop_covers/<sha256[:32]>.<jpg|png|webp|gif>`，封面 URL 统一改用站内 `GET /api/user/workshop/covers/{name}`（cookie 鉴权 + `^[a-f0-9]{32}\.(jpg|jpeg|png|webp|gif)$` 文件名白名单 + `Cache-Control`），**0 条外链封面**；不写入 image_index / 用户画廊索引，避免 2536 条样图污染生成结果。
- 旧 `images/...` 的 57 条图与旧隐藏 207 条并不保留：统一从新聚合源重建，来源/作者/标签/提示词/参考图/credit 链接都随条目保存（nbtp 额外保存 rank/likes/source_url 元数据在 params）。

### Changed — 加载性能与模型供应商图标时序
- `WorkshopView` 新增每页 24 条 + 「加载更多」，筛选变化自动归 24 条，避免 2500+ 卡片一次性渲染；卡片 `<img loading=lazy>` 保留，加载报错仍走 `@error` 占位。
- 模型供应商图标改为 `/api/user/pricing` 与 `/api/user/workshop/items` 同批 `Promise.all` 获取后再渲染卡片，不再先显示空头像/首字母再补图标；`WorkshopCreateView` 的 7 个模型按钮继续用同一 `vendor_icon`（模型→供应商→本地图标）。
- 修正模型广场“模型图标”未与供应商同步：原先卡片左上角、表格行与详情弹窗的大图标仍由 `iconFor(kind)` 按模型类型画通用图标（对话=sparkles / 图片=image / 视频=video）；现三处全部改为 `ProviderIcon(:icon="item.vendor_icon")`，显示供应商管理中为模型所属供应商配置的图标（当前启用9个模型→OpenAI 供应商图标）。供应商筛选、供应商行的小图标保持一致。
- Edge 实测（2.0.4 最终）：页面 `2536` 条，首屏渲染 24 卡、20 个本地封面已加载、24 个 `.up-wshopcard__model` 供应商图标；点「加载更多」变 48 卡；详情 1202 字符提示词 → 创作页自动预填 1202 字符、7 个模型按钮 + 7 个供应商图标；模型广场9张卡片、卡片左上/供应商行/详情/表格均显示 OpenAI 供应商图标（naturalWidth=256），无 JS 异常、无横向溢出。

### Verification — 2.0.4
- 本地化导入日志：`candidates_deduped` 2818 → `valid_localized` **2536**（15.4s）→ `replaced_old 276 inserted 2536`；`/data/workshop_covers` 文件数 2536。导入前备份 DB `/root/qingmeng_before_workshop2500.sql.gz`（82,697,780B）。
- `tests`：`npx tsc --noEmit`、`npm run build` 双入口通过；本版新增分页/图标时序/封面路由由实际浏览器与线上封面请求验证；此前全量 `pytest -q` 1268 passed/1 skipped，极验修复用例 5 passed。
- 2026-12-26 03:05 CST 最终部署 `qingmeng/qingmeng-gpt:2.0.4` = `sha256:d9872fb9502f1bead76451ea2c8a8e2063e2d5990df000e742e2016c2c841031`；`/version=2.0.4`、healthy、ERROR/Traceback=0；备份 tag `2.0.3-pre-204-20261225-190547`，DB 快照 `/root/qingmeng_before_204.sql.gz`（84,147,836B）；已恢复 `email_verification_required=true`、邀请关闭，临时验收用户/会话/审计已清理。

## [2.0.3] 2026-12-26 02:37

### Fixed — 极验验证成功后登录仍报「请先完成行为验证」
- 根因：当前极验4配置的二次校验接口对成功票据返回 `{"status":"success","result":"success","reason":"bypass status"}`（极验主动放行）；`_verify_geetest4` 按文档字面把 `reason == "bypass status"` 一律判失败。浏览器侧已通过、payload 已提交，后端仍抛 `captcha_failed`，`LoginView` 的 catch 又调用 `reset()`，于是用户反复验证也无法登录。
- 修复：`status=success` 且 `result=success` 即按服务端验证通过；`reason=bypass status` 记 warning `geetest4_bypass_allowed`（业务风险策略由站方决定，不再误拒绝登录）。`fail` / `error` / 参数不完整仍拒绝。新增该分支的回归测试（`tests/test_behavior_verification.py` 5 passed）。若要在极验控制台强制人机挑战（不接受主动放行），需在极验后台关闭 bypass/测试状态，不影响此代码。

### Changed — 极验 4 `bind` 模式绑定登录 / 注册按钮
- 按官方流程（[快捷集成指南](https://docs.geetest.com/gt4/quick_integration_guide) / [Web API showCaptcha](https://docs.geetest.com/gt4/apirefer/api/web)）实现：`product=bind` 时点击「登录」「注册」「发送邮箱验证码」先校验表单，再调用 `captchaObj.showCaptcha()`；`onSuccess` 后 `getValidate()` 取 `lot_number` / `captcha_output` / `pass_token` / `gen_time`，触发 `solved` 自动继续刚才的业务请求。未通过前不先发登录/注册请求。
- `LoginView.vue` / `RegisterView.vue` 接入 `@solved` 与待执行业务（`captchaPending` / `captchaPendingAction`），并传 `hide-trigger` 隐藏登录注册页里多余的独立「点击完成安全验证」按钮；`float` / `popup` 原模式保持不变。失败后仍 `reset()`，路由离开仍 `destroy()`。
- 已通过管理员接口将线上「行为验证」方式切为 **bind（按钮触发）**，公开 `/api/user/auth/config` 确认 `provider=geetest4, mode=bind`；后台设置页的「验证方式（product）」仍可随时切回 float / popup。

### Verification — 2.0.3
- 2026-12-26 02:41 CST 部署 `qingmeng/qingmeng-gpt:2.0.3`（`sha256:9bedd022f324b3a26189f3e93a0fddb014e71fb0c1fec962a091f506d19af69d`），`/version=2.0.3`、healthy；备份 `2.0.2-pre-203-20261225-184108`，DB 快照 `/root/qingmeng_before_203.sql.gz`（82,758,811B）。
- 线上 `behavior_verification_service.verify("login", payload)` 在 GeeTest 返回 `status=success/result=success/reason=bypass status` 时 **不再抛错**，并在日志输出 `geetest4_bypass_allowed`；再用假票据直接请求 `/api/user/auth/login`（不存在的账号）得到 **401 邮箱或密码错误**（修复前是 400 captcha_failed），证明极验门已放行且进入账号密码校验。

## [2.0.2] 2026-12-26 02:18

### Fixed — 创意工坊图片编辑缺少参考图上传
- Prompt Library 的 301 条中有 155 条 `image_mode=edit`；2.0.1 导入工坊时只存了提示词和样图，`image_mode` 未带入，导致用户看到图片编辑作品却无法上传参考图。现在 `workshop_item.params_json.image_mode` 随 Prompt Library 导入保存，并在 API 的 `WorkshopItem.image_mode` 暴露；管理端「创意工坊」表单新增「创作模式：图片生成 / 图片编辑」。
- 新增 `POST /api/user/workshop/edit`：复用 `api.image_inputs.parse_image_edit_request`（multipart 或 image_url）和现有 `openai_v1_image_edit.handle`，支持 `image`/`images` 多图与可选 `mask`；cookie 鉴权、CSRF、内容审核、用户钱包 preflight 与成功计费全部走现有 `LoggedCall`，不新增另一套图像引擎。
- `/workshop/create?from=<id>`：图片编辑作品显示必填「参考图」上传区，支持最多 4 张、JPG/PNG/WebP/GIF、单张 ≤50MB，带本地预览与移除；未上传时禁用「生成」并给出原因。提交走 FormData → `/api/user/workshop/edit`，不转成 base64 JSON。图片生成作品保持原流程。
- 工坊卡片/详情类型徽标区分「图片编辑 / 图片生成」，详情对编辑项显示「需要上传参考图」；管理员可选择新作品是生成还是编辑模式。
- 新增 `UserWorkshopService.backfill_prompt_modes()`：一次性把现有工坊条目的 `image_mode` 从 Prompt Library 回填到 `params_json`，不回写或覆盖原提示词快照。

### Fixed — 封面 404、模型图标与降级
- 2026-12-26 检查发现 Prompt Library 的旧 `glidea.github.io` 样图大量失效（192/264 中仅 57 个可取；135 个 404，另有 72 条是用户之后导入的失效项）。从 `glidea/banana-prompt-quicker` 浅克隆的 `images/` 按原文件名匹配并复制 47 张去重图片（57 条作品）到站内 `save_image_bytes` 图像存储，`cover_url` 改为 `/images/...` 本地链接；其余 207 条无图的记录改为 `hidden`，原 URL 保留在 `params.source_cover_url`，admin 补图后可手工重新上架，用户端不再出现坏图。回填后用户端 `published` 57 条（33 edit / 24 generate），全部 cover 本地化。
- 工坊卡片/详情新增模型供应商图标：`WorkshopView` 读取 `/api/user/pricing` 的 `vendor_icon`/`vendor`，按模型的供应商映射显示与模型广场一致的 `ProviderIcon`；`WorkshopCreateView` 的 7 个图像模型按钮也显示同一供应商图标（模型→供应商→本地图标，而不是自造模型图标）。模型没有价格映射时退回本地首字母 badge。
- 所有工坊样图 `<img>` 加 `@error` 本地降级：加载失败时立刻切换占位块，不再露出浏览器破图图标；为后续管理员换源或新增作品兜底。

### Verification — 2.0.2
- 全量 `pytest -q`：**1268 passed, 1 skipped**（166.69s）；`tsc --noEmit` 与双入口 `npm run build` 通过。新增编辑模式导入/回填测试与 2.0.2 上传接口、图片模式 UI、供应商图标映射。
- 2026-12-26 02:28 CST 部署 `qingmeng/qingmeng-gpt:2.0.2`（`sha256:84c5e907713915b64a99d6db5906b01e533a5b5cc8fe84204abac23499630f51`），`/version=2.0.2`、healthy；备份 `2.0.1-pre-202-20261225-182835`，DB 快照 `/root/qingmeng_before_202.sql.gz`（83,007,185B）。
- 线上冒烟（临时用户）：`GET /api/user/workshop/items` 57 条且 57 个封面均为站内 URL，`image_mode` 33 edit /24 generate；取 edit 条目详情后 multipart 上传 36,806B 参考图 + 提示词 → `POST /api/user/workshop/edit` 200，23.5s 返回 1 张结果图；`/api/user/billing/usage` 出现 `gpt-image-2 /v1/images/edits` 记录（duration_ms 23458）。随后恢复 `email_verification_required=true` 并清理临时用户/会话/账单/审计各 1 条（保留 57 条已修作品）。

## [2.0.1] 2026-12-26 01:43

### Fixed — 供应商图标显示错误
- 图标生成器误把缺少 `width` 的 Iconify logo 当作 24 宽，生成了 `24×260` 等被压扁的 `viewBox`，页面上显示成一根竖条 / 字母 I 形。改用 Iconify 所属图标集的默认画布（logos 为 256，simple-icons 为 24）后重新生成全部 35 个本地 SVG（OpenAI `256×260`、DeepSeek `256×189`）。新增 viewBox 宽高比回归测试，防止 24×260 类压扁问题复发。

### Added — 创意工坊 P0（薄展示层，复用现有提示词库与图像网关）
- 新数据表 `portal_workshop_items`：快照保存标题、类型（image/video）、完整提示词、说明、样图、参考图 URL、标签、作者、推荐模型、尺寸/参数、来源链接、状态（draft/published/hidden）、排序与时间；`prompt_item_id`/`prompt_revision` 引用 Prompt Library，但不依赖源站持续可用。
- 用户端顶部导航新增「创意工坊」，新增 `/workshop` 作品墙：搜索作品/提示词/作者/标签，按图片/视频和标签筛选，样图卡片；详情弹窗展示完整提示词、模型、来源，带「复制提示词」「开始创作」。空态/错误/重试态齐全。
- 新增 `/workshop/create?from=<id>` 极简创作页：自动预填作品提示词、模型与张数，可选尺寸/质量；复用现有 OpenAI 兼容图像生成 handler，新增 cookie 身份、owner 绑定的 `POST /api/user/workshop/generate`（仍走内容审核、用户钱包 preflight 与成功计费），不是另一套余额；视频 CTA 暂不开启（等视频链路实测）。
- 管理端「用户中心 → 创意工坊」：列表、统计、新增/编辑/删除、草稿/发布/下架、排序、标签/样图/模型/来源配置；可从现有 Prompt Library 一键导入带预览图的条目（限 12，自动跳过已导入）。用户端首次访问且表中无作品时自动初始化 12 条预览作品。
- 新增管理接口：`GET/POST /api/admin/workshop/items`、`PUT/DELETE /api/admin/workshop/items/{id}`、`POST /api/admin/workshop/import-prompts`；用户接口：`GET /api/user/workshop/items`、`GET /api/user/workshop/items/{id}`、`POST /api/user/workshop/generate`。全部按 P0「管理员策展 → 复制 / 一键创作」路线，未引入 ComfyUI/LibreChat 或任何新工作流引擎。

### Verification & release — 2.0.1
- 全量 `pytest -q`：**1267 passed, 1 skipped**（195.02s，含 1.2.x→2.0.1 改名前的同一份代码）；`tsc --noEmit` 与双入口 `npm run build` 通过。新增 `tests/test_user_workshop.py`（CRUD、草稿/发布/删除、导入去重、首次访问 seed）与供应商图标宽高比回归断言。
- 线上部署（2026-12-26 02:04 CST）：镜像 `qingmeng/qingmeng-gpt:2.0.1` = `sha256:7ae9f40ccb8148bfcfa5d3b3487fea466ffa2220062a1386837fd12b11f16a22`；`/version=2.0.1`、healthy、ERROR/Traceback=0；旧镜像备份 `2.0.1-pre-numberfix-20261225-180443`，DB 快照 `/root/qingmeng_before_201.sql.gz`（82,951,867B）；旧 2.0.0 镜像补 `qingmeng/qingmeng-gpt:2.0.0` 别名。
- 线上烟测：临时注册用户 → 首次 `/api/user/workshop/items` 200 自动 seed **12** 条 Prompt Library 预览作品 → 详情 200 → `POST /api/user/workshop/generate`（`gpt-image-2` 价格 0，22.9s）返回 1 张图 URL，`/api/user/billing/usage` 出现 1 条 `gpt-image-2` 记录（duration_ms 22865）。随后恢复账号设置、清理临时用户/会话/账单/审计。Edge 验收：工坊 12 卡片、详情提示词 359 字符、创作页预填并加载 7 个图像模型；模型广场 9 个图标 naturalWidth 256，OpenAI 256×260 / DeepSeek 256×189，无 JS 异常、无横向溢出。
- GitHub 同步：上游 main 原停在 1.9.86；已将 1.9.87–2.0.1 的累计工作提交为 `7493dae` 并推送 main，同时创建并推送 tag `v2.0.1`（history 仍保留 origin 的 1.9.54–1.9.86）。推送到 main 与 tag 触发的 **Build and Publish Image** GitHub Actions 均成功，`ghcr.io/3121871622/chatgpt2api:2.0.1` 与 `:latest` 已用 `docker manifest inspect` 验证可匿名拉取（linux/amd64）。`.github/workflows/docker-publish.yml` 现在 `push main` / `v*` tag / 手动都会构建推送 GHCR，并写入 OCI labels；每次 main 更新都会用该次 `VERSION` 重建同名镜像。

## [2.0.0] 2026-12-25 23:56

### Changed — 用户端整体布局重做（new-api 风格）
- 用户端壳层从左侧固定栏改为 **new-api 风格顶部导航**：品牌、主导航（概览/模型广场/API 密钥/调用日志/钱包/套餐/邀请新人/监控/审计日志/个人资料）、余额、主题、账号菜单；窄屏切换为移动抽屉导航。顶部导航、内容容器（1320px）和页脚统一重新排版。
- 模型广场继续按 new-api 的「左筛选 + 右内容 + 卡片/表格」结构呈现，同时接入供应商本地图标与 24h 成功率；筛选栏的供应商选项只从在售模型生成，**没有模型的供应商不会显示给用户**。

### Added — 邀请新人（用户端 + 管理端）
- 新数据表：`portal_user_referral_codes`（每个用户懒生成 8 位邀请码）、`portal_user_referrals`（邀请关系、奖励快照、状态、时间）。
- 注册接口支持 `invite_code`；邀请码无效/邀请人不可用会 400，注册成功后按设置给邀请人和被邀请人发放余额奖励（ledger 类型 `referral`，幂等键防止重复发放）；同一被邀请人只会登记一次。
- 用户端新增「邀请新人」页面（顶部导航 + 移动菜单可达）：邀请码/邀请链接复制、邀请人/新人奖励展示、已邀请/已发放/待发放/累计奖励统计、邀请记录（被邀请人邮箱脱敏）。
- 管理端「用户中心 → 用户端设置」新增：启用邀请新人开关、邀请人奖励（元）、被邀请人奖励（元）；修改立即生效，历史记录金额不快照重算。管理端新增「用户中心 → 邀请管理」标签，展示邀请人/被邀请人、邀请码、状态、奖励、时间并支持搜索。
- 注册页支持 URL `?ref=<邀请码>` 自动预填邀请码；开启邀请活动时显示可选邀请码输入框，展示新用户奖励金额。

### Added — 用户端调用日志耗时 / 详细结果
- `/api/user/billing/usage` 对每条记录批量关联 `call_records`，补充：`duration_ms`、`outcome/outcome_label`、`result_text`、`status_code`、`error_code`、图片请求/成功/失败数量、attempt/switch 数量、开始/结束时间、预览图 URL。
- 用户端「调用与账单 → 调用明细」新增「耗时」「计费」「详细结果」列：显示结果徽标、可读结果摘要，可展开查看 HTTP、耗时、尝试/切换、图片数量、错误码、起止时间、Call ID 与结果图链接；不暴露账号/密钥/上游原始错误。

### Added — 模型供应商管理与本地图标
- 新数据表 `portal_model_vendors`，默认预置 30+ 常见供应商（OpenAI、Anthropic、Google、DeepSeek、DeepSeek Harness、xAI、Meta、Mistral、通义千问、Moonshot/Kimi、MiniMax、百度、字节、腾讯、智谱、Cohere、Perplexity、Groq、Together、Fireworks、OpenRouter、Azure、AWS Bedrock、NVIDIA、Stability、Midjourney、Hugging Face、Ollama、DeepInfra、Cloudflare、Jina、ModelScope、Replicate 等）。
- 管理端「用户中心 → 模型供应商」可新增/编辑/删除供应商，设置名称、品牌色、排序、描述、启用状态并从本地图库选择图标；展示模型数量和模型列表，有模型时不允许删除；改名自动同步模型资料里的供应商值。模型资料编辑器的供应商从自由文本改为供应商下拉选择并预览图标。
- 新增 35 个**本地化 SVG 供应商图标**（打包进 user/ admin 资源，无外链）；`/api/user/pricing` 为每个模型返回 `vendor_icon`/`vendor_color`，模型广场卡片、表格、详情、供应商筛选项显示图标；无匹配图标时使用本地首字母兜底。
- 修复 `normalizePortalSettings` 丢失 checkin/invite 字段的问题，管理端设置回显正确。

### Verification
- 新增测试：`tests/test_user_referral.py`（邀请注册/双方奖励/幂等/管理端概览）、`tests/test_user_call_detail.py`（耗时与安全结果投影）、`tests/test_model_vendors.py`（种子图标/模型计数/改名同步/删除保护）。
- 修复调用日志详情关联：用户计费行的短 `call_id` 实际在 `call_records.payload.detail.call_id`（`call_records.id` 是更长的记录 UUID）；增强查询同时按两者匹配，线上复测后 `duration_ms`/`outcome`/`result_text` 正常返回。
- 修复用户端调用日志页面渲染报错（`Cannot read properties of undefined (reading 'duration_ms')`）：展开明细行原先写在 `v-for` 的 `<tr>` 之外，`item` 不在作用域；改为用 `<template v-for>` 包裹主行和展开行。
- 最终全量 `pytest -q`（含两处 hotfix 后重跑）：**1263 passed, 1 skipped**（122.61s）；`npx tsc --noEmit`、`npm run build` 双入口通过（见上线记录）。
- 上线：2026-12-26 00:00 CST 首发 **2.0.0**（旧 1.9.99 备份 tag `1.9.99-pre-120-20261225-160052`，DB 快照 `/root/qingmeng_before_120.sql.gz` 83,094,315B）；随后 00:15 / 00:19 两次 hotfix 修正调用日志 JS 作用域与 `call_records` 关联并同步新前端 bundle。**最终运行镜像 `qingmeng/qingmeng-gpt:2.0.0`（原 tag 1.2.0）= `sha256:af5dda5638dc7c595fba7d8382042dbab90f5c5b5cf66a6d5c87ff60c22f2dd8`**；备份 tag `1.2.0-pre-hotfix-20261225-161936`（历史命名保留）；DB 快照 `/root/qingmeng_before_120hotfix.sql.gz`（82,988,723B）；`/version=2.0.0`（当时镜像原值 1.2.0）、healthy、近 1h ERROR/Traceback=0。
  线上烟测：临时开启邀请（邀请人 120 分 / 新人 80 分，临时关闭邮箱验证以注册测试账号）后，新账号用邀请码注册 200，邀请中心 `invited_count=1/rewarded_count=1/total_reward_cents=120`，邀请人余额 0→120、新人 80；随后设置恢复原值（邀请关闭、奖励 0、邮箱验证恢复 true），两个临时账号与邀请/流水/审计/遗留 Key 全部清理。模型广场 9 个模型 `vendor_icon` 9/9（OpenAI/DeepSeek Harness），管理端 42 个供应商、有模型 2 个；浏览器实测调用日志页（`UsageView-mPFsY0W0.js`）1 条记录显示耗时 3.7s、结果「成功 · 文本响应完成」、无 JS 异常 / console error，展开详情 1 行；模型广场卡片 9 个、供应商图标 9 个、无横向溢出。

## [1.9.99] 2026-12-25 22:24

### Changed — 模型广场对齐 new-api 形态
- 参考 new-api「模型广场」结构（左侧筛选栏 + 工具栏 + 卡片/表格 + 模型详情），模型 plaza 重新布局：
  - 左侧筛选：分组、模型类型、**模型供应商**、计费方式、模型标签、端点类型；每项展示数量并可一键重置。供应商来自既有 `vendor` 资料，表格列/筛选名称统一为「模型供应商」。
  - 顶部「本站当前已启用模型，共 N 个」+ 搜索（模型名/供应商/标签/端点）、排序（新增成功率从高到低）、卡片/表格切换。
  - 卡片新增**调用成功率（近 24 小时）+ 24 根成功率色条**；表格新增「成功率」列；模型详情新增「概览 / 性能 / API」三标签页，性能页展示成功率、文本提示占比和 24 小时条形。
  - 成功率口径与用户监控一致：`(success + text_review) / 全部调用`；只展示比率，不展示调用次数。
- `/api/user/pricing` 为每个模型合并 `health: { success_rate, text_review_pct, state, status_label, history[24] }`，统计来自全平台 24 小时调用，按模型聚合只暴露比率。

### Changed — 用户端监控只保留全平台成功率
- `/api/user/monitor` 去掉 `summary` 与 `personal`（含个人调用次数等数据），只返回全平台 `public`（overall / 24 小时 history / models health）。
- 用户端监控页删掉个人用量卡片、个人每日调用条形、个人模型消费和最近调用，只保留 GPT 状态页风格的全平台成功率与模型健康；页面说明「仅展示比率，不显示调用次数」。

### Verification
- 更新用户监控测试（含文本提示成功率、无计数、无 summary/personal）；此前 1.9.98 的 `/v1/models` 用户过滤、管理员 Key 独立和下架模型测试继续保留。
- 全量 `pytest -q`：**1260 passed, 1 skipped**（118.95s）；`npx tsc --noEmit`、`npm run build` 双入口通过（见上线记录）。
- 上线：2026-12-25 22:28 CST，`qingmeng/qingmeng-gpt:1.9.99`（image `sha256:7246b537f2d01e57173e2ab71c8e52f047e4d58da46da01411d0c9191abf6729`），旧镜像备份 tag `1.9.98-pre-199-20261225-142822`，DB 快照 `/root/qingmeng_before_199.sql.gz`（83,262,604B）；`/version=1.9.99`、healthy、上线后 10 分钟 ERROR/Traceback=0。
  线上烟测：`/api/user/pricing` 9 个在售模型每个都有 `health`（success_rate/text_review_pct/state/status_label/history[24]），无 calls 等计数字段；9 个 model 的 `vendor` 均有值（8 个 OpenAI + auto 的 DeepSeek Harness），且与 `/api/user/monitor?window=24h` 的同模型成功率一致（9/9）。监控响应顶层只有 generated_at/generated_at_label/window/window_label/public，无 summary/personal，`public.overall` 只有 `success_rate=98.8, text_review_pct=4.4, state, status_label`。临时用户已清理。

## [1.9.98] 2026-12-25 22:11

### Changed — 模型广场名称、复制与用户侧模型列表
- 用户端模型广场的名称改为直接显示模型 ID（与号池系统模型名一致）：卡片标题、表格和详情标题不再用 `display_name` 代替 `model`；排序也按模型 ID。模型卡片/表格/详情旁新增复制图标按钮，复制原始模型名称。
- `/v1/models` 对 owner-bound 用户 Key 只返回分组可见 + 价格已上架 + 该 Key `model_limits` 允许的模型（因此下架 `auto` 后，用户列表只隐藏被下架模型，不再误导客户端继续请求它）；**管理员 Key 与无 owner 旧 user Key 仍返回完整目录，不受用户侧上/下架与模型限制影响**。
- 复核并测试：owner-bound 用户调用被下架的模型仍会被拒绝；**管理员 Key / 旧无 owner Key 的 preflight 跳过所有用户侧价格与额度检查，仍可调用下架模型**；用户侧的下架操作不修改管理员 Key、渠道或其它管理操作。

### Changed — 用户端监控（GPT 状态页风格）
- `/api/user/monitor` 的 `public` 区块重做：**不再返回 `calls/success/failed/limited/text_review` 等调用数量**（避免暴露总调用），只返回 `success_rate`、`text_review_pct`、状态、以及 24 小时汇总和分模型 hourly 成功率；不再返回旧 health_pct 的“不含文本”口径。
- 新健康口径：`success_rate = (success + text_review) / calls`，**文本提示也计入可用结果**；限流/失败计入分母。24 小时条形按小时汇总全系统成功率。
- 用户端监控页改为状态页样式：顶部大号系统状态 + 成功率、24 根状态色条（正常 ≥99 / 波动 95–99 / 异常 <95 / 无数据）、模型健康列表；不再展示全站调用数/成功数/异常数。个人用量区保留，并把“已计费调用”文案改为“个人调用”（免费调用现在也有记录）。
- 公开 `/status` 仍沿用既有口径不变；本次只调整登录后的用户端监控。

### Verification
- 新增用户监控测试（文本提示计入成功率、public 不含调用计数字段、24 小时历史）以及 `/v1/models` 用户过滤/管理员全量目录/管理员下架模型仍可 preflight 测试。
- 全量 `pytest -q`：**1260 passed, 1 skipped**（112.70s）；`npx tsc --noEmit`、`npm run build` 双入口通过（见上线记录）。
- 上线：2026-12-25 22:15 CST，`qingmeng/qingmeng-gpt:1.9.98`（image `sha256:c4d31717919c8bd7f5498e09205fdd44627a798a0156069b7a28354d238e82b0`），旧镜像备份 tag `1.9.97-pre-198-20261225-141529`，DB 快照 `/root/qingmeng_before_198.sql.gz`（82,789,268B）；`/version=1.9.98`、healthy、上线后 10 分钟 ERROR/Traceback=0。
  线上烟测：临时下架 `auto` 后，owner 用户 `/api/user/pricing` 8 个模型且 `/v1/models` 8 个（无 auto），admin key `/v1/models` 仍 11 个（含 auto）；owner 用户调用 `gpt-6` 仍 200，admin key 调用已下架 `auto` 仍 200；验证后 `auto` 已恢复上架。`/api/user/monitor?window=15m` 返回 `overall={success_rate:100.0,text_review_pct:30.1,state,status_label}`、`history` 24 条、`models` 无计数；临时用户/会话/Key/调用记录/审计/额度用量已清理（0）。

## [1.9.97] 2026-12-25 21:26

### Fixed — 用户端成功调用没有调用日志
- 根因：当前 11 个上架模型 `price_cents=0`（全部免费），`charge_call` 在 `amount<=0` 或命中免费活动时直接 `return None`，导致 `portal_user_billing_records` 为 0；管理端调用日志正常，但用户端「调用与账单」和监控看不到任何记录。
- 修复：owner API Key 的**成功**调用在免费模型、免费活动、免费倍率/折扣时，写入 `status=free`、`amount_cents=0` 的调用记录（保留模型/接口/用量/用量说明）；不扣钱包、不写 0 元资金流水。付费调用仍为 `charged` 并写 consume 流水；`calls_30d`、用户监控、最近调用随之可见。已回填当天 28 条历史成功用户调用（28 条 image，`status=free`，保留原 call_id）；另有 1 条成功记录对应无 owner 旧 Key，按既有规则不计费也不归属用户，未回填。
- 管理端日志、管理员/无 owner 旧 Key 的既有不计费语义不变。

### Added — 本轮对照 new-api 落地的 3 个功能
- **API Key 总额度**：新增 `portal_user_key_quota_usage` 累计已用表；创建/编辑密钥支持 `quota_cents`（元输入，0 = 不限）。每次成功扣费累计到该 Key；累计已扣费达到总额度后，`preflight_call` 拒绝后续调用（提示「该 API 密钥的总额度已用完」）；免费调用不消耗额度。用户端密钥列表显示「总额度：已用 / 上限」。
- **API Key IP 白名单**：创建/编辑密钥支持 `allowed_ips`（单个 IP 或 CIDR，逗号/换行分隔，最多 50 条，留空 = 不限）。API 请求进入 `require_identity` 时按当前客户端 IP 校验，不在白名单返回 403；启动/请求中间件绑定 `X-Forwarded-For`/client IP 到上下文，兼容既有管理端与用户端接口。非法 IP 格式保存时返回 400。
- **用户端审计日志**：新增 `GET /api/user/audit-logs`（只返回本人操作或目标为本人、最多 200 条）；用户端新增「审计日志」页面与侧栏入口，展示时间、操作、详情、IP。补充记录注册、登录（密码/2FA/Passkey）、退出、资料修改、Key 创建/更新/删除、二级密码、2FA、Passkey、会话注销等操作（原有密码修改/重置、兑换码、签到记录继续保留）。

### Verification
- 新增 `test_user_key_limits.py`（总额度阈值拒绝/免费不耗额度/IP 白名单允许与拒绝/API 字段校验）、`test_user_audit_logs.py`（注册/登录/Key 操作的审计可见）、免费价模型产生 0 元调用日志与钱包不动测试；更新免费活动旧断言。
- 全量 `pytest -q`：**1258 passed, 1 skipped**（117.70s）；`npx tsc --noEmit`、`npm run build` 双入口通过（见上线记录）。
- 上线：2026-12-25 21:30 CST，`qingmeng/qingmeng-gpt:1.9.97`（image `sha256:29fd28c73d719b2a52cb5de35c707a73c67f4769381287e0af804a610707347f`），旧镜像备份 tag `1.9.96-pre-197-20261225-132958`，DB 快照 `/root/qingmeng_before_197.sql.gz`（82,790,506B）；`/version=1.9.97`、healthy、上线后 10 分钟 ERROR/Traceback=0。线上烟测：临时用户登录→建 Key（quota 1500 / allowed_ips 203.0.113.1）→`/v1/models` 403→改白名单 `0.0.0.0/0` 后 200→`/v1/chat/completions` gpt-6 成功返回 OK→用户 `/api/user/billing/usage` 由 0 条变 1 条（gpt-6, free, amount 0）→`/api/user/audit-logs` 3 条（key_update/key_create/login）→删 Key；临时用户/会话/Key/审计/额度用量已清理（0）。DB 现存 28 条 free 记录（18:12–21:15 历史回填）。

## [1.9.96] 2026-12-25 21:00

### Added — 对标 new-api 的安全与用户增长能力
- **忘记密码（邮箱验证码）**：`POST /api/user/auth/reset-password` 请求验证码，`POST /api/user/auth/reset-password/confirm` 验证并设置新登录密码；新增 `password_reset` 验证码用途与专用邮件文案，10 分钟有效、60 秒冷却；未注册邮箱同样返回通用提示，不泄露账号是否存在；重置成功自动注销该用户全部登录会话。用户端 `/forgot` 从占位页升级为「邮箱 → 验证码 + 新密码 → 完成」三步流程。
- **修改登录密码**：已登录用户在「个人资料 → 密码与安全」新增「修改登录密码」弹窗，校验当前密码与新密码策略；保存后**保留当前会话，注销其他会话**；写入用户审计。新增 `POST /api/user/security/password`。
- **API Key 有效期**：创建与编辑密钥均可设置「有效期至」（`datetime-local`），后端接收 ISO 时间并拒绝过去时间，清空即恢复永不过期；密钥错误/到期时 `authenticate` 直接拒绝；列表继续显示到期时间。
- **每日签到领余额**：`GET/POST /api/user/checkin`，每天（北京时间）一次，按管理员设置的金额范围随机奖励并直接入余额；钱包流水新增 `checkin` 类型显示「每日签到」；用户概览新增签到卡片，已签到显示当日奖励。管理入口「用户系统 → 用户端与审计 → 用户端设置」新增「每日签到」开关与奖励上下限（元，默认关闭，默认 0.10–0.50 元）；配置校验下限 ≤ 上限且开启时大于 0。

### Verification
- 新增密码重置（含未知邮箱、短密码不消耗验证码、旧会话失效、旧密码失效、验证码单次使用）、修改登录密码（含其他会话注销）、API Key 有效期（创建/续期/清空/过去时间拒绝/到期后 authenticate 拒绝）、签到（每日一次/入账/流水/设置校验）测试；`npx tsc --noEmit` 通过，`npm run build` 双入口通过（见上线记录）。
- 全量 `pytest -q`：**1253 passed, 1 skipped**（119.72s）。
- 上线：2026-12-25 21:03 CST，`qingmeng/qingmeng-gpt:1.9.96`（image `sha256:dc238e5774c21946624963333c6c1dbe12a39a2a10225cce7d459b2ea2a11025`），旧镜像备份 tag `1.9.95-pre-196-20261225-130340`，DB 快照 `/root/qingmeng_before_196.sql.gz`（81,615,027B）；仅重建 app；`/version=1.9.96`、healthy、上线后 10 分钟 ERROR/Traceback=0。线上烟测：`/user/forgot` 200、未知邮箱重置 200 通用提示；临时用户签到接口 200（`enabled=false` 时 POST 400）；Key 创建返回未来 `expires_at`，清空/删除成功；修改密码 200 且当前会话保留、旧密码 401、新密码 200；临时用户/会话/密钥/审计已清理（0）；门户设置新字段可见（默认签到关闭、0.10–0.50 元）。

## [1.9.95] 2026-12-25 19:27

### Added — 渠道获取模型与模型详情补齐
- **渠道从上游获取模型**：新增 `POST /api/admin/channels/fetch-models` 与 `ModelChannelService.fetch_models`；按渠道协议调用上游模型列表接口（OpenAI 兼容 `/v1/models`、Gemini `/v1beta/models`、Anthropic `/v1/models`，其他协议尝试 `/models` 与 `/v1/models`），兼容 `data/models/items` 返回结构，支持编辑时自动读取已保存的加密 API Key，不返回密钥。渠道弹窗「模型绑定」增加「从上游获取模型」按钮：获取后与手填模型合并填充。
- **模型详情：请求参数 + 请求示例**：新增 `portal_model_profile_parameters` 表（不改既有表），`ModelProfileService.get_detail` 返回 `request_parameters`；后台「模型资料」弹窗新增「请求参数」多行编辑，保存/重置会同步参数表；用户端模型广场详情新增「请求参数」和「API 请求示例」区块（示例支持复制）。
- **默认示例兜底**：未配置请求示例/参数时，按模型类型（chat/image/video/embedding/audio）自动生成可复制的 cURL 示例和参数说明（如 messages、prompt、size、n、stream 等），后台仍可覆盖；端点显示自动补全，例如 `/v1/images/generations`。
- **模型上下架更直接**：模型价格页每行新增「立即上架 / 立即下架」按钮（已有保存定价时一键生效，对应 `enabled` 立即写入并同步模型广场与调用预检），状态筛选文案改为「已上架 / 已下架」；原勾选「上架」后保存的方式继续保留，未保存改动时提示先保存。

### Verification
- 新增渠道获取模型服务/API 测试；模型资料测试补充默认参数/示例与自定义参数；`npx tsc --noEmit` 通过，`npm run build` 双入口通过（见上线记录）。
- 全量 `pytest -q`：**1248 passed, 1 skipped**（114.22s）。
- 上线：2026-12-25 19:30 CST，`qingmeng/qingmeng-gpt:1.9.95`（image `sha256:c66e61a1104ee25a9f3d643962842348c76a0f503f5033e7e4183adf3cc9fb43`），旧镜像备份 tag `1.9.94-pre-195-20261225-113042`，DB 快照 `/root/qingmeng_before_195.sql.gz`（74,850,759B）；仅重建 app；`/version=1.9.95`、healthy。线上烟测：`POST /api/admin/channels/fetch-models` 对 `https://free.317ak.cc/v1` 返回 200/count 11（gpt-6、auto、gpt-image-2…）；`/api/admin/model-profiles/gpt-6` 默认返回 request_parameters 172字、request_example 242字、endpoint `/v1/chat/completions`；临时用户 `/api/user/pricing` 11条均带 request_parameters/request_example；临时用户/会话/账本/审计已清理（0）；上线后 10 分钟 ERROR/Traceback=0。

## [1.9.94] 2026-12-25 19:18

### Fixed — 用户系统侧栏下拉交互
- 「用户系统」下的「用户与安全 / 计费与定价 / 支付与通知 / 用户端与审计」现在**点击整行一级菜单即可展开/收起二级菜单**，不再需要点击右侧独立箭头；箭头并入同一按钮并随展开状态旋转，按钮带 `aria-expanded` / `aria-controls`。
- 折叠侧栏（图标栏）时点击一级菜单图标仍直接进入该分组首个子页，保持原行为；移动端展开下拉后可点二级菜单进入。
- `ModelProfileService.get_detail` 补充返回 `model` 字段（此前缺省时只有内置字面资料，接口类型与前端预期不一致）。
- 同步修正两处旧导航指引：渠道编辑弹窗、用户端设置面板里的「用户设置 →」更新为「用户系统 →」。

### Verification
- 全量 `pytest -q`：**1246 passed, 1 skipped**（120.35s）；`npx tsc --noEmit` 通过；`npm run build` 双入口通过（见下方上线记录）。
- 上线：2026-12-25 19:23 CST，`qingmeng/qingmeng-gpt:1.9.94`（image `sha256:b8bcfc17a9dac450515e08eb8e196fac1087e6138cbfa22150e063b861914c9b`），旧镜像备份 tag `1.9.93-pre-194-20261225-112356`，DB 快照 `/root/qingmeng_before_194.sql.gz`（75,001,253B）；仅重建 app，`/version=1.9.94`、healthy。

## [1.9.93] 2026-12-25 16:20

### Added — 模型广场与模型资料
- **模型广场升级**：用户端 `/pricing` 改名「模型广场」；新增 **分组价格预览**（`GET /api/user/pricing/groups` + `/api/user/pricing?group_id=...`，`pricing_for_group` 支持任意启用分组）；新增厂商筛选、排序（名称/价格升/降）、卡片/表格双视图、重置筛选；分组、类型（对话/图像/视频）、供应商、标签、搜索继续可用；模型卡片与详情显示 `channel_count`、免费/限时免费状态与原价。`/api/user/pricing` 只返回已上架且启用调用的模型，按 `sort_order`、显示名排序。
- **可编辑模型资料**：新增 `portal_model_profiles`、`ModelProfileService` 与 `GET/PUT/DELETE /api/admin/model-profiles/{model}`；可覆盖显示名称、供应商、简介、标签、端点类型、上下文/参考图、模型类型（chat/image/video/embedding/audio/other）、排序值与 **API 请求示例**（含 endpoint）。模型价格每行新增「模型资料」编辑弹窗（`ModelProfileEditorModal.vue`），保存后用户端模型广场详情立即读取最新资料。
- **模型上架/下架**：模型价格表的「启用」改为「上架」，`/api/user/pricing` 过滤下架模型，preflight 调用返回“模型已下架或暂不可用”，下架后 API 调用与模型广场都不再可用；重新勾选上架并保存恢复。模型资料弹窗中同时说明上架与定价分离。

### Added — 免费与临时免费活动
- 新增 `portal_model_promotions` / `ModelPromotionService` / `GET/POST/PUT/DELETE /api/admin/promotions`；支持 **单个模型（所有用户）** 或 **整分组模型（该分组用户）** 两种范围，支持 `enabled`、`starts_at`、`ends_at`（北京时间，留空=立即/长期），后台「免费活动」面板（用户设置 → 计费与定价）可创建、编辑、启停、删除；`list_all` 返回 `active` 实时状态。
- `pricing_for_user` / `pricing_for_group` 合并活动：`effective_price_cents=0`、`free_active=true`、`original_effective_price_cents`、`promotion_id/name/ends_at`；模型广场显示「限时免费」、活动名/截止时间/原价、顶部活动提示。
- 计费：`charge_call` 命中活动直接跳过扣费（0 元）；`preflight_call` 对免费（价格为 0、活动、倍率/特殊倍率/套餐折扣为 0）不要求钱包有余额，对下架/未定价模型拒绝调用。
- 说明：长期免费直接把模型单价设为 0；临时免费通过活动实现，到期自动恢复原价。

### Added — 渠道管理
- 新增 `portal_model_channels` / `ModelChannelService` / `GET/POST/PUT/DELETE /api/admin/channels`；后台主菜单新增「渠道管理」（`/channels`，`ChannelsView.vue` + `ChannelEditorModal.vue`）。
- 参考 media2api 的上游渠道模型：渠道名称、协议（OpenAI 兼容 / Gemini / Anthropic / FLUX / Seedream / 即梦 / 千问 / 豆包 / Grok / Ideogram / Recraft / 自定义）、能力（文本 / 绘画 / 视频）、上游地址、API Key（`seal_user_key` 加密、列表只返回掩码预览）、模型绑定、默认优先级、权重、并发上限、超时、启用状态、备注；支持搜索、状态筛选、统计卡片、增删改。
- 上游渠道记录用于配置管理，不替代现有网关执行链路；模型是否可调用/用户端是否展示仍由模型价格的上架与定价控制（页面中有说明）。

### Added — 用户端监控
- 新增 `GET /api/user/monitor?window=15m|1h|24h`（需登录）：复用公开模型健康聚合（overall、各模型调用/成功/失败/限流/健康度）+ 用户 `summary` + `monitor_data`（近 24 小时及 30 天调用/消费、近 14 天每日序列、按模型消费、最近 20 条已计费调用）；`UserBillingService.monitor_data` 新增。
- 用户端路由 `/monitor` 与侧栏「监控」入口；`MonitorView.vue` 展示平台健康、个人统计、14 天柱状趋势、模型健康、个人模型消费与最近调用，每 30 秒自动刷新，支持 15m/1h/24h 切换。

### Changed — 用户系统导航重建
- 后台导航新增「用户系统」分组：包含「用户管理」「用户与安全」「计费与定价」「支付与通知」「用户端与审计」「渠道管理」；四个设置分类为带下拉的一级菜单，二级菜单直接进入各设置页。
- 移除用户设置页内左侧二级导航，`UserSettings.vue` 只渲染当前分类内容；子菜单支持按叶子路由高亮、分组图标激活、自动展开和当前页标题显示，外层 `/user-settings` 仍兼容重定向到 `model-prices`。

### Verification
- 新增 `tests/test_user_model_management.py`（4：模型资料覆盖/重置、模型/整分组活动与免费预检、下架拦截+渠道 CRUD、分组预览+监控数据）、`tests/test_user_model_admin_api.py`（1：模型资料/活动/渠道管理接口）；现有 `tests/test_user_billing.py` 等回归通过。
- 全量 `pytest -q`：**1246 passed, 1 skipped**（112.58s）。`npx tsc --noEmit` 通过；`npm run build` 双入口通过（见下方上线记录）。
- 上线：2026-12-25 16:25 CST，`qingmeng/qingmeng-gpt:1.9.93`（image `sha256:ce0e9add9aa5ccc175a65c9fd5365ee583086d5c824cab779b22f5a8333bf81b`），旧镜像备份 tag `1.9.92-pre-193-20261225-082536`，DB 快照 `/root/qingmeng_before_193.sql.gz`（59,156,141B）；仅重建 app；`/version=1.9.93`、healthy，`/admin`、`/user`、`/status` 200。线上烟测：模型广场 11 条含 display_name/request_example/free_active/promotion_name/channel_count/sort_order 等；`pricing/groups` 1 个分组且按分组预览 11 条；monitor 200（public overall+8 个模型、个人 daily 14 天）；模型资料保存后 pricing 立即显示新名称/请求示例，随后重置成功；免费活动创建后 promotion_name 生效、删除成功；渠道创建返回掩码预览、列表不含明文 Key、删除成功；临时用户/会话/模型资料/活动/渠道/审计已清理（DB 残留 0），上线后 10 分钟 ERROR/Traceback=0。注：线上 11 个模型价格仍为 0（沿用上一轮现状，未改动）。

## [1.9.92] 2026-12-25 16:06

### Added — 用户设置重新整理
- **用户设置改为分组设置工作台**：`/user-settings/:section?` 内左侧二级导航分为「用户与认证 / 计费与定价 / 支付与通知 / 用户端与审计」四组，共 16 个设置页；外层侧栏保留「用户设置」可展开子菜单但只显示四个分组入口，点击后由内页导航切换具体页，支持移动端和粘性侧栏。去除界面中所有“模仿 new-api”文案。
- **计费与定价补充**：模型价格页新增搜索（模型名/备注）、计价单位筛选、定价状态筛选与结果计数；用户分组页新增搜索（名称/编码/模型）与启用状态筛选、结果计数；新增「用户专属倍率」「充值倍率」「兑换码」三个设置页，统一归入「计费与定价」。
- **用户与认证补充**：注册设置、行为验证、用户默认分组统一归组；「用户端与审计」下新增公告管理与审计日志页。

### Added — 兑换码 / 倍率 / 公告 / 审计
- **兑换码**：新增 `portal_redemption_codes` 与 `UserRedemptionService`；后台 `GET/POST /api/admin/redemptions`、`POST .../{id}/enabled`、`DELETE .../{id}` 支持批量生成（1–100 个）、备注、过期时间、启用/停用/删除；用户端钱包页新增「兑换码充值」，`POST /api/user/redemptions/redeem` 一次性到账并写入 `redemption` 钱包流水，已用/停用/过期/不存在均明确报错。
- **用户专属倍率**：新增 `portal_user_rate_overrides` 与 `GET/PUT/DELETE /api/admin/user-rate-overrides`；为单个用户设置覆盖分组倍率的专属倍率（0–10，0 为免费）。`pricing_for_user` 返回 `user_multiplier_bp/effective_multiplier_bp`，用户端价格页显示「用户专属倍率」与当前生效倍率；实际计费按专属倍率替换分组倍率、继续叠加分组特殊倍率与套餐折扣。
- **充值倍率（TopupGroupRatio）**：新增 `portal_user_group_topup_rates` 与 `GET/PUT/DELETE /api/admin/group-topup-rates`；按用户分组设置充值到账倍率（例如 0.95 → 100 元到账 95 元），在 `mark_recharge_order_paid` 的 topup 入账时应用并写入流水描述；未设置默认 1 倍，已支付订单不重算；后台「充值倍率」页逐组分输入保存/恢复 1 倍。
- **公告**：新增 `portal_announcements`、`UserAnnouncementService`、`GET/POST/PUT/DELETE /api/admin/announcements`；支持标题/正文、info/success/warning 样式、启用、置顶；用户端 `GET /api/user/announcements` 返回启用中的公告，概览页顶部显示公告卡片（可多条，保留换行）。
- **审计日志**：新增 `portal_audit_logs`、`UserAuditService` 与 `GET /api/admin/audit-logs`（query/action/limit）；记录兑换码、用户专属倍率、充值倍率、公告等写操作（含操作者、目标、摘要、IP、时间）及用户兑换入账；新增管理员写请求审计中间件，覆盖所有 `/api/admin/*` 的 POST/PUT/PATCH/DELETE 成功请求，设置页有只读日志表与筛选。

### Added — API key 限额与模型限制
- **用户端 API 密钥限制**：`UserKeyCreateRequest/UpdateRequest` 新增 `image_daily_limit`、`image_monthly_limit`、`model_limits`；用户端密钥列表/创建/编辑看到今日/本月图片用量与限额、模型白名单。模型白名单接入 `preflight_call`，不在白名单的模型返回 403；图片日/月限额沿用 `auth_service.reserve_image_quota` 的原子配额扣减。`AuthService` 的 key 记录新增 `model_limits` 持久化与公共视图。

### Added — 登录会话 / 2FA / Passkey
- **登录会话管理**：`GET /api/user/security/sessions` 列出当前用户未失效会话（当前设备标识、创建/最近活跃/到期时间）；`POST .../sessions/revoke-others` 退出其他会话；`POST .../sessions/{id}/revoke` 退出指定会话（当前会话请走退出登录）。个人资料页新增「登录会话」卡片。
- **TOTP 两步验证**：新增 `portal_user_two_factor` 与 `UserTwoFactorService`（stdlib 实现 RFC 6238，SHA-1、30 秒、6 位）；`GET/POST /api/user/security/two-factor*` 提供状态、setup（密钥+otpauth URI）、enable、disable（校验登录密码）。开启后 `/api/user/auth/login` 不直接建会话，返回 `requires_2fa + challenge_token`；`POST /api/user/auth/login/2fa` 校验动态码后建会话。登录页新增 6 位动态码步骤；个人资料页可设置/关闭并显示状态。
- **Passkey（WebAuthn）**：新增 `portal_user_passkeys`、`portal_user_passkey_challenges` 与纯标准库 `UserPasskeyService`（P-256 ES256 校验、CBOR 解析、challenge/origin/rpIdHash/signCount 校验）；`GET/POST/DELETE /api/user/security/passkeys*` 管理已绑定设备，`POST /api/user/auth/passkey/options` + `/verify` 无密码登录。个人资料页新增「通行密钥」卡片（添加/删除），登录页新增「使用通行密钥登录」按钮；`webauthn.ts` 负责浏览器 options 编码/credential 序列化。仅支持 ES256。

### Verification
- 新增/扩展测试：`tests/test_user_passkey.py`（1：本地模拟认证器注册+断言+防篡改）、`tests/test_user_growth.py`（2：公告生命周期/审计）、`tests/test_user_growth_api.py`（2：管理接口/用户端公告/兑换码 API）、`tests/test_user_billing.py`（用户专属倍率、分组充值倍率、兑换码、密钥模型限制）、`tests/test_user_security.py`（TOTP 登录挑战）；`tests/test_user_portal_auth.py` 更新密钥视图字段。全量 `pytest -q`：**1241 passed, 1 skipped**（110.98s）。
- `npx tsc --noEmit` 通过；`npm run build` admin→user 两遍构建通过。
- 上线：2026-12-25 16:07 CST，`qingmeng/qingmeng-gpt:1.9.92`（image `sha256:b33ff50bfbc0c8a0e4d8d803d63a236a350326755bbf398c46aa1729ad15bf06`），旧镜像备份 tag `1.9.91-pre-192-20261225-080724`，DB 快照 `/root/qingmeng_before_192.sql.gz`（50,892,345B）；仅重建 app，`/version=1.9.92`、healthy。线上验证：admin 新接口 200；临时用户登录、2FA setup→enable→密码登录 challenge→动态码通过→disable 全链路成功；会话列表 2 条→revoke-others revoked=1；passkey options 200 返回 rp_id=free.317ak.cc；用户专属倍率 0.5→pricing user_multiplier_bp/effective_multiplier_bp=5000→DELETE；公告创建→用户端可见→删除；兑换码创建→兑换 100 分到账→重复兑换 400→删除；audit-logs 含 7 类操作；临时用户、会话、2FA、passkey challenge、钱包账本及测试公告/兑换码/审计已清理（DB 残留 0），错误日志 0。注：线上当前注册规则已开启邮箱验证码、域名白名单 `qq.com`、禁止别名，临时烟测用户经容器内 service 创建并激活，未改动这些站点设置。

## [1.9.91] 2026-12-25 15:35

### Added — new-api 对照功能
- **充值面额与支付方式**：`epay_settings` 新增 `amount_options_cents`（默认 10/20/50/100/200/500 元），后台「支付配置」可编辑「快捷充值面额」；用户端新增 `GET /api/user/wallet/payment-options`，钱包页显示后台启用的支付宝/微信支付选项，选中后 `POST /api/user/wallet/topup {amount_cents, channel}` 生成对应渠道的易支付链接；最低金额/快捷面额双端校验。
- **用户端模型价格页重做**：卡片式模型广场 + 分类筛选（全部/对话/图像）+ 搜索；后端 `/api/user/pricing` 合并模型详情（`display_name/vendor/description/tags/endpoint_types/context_length/kind`）并返回 `group_multiplier_bp`、`special_multiplier_bp`、`effective_price_cents`；卡片可打开模型详情对话框，查看能力/兼容接口/计费公式与当前实际单价。
- **倍率直接数字输入**：用户分组价格倍率改为直接输入 `0.1`、`1`、`1.5` 等数字（后台存储仍为 bp，0.1 倍=1000bp），不再让运营填 10000/15000；展示同步数字倍率。
- **分组特殊倍率**：新增 `portal_user_group_special_rates` + `GET/PUT/DELETE /api/admin/group-special-rates`，按「用户分组 × 模型」配置叠加倍率（`base × 分组倍率 × 特殊倍率 × 套餐折扣`），用户端实际价与 `charge_call` 均应用；「用户设置 → 分组特殊倍率」管理页（标注这是按本站 token key 架构对齐 new-api GroupGroupRatio 的实现）。
- **二级密码（模仿 new-api 安全验证）**：新增 `portal_user_security` / `portal_user_security_tokens`、`UserSecurityService`、`/api/user/security/*`；用户可在个人资料设置/修改/关闭二级密码（PBKDF2，与登录密码不同），`/verify` 发放 5 分钟一次性 token；创建删除 API key、订阅套餐需 `X-Secondary-Token`，未验证返回 403 `secondary_password_required`（前端自动提示输入二级密码并重试）。连续输错 5 次锁 5 分钟。未设置的账号不受影响。
- **行为验证**：新增 `services/behavior_verification_service.py` + `/api/admin/verification-settings`，支持 **极验4**（`gcaptcha4.geetest.com/validate`，`HMAC-SHA256(captcha_key, lot_number)`）、**极验3**（`api.geetest.com/register.php` + `validate.php`）、**Cloudflare Turnstile**（siteverify）；后台选择服务商、验证方式（float/popup/bind）、填写密钥（只写不回显）与保护场景（注册/登录/发邮箱验证码），默认关闭。用户端 `CaptchaBox.vue` 集成到 Register/Login；`/api/user/auth/captcha/geetest3/challenge` 提供极验3 challenge；captcha 二次校验失败/上游异常均拒绝受保护动作。
- **注册设置 + 邮箱验证码注册**：`user_portal.json` 增加 `email_domain_restriction_enabled`、`email_domain_whitelist`、`email_alias_restriction_enabled`；后台新增「注册设置」页（注册开关、必须邮箱验证码、域名白名单、禁止别名、密码最短长度、会话有效期）。新增 `user_email_code_service.py` 与 `/api/user/auth/email-code`（6 位、10 分钟有效、60 秒冷却、一次使用）；`POST /api/user/auth/register` 接收 `email_code`，验证通过后直接 active 并写 `email_verified_at`。
- **用户设置改为侧栏下拉**：移除页内 `<select>`；`/user-settings/:section?` + `AppShell` 可折叠侧栏子菜单（模型价格/分组设置/分组特殊倍率/默认分组/套餐/邮箱/支付/行为验证/注册/通知/用户端），进入子菜单自动展开；保留原 `/user-settings` 兼容并重定向到 model-prices。
- 新增 `migration_20261220/newapi_parity_spec.md`：new-api 对照、GroupGroupRatio 语义与后续可借鉴项（兑换码、用户专属倍率、充值倍率、公告、会话/2FA/Passkey、key 限额等）。

### Verification
- 新增 `tests/test_user_security.py`（2）、`tests/test_behavior_verification.py`（4）、`tests/test_epay_amount_options.py`（2）、`tests/test_user_registration_email.py`（2）、`tests/test_user_billing.py` 增加分组特殊倍率（1）；全量 `pytest -q`：**1231 passed, 1 skipped**（109.70s）。
- `npx tsc --noEmit` 通过；`npm run build`（admin→user 两遍）通过。`GET /api/user/auth/config` 已含 `captcha`、域名/别名规则字段；`/api/admin/verification-settings` 只返回 `has_*`，不回显密钥。
- 上线：2026-12-25 15:38 CST，从 1.9.90 派生构建 `qingmeng/qingmeng-gpt:1.9.91`（image `sha256:fd14fa6f1c710deacd6a5706ade1b99d8de591ea155b2efe63270a8e63a90367`），旧 tag 备份 `1.9.90-pre-191-20261225-073825`，DB 快照 `/root/qingmeng_before_191.sql.gz`（49,549,807B）；仅重建 app。上线后 `/version=1.9.91`、healthy、`/admin` 200、`/user` 200、`/` 404；`/api/admin/payment-settings` 返回 amount_options_cents 默认面额、channels=alipay/wxpay；`/api/admin/verification-settings` 默认关闭且密钥未配置；模型价格接口 11 条、当前 price_cents=0（后台 at 14:49 保存过，保持用户设置未回改）；临时用户线上验证：注册成功、`/api/user/pricing` 11 条含 display_name/vendor/description/tags/effective_price_cents、`/api/user/wallet/payment-options` 返回支付宝/微信与面额、二级密码设置及 verify token 成功；烟测用户/会话/邮箱码已清理。部署后 `/api/system/load` tracked=ready=9809、inflight6、breaker 无，ERROR/Traceback=0。

## [1.9.90] 2026-12-25 14:45

### Added — 用户设置页、用户详情与通知开关
- 后台新增独立菜单「用户设置」（`/user-settings`，`views/user-settings/UserSettings.vue`）：顶部用**下拉菜单**切换设置类别，统一管理「模型价格 / 分组设置 / 用户默认分组 / 套餐设置 / 邮箱配置 / 支付配置 / 通知配置 / 用户端设置」。复用 `views/user-center` 现有面板，新增 `UserSettingsDefaultGroupPanel.vue`（选择默认分组，新注册用户自动加入；已有用户不变）和 `UserSettingsNotificationPanel.vue`。
- 用户管理每行新增「详情」（邮箱也可点开）→ `UserCenterUserDetailDrawer.vue`：用户信息、钱包余额/冻结、套餐/到期/折扣/赠送、近30天调用/消费（服务端 `usage_summary` 精确汇总）、**用户密钥**（前缀、启停、创建/最近使用/到期、按需查看原文/复制，旧密钥无密文时提示）、钱包流水、调用账单、充值订单；加载/错误/重试/空态及 390px 全屏可读。原「设置 → 用户密钥与额度」系统密钥页保持不动。
- 新增管理接口 `GET /api/admin/users/{user_id}/detail`（admin）：`user`、`wallet`、`plan`、`subscription`、`group`、`usage_summary`、`keys`、`ledger`、`usage`（billing records）、`orders`；密钥仅返回前缀，原文仍由现有 admin-only `GET /api/auth/users/{key_id}/secret` 按需提供。
- 新增 `services/user_notification_service.py` + `api/user_notification_admin.py`（`GET/PUT /api/admin/notification-settings`）：四个事件开关 `welcome_enabled`、`order_paid_enabled`、`subscription_started_enabled`、`verification_code_enabled`；`user_email_service._notify` 发送前读取开关，关闭只停止后续通知，不影响邮件总开关/测试发送。配置存 `/data/user_notification_settings.json`（0600）。

### Fixed — 计价、保存与移动端
- **token 改为按 M（百万）计价**：`UserBillingService.charge_call` token 分母 1,000 → **1,000,000**；10 分/M tokens = 0.1 元/M。金额仍以整数分入账，不足 1 分按 1 分向上取整；`quantity` 仍为原始 token 数。更新模型价格页、用户端定价页/单位标签与 `userCenterFormat.ts`（“每 1M tokens”），新增四舍五入测试并重算既有计费测试。
- 后台模型价格页增加明显 **「保存全部更改（N）」**（未保存修改 + 未定价模型计数）、逐行「保存」保留、表格底部 sticky 保存条；整体先校验再按序保存，部分失败保留失败行草稿可重试；移动端不需要滚到最右的操作列即可保存。不改后端价格 API。
- **修正多入口构建的 CSS 顺序回归**：`vite.config.ts` 改为单入口两遍构建（`npm run build` = `vite build --mode admin` → `vite build --mode user`，第二遍不清空 dist）。原因是 Rollup 多 input 会把共享 CSS 提前，导致 admin-only 的 nanocat-ui `.fixed`/`.flex-col` 等覆盖 `.lg:static` 等响应式规则，1440px 侧栏压住主内容。两遍构建恢复原 import 顺序；admin 与 user 仍各自独立入口。
- **系统日志手机端**：`Logs.vue` 顶部操作区/筛选在 390px 下换行可点；`LogsSystemTable.vue` 在窄屏改为卡片列表（新增 `LogsMobileCard.vue`），不再让 1080px 宽表把 9 列挤到 331px 互相覆盖 / 产生页面级横向溢出；桌面保留原表格与选择/详情/删除功能。
- 用户端 UI 布局优化（`web-vue/src/user/**`）：统一 1200px 内容容器与响应式 gutter、`PageHead` 页面标题/操作区；顶部面包屑+余额+主题+头像；概览套餐卡重构（到期/折扣/赠送/周期进度）；钱包、套餐、密钥表格对齐与按钮宽统一。
- **用户密钥名称按 owner 范围判重**：`AuthService` 的 `owner_scope` 只比较同一 `owner_user_id` 下的 user key；同一账号内重名仍 400（创建或改名），不同账号可同名（如两个用户都可叫「测试」）。旧的 admin 系统密钥/admin key 全局命名逻辑不变。用户端密钥页加说明与本地重复校验，后端 400 中文错误原样展示。

### Verification
- 新增 `tests/test_user_notification.py`（2 个）；`test_user_portal_auth.py` 新增跨账号同名/同账号改名重复回归；`test_user_billing.py` 改按 M 断言并新增百万分之一四舍五入用例。`pytest -q`：**1220 passed, 1 skipped**（107.53s）；前端 `npm run build` 双入口通过（admin 一遍 + user 一遍）。
- 本地 TestClient：管理员详情接口返回 keys/ledger/usage_summary/orders 且未授权 401；用户端 1440/1024/390 + 亮暗截图无 console error、无页面级横向溢出；后台模型价格移动端保存按钮可见、可保存；日志 390px 卡片列表。
- 上线：2026-12-25 14:42 CST，构建 `qingmeng/qingmeng-gpt:1.9.90`（image `sha256:a0f7b3837149de9b6779cb45f40ec9122909f0f059eb9e1ed7d7f6e51ce19548`），旧 tag 备份 `1.9.89-pre-190-20261225-064208`，DB 快照 `/root/qingmeng_before_190.sql.gz`；仅重建 `app`。上线后 `/version=1.9.90`、healthy；`/admin` 200、`/user` 200、`/` 404、`/status` 200；admin 单 CSS `index-D8H8ZagP.css` 中 `.fixed` 位于 `.lg:static` 前（侧栏/内容重叠回归已消除）；`/api/admin/model-prices` 仍 11 个 × 10 分、`/api/admin/notification-settings` 200 默认全开、支付/邮件 ready=true；`/api/system/load` tracked=ready=9843。线上真实用户详情接口 200（钱包/密钥/流水/账单/订单/`usage_summary` 均返回）。

## [1.9.89] 2026-12-24 07:10

### Added — 独立用户端与用户账号
- 新增独立 Vue 多入口用户端（`web-vue/user/index.html` → `web-vue/dist/user/index.html`、`web-vue/src/user/**`）：自带 hash 路由、独立 store/client/guard/用户壳，不引入 admin 的 `AppShell`、`stores/auth` 或 `api/client`，未登录不会进入 admin 登录。页面包含登录、注册、忘记密码入口、概览、钱包充值、套餐订阅、模型价格（token/图片/视频/秒视频四类单位）、API 密钥、调用账单、个人资料。
- 新增用户端账号体系：`portal_users`（邮箱唯一、PBKDF2 密码、分组、状态、邮箱验证字段）、`portal_user_sessions`（HttpOnly/SameSite=Lax cookie + CSRF header）、`portal_user_email_codes`、用户分组、模型价格、钱包/流水/计费记录、套餐/订阅、充值订单、支付事件等表（`services/storage/user_center_models.py`）。`api/user_portal.py` 提供注册/登录/退出/状态/资料/我的密钥；`api/user_admin.py` 与 `api/user_admin_billing.py` 提供管理员用户、分组、模型价格、套餐、订单接口。
- 用户端入口路径与后台路径分开：`data/user_portal.json` 保存 `enabled/path/registration_enabled/email_verification_required/password_min_length/session_ttl_hours`，默认 `/user`；后台「用户中心 → 用户端设置」可改。后台 admin 路径和用户端路径不能相同或互为前缀；保存冲突拒绝，保留路径扩展 `/v1`、`/auth`、`/api/user`、`/docs`、`/openapi.json`、`/redoc` 等。`api/app.py` 的 `serve_web` 按 admin_path 只发 admin shell、按 user path 只发 `dist/user/index.html`，其余 dot-less 路径 404；旧路径不重定向。`/` 仍只在后台设置了首页 HTML 时返回，否则保持原有 404。
- 用户密钥：`auth_keys` 新增可选 `owner_user_id`（旧记录兼容为空）；用户可在用户端创建/停用/删除自己名下的 API key（原文只在创建时显示一次，数据库中仍按现有加密格式保存，管理员仍可回显/管理）。管理员原「用户密钥与额度」页面继续可用；无 owner 的旧用户 key 保持原来的 `/studio` 与不扣费行为。
- 管理员新增「用户中心」（admin 菜单与 `/api/admin/...`）：用户管理（搜索、分组、状态、余额调整）、用户分组（倍率 `multiplier_bp`/可见模型）、模型价格、套餐、充值订单（手动标记已支付）、支付设置、邮件通知、用户端设置；`web-vue/src/views/user-center/**` 与 `web-vue/src/api/userCenterAdmin.ts`。模型价格默认由 `POST /api/admin/model-prices/seed-defaults` 把当前模型目录全部设为 **0.1 元**，自动单位：图片模型=image、名称含 video=video_second、其余=token。价格列显示「元 / 1K tokens」「元 / 张」「元 / 个视频」「元 / 秒视频」。

### Added — 钱包、计费、易支付与邮件
- `services/user_billing_service.py` + `api/user_billing.py`：钱包余额、不可变 `portal_user_wallet_ledger`（充值/扣费/退款/赠送/调整）、`portal_user_billing_records`、用户分组倍率、套餐/订阅（钱包购买、到期顺延、`included_cents` 赠送、`discount_bp` 折扣）、充值订单。金额一律整数 cents（0.1 元 = 10）。套餐订阅从钱包扣款并立即生效。
- 调用扣费挂入 `services/log_service.py::LoggedCall.log()`（成功后才结算，call_id 在 `portal_user_billing_records.call_id` 唯一幂等；异常/失败/`text_review` 不扣费）：image 按实际成功张数，token 按 usage 总 token ÷1000（上游/本地 usage；无 usage 不猜），video 按个，video_second 按秒；组倍率与套餐折扣相乘。`LoggedCall.run()` 先做 owner 账户状态、余额>0 与分组可见模型的 preflight，余额不足返回 402；**管理员密钥（legacy admin key/admin session/role=admin）完全跳过 preflight 与扣费**，无 owner 旧用户 key 也不扣。`api/support.require_identity` 对 owner-bound key 额外校验用户状态，管理员用户管理里禁用后 session 与 API key 都不能继续用。
- 易支付：`services/epay_service.py`、`api/payment_epay.py`、`api/epay_admin.py`（GET/PUT `/api/admin/payment-settings`）。支持 `disabled/manual/epay` 模式、`gateway_url/pid/merchant_key/notify_url/return_url/channels/default_channel/min_amount_cents/sign_type`；`merchant_key` 只写不回显。`POST /api/user/wallet/topup` 在启用时生成 `submit.php` 支付链接；notify 验 MD5、pid、金额、订单，失败拒绝，成功后 `mark_recharge_order_paid` 幂等入账，重复 notify 不重复加钱；`api/payment_epay.py` 同时提供 return 路由。
- 邮件通知：`services/user_email_service.py`、`api/email_admin.py`（GET/PUT `/api/admin/email-settings`、POST `/api/admin/email-settings/test`）；SMTP 配置密码只写、留空不改。注册成功、充值到账、订阅开始触发 best-effort 邮件（daemon 线程，SMTP 未启用/未配置时静默跳过，不阻塞注册或支付回调）。本期未启用邮箱验证码强制验证，未做邮件找回密码。

### Changed / Compatibility
- `api/app.py` 挂载 `user_portal/user_billing/user_admin/user_admin_billing/payment_epay/epay_admin/email_admin` 路由；`api/support.py` 的 `require_identity` 身份透传 `owner_user_id` 并校验用户状态；`services/auth_service.py` 的 key 创建/读取/列表增加 `owner_user_id`（管理员列表/回显/更新接口兼容）。
- 新表由既有 `initialize_application_database()` 在启动时自动创建（无破坏性 ALTER）；`user_portal.json`、`epay_settings.json`、`email_settings.json` 在 `/data`（0600），随数据目录备份。`/` 首页逻辑不改；`/status` 公共状态页不改。

### Verification
- 新增 `tests/test_user_portal_auth.py`、`tests/test_user_billing.py`、`tests/test_epay.py`、`tests/test_user_email.py`（覆盖注册/会话/CSRF/密钥归属、seed/扣费/幂等/管理员与旧 key 免扣/组倍率/订阅、易支付验签与幂等、SMTP 脱敏与模板）；`pytest` 全量 **1216 passed, 1 skipped**；前端 `npm run build`（admin + user 两个入口）通过，用户端与用户中心已做 1440/390 明暗主题 CDP/design_audit 检查。
- 本地 TestClient 端到端：注册→seed 9 个模型 0.1 元→管理员调账→创建用户 key→购买套餐→充值→手动标记已支付→流水/用量；`/user` 200、`/admin` 200、`/` 404、未知路径 404、改路径后旧路径 404、与 admin 路径冲突 400。
- 上线：2026-12-24 07:12 CST 在新机从 1.9.88 派生镜像构建 `qingmeng/qingmeng-gpt:1.9.89`（image `sha256:b0a2bdd3d54c26cab7406da72a0913f62f31d2e9d4e3b791bcacd247e3dd38d2`；旧 tag 备份 `1.9.88-pre-189-20261223-231154`）；DB 快照 `/root/qingmeng_before_189.sql.gz`（57,901,798B）；仅重建 `app`。上线后 `/version=1.9.89`、healthy；`/` 404（未设首页）、`/admin` 200、`/user` 200（user 入口，非 admin bundle）、`/user/overview` 200、`/old-admin` 404、`/status` 200。管理员 `POST /api/admin/model-prices/seed-defaults` 建立 **11 个模型 × 10 cents**（token 的 `auto`/`gpt-6`，其余 9 个图片模型 = image）；线上公开烟测：注册→用户 key→`/v1/models` 200→`POST /api/user/wallet/topup` 1000 cents 生成 `https://pay.ffxthvxfrfhj.vip/submit.php?...money=10.00&pid=297227...` 的易支付链接（测试账号/订单已清理）；`/api/admin/payment-settings` ready=true、available=true（复用 newapi 的商户配置，key 仅后端）；`/api/admin/email-settings` ready=true（复用 newapi 的 SMTP，password 不回显）。

## [1.9.88] 2026-12-23 23:40

### Added — 公开 API 状态页 `/status`
- `web-vue/src/views/Status.vue`、`web-vue/src/api/publicStatus.ts`、`api/public_status.py`、`services/public_status_service.py`：新增无需登录/密钥的 `/status` 页面与 `GET /api/public/status?window=15m|1h|24h` 聚合接口；按模型展示健康度、24 小时逐小时健康条、近期失败/限流列表和最近调用。健康度 = 成功/(成功+失败+限流)，文本审核单列且不计为失败；无数据模型不伪造健康率。
- 数据只读 `call_records`：`CallRecordRepository.aggregate_public_status_outcomes()` 按 `model/outcome/(hour)` 分组计数，`recent_call_payloads()` 读取少量最新记录；页面投影只保留时间、模型、类型、结果、耗时、错误码/固定中文错误标签，**不输出账号、密钥、会话、摘要、提示词、原始上游错误**。
- 公开面防护：路由只接受 `window` 白名单；限流 60 次/IP/分钟 + 300 次/分钟进程级上限；快照缓存 10s；响应 `Cache-Control: public, max-age=10, stale-while-revalidate=30`；异常时固定 503 文案不泄露堆栈。`/status` HTML 带 CSP（`script-src 'self'` 等）、`nosniff`、`Referrer-Policy: no-referrer`、`X-Frame-Options: DENY` 与 `Permissions-Policy`；客户端只用 Vue 模板转义，不用 `v-html`。`/status` 加入保留后台路径，防止与 admin path 冲突。
- 路由接入：`api/app.py` 显式提供 `/status`（在 admin 路径 SPA 门禁之外），`web-vue/src/router/index.ts` 在空 hash 的 `/status` 上补 `/status` hash；控制台“实时监控”页新增“公开状态页”链接。

### Changed — 用户密钥可重复查看/复制
- `services/auth_service.py`、`services/user_key_secret.py`、`api/accounts.py`、`contracts/auth.py`：`create_key`/`update_key({key})` 将原始用户密钥用安装级随机密钥加密后存入 `key_secret`（安装密钥独立存于 `user_key_secrets.key`，权限 0600，与 auth 记录分离）；`list_keys` 只新增 `key_available` 布尔值，不返回密文或原文；新增管理员端点 `GET /api/auth/users/{key_id}/secret`（`Cache-Control: no-store`）按需回显。旧记录没有 `key_secret` 时返回 409，前端提示编辑并更换密钥后再查看。
- `SettingsUserKeysPanel.vue`：密钥行常驻“显示密钥/隐藏/复制”操作（新密钥横幅保留 2 分钟后仍可在列表查看）；`userKeysApi.secret()` 只在点击时拉取。`settingsUserKeysRuntime.ts` 的到期时间改成浏览器本地 `datetime-local` 输入，提交时转 ISO；清空时发送 `''` 以真正清除到期时间（null 会被更新端点过滤）。

### Fixed — 手机端日期时间选择
- `SettingsUserKeyModals.vue` 的到期时间从 ISO 纯文本输入改为原生 `type=datetime-local`，新增“选择时间”（`showPicker()`，失败回退 focus）和“清除”按钮；`DateRangeInputs.vue` 的日期输入点击时调用 `showPicker()`，手机端/内嵌 WebView 可直接打开系统日历。

### Verification
- 新增 `tests/test_public_status.py`（含匿名访问、时间窗口、XSS/错误码清洗、敏感字段最小化投影、限流器）与 `test_auth_key_quota.py` 密钥回显/轮换/重启读取回归。
- 全量 `pytest -q`：**1142 passed, 1 skipped**（201.43s）。
- `npm run build`（含 `tsc`）成功，产出 `Status-*.js` 与新的 `web_dist`。
- `design_audit` 1440/390（light + 390 dark CDP）：无 contrast/tap-target/横向溢出；保留的 3 项中等 advisories（type-scale/spacing-grid/palette）已记录在 `docs/design/signal-ui.md`。
- 上线：2026-12-23 23:56 CST 在新机从 1.9.87 派生镜像构建 `qingmeng/qingmeng-gpt:1.9.88`（旧 tag 备份 `1.9.87-pre-188-20261223-155646`），把 `1.1.7.2` 指向新镜像并仅重建 `app`；旧数据库快照 `/root/qingmeng_before_188.sql.gz`。上线后 `/version=1.9.88`、healthy；公网 `/status` 200（CSP 生效）、`/api/public/status?window=1h` 匿名 200 且无账号/密钥/提示词字段；管理员创建临时密钥→`/secret` 回显一致→无管理员鉴权 401→删除 200；`user_key_secrets.key` 位于 bind-mount `/data`（host 0600，10001:10001）。

### Compatibility / Migration
- 新增 `/status` 公共路由与 `/api/public/status` 公共读接口（`include_in_schema=False`）；`/status` 不能再被设为 admin path。无数据库迁移。
- `user_key_secrets.key` 必须与 `auth_keys` 一起备份/恢复，否则旧密钥仍能通过哈希鉴权，但无法回显；更换 admin 登录密码不影响该文件。旧版已创建的密钥不可回显，需要编辑并更换密钥。
- 公开状态页只返回聚合统计和固定错误标签；`window` 仅允许 `15m/1h/24h`，新增参数前须重新做白名单与注入面评审。

## [1.9.87] 2026-12-22 00:55

### Fixed — 账号导入时不再重算全池 token 指纹，消除 account_lock_slow
- 2026-12-21 23:38–23:40 旧运营机（189.24.105.217）的注册机 exporter 大量 `POST /api/accounts` 并发导入；账号锁出现 `slow_waits 269 / max_wait 5932ms / max_hold 1224ms / slow_holds 4`，`blocked_by` 全是 `_add_account_payloads_impl:5885`。
- `services/account_service.py`：`_add_account_payloads_impl` 构造 `token_fingerprint_owners` 时不再对全池 8.4k 个账号逐个调用 `_normalize_access_token_fingerprints()`（每次 SHA-256 + 64位hex校验）；账号在 `_normalize_account` 时已把该列表规范化，直接读取 `access_token_fingerprints` 即可。保留现有同指纹去重/轮换语义，不改返回字段。
- 新增回归 `tests/test_bulk_import.py::test_single_add_uses_stored_fingerprints_without_rescanning_the_pool`，断言单号新增只对本次新号做指纹归一化，不会按全池规模重算。
- 基准（本地 SQLite，8400 账号池）：单号 `add_accounts` 中位 **88.4ms → 25.1ms**；cProfile 单次 0.338s→0.066s，`_normalize_access_token_fingerprints` 热点 264ms 消失。
- 验证：全量 `pytest -q` **1136 passed, 1 skipped**（96.63s）。
- 上线：2026-12-22 00:57 CST 在新机用 1.9.85 镜像 + 本次源码文件构建派生镜像 `qingmeng/qingmeng-gpt:1.9.87`，旧 tag 备份为 `1.9.85-pre-187-20261221-165723`，把 `qingmeng/qingmeng-gpt:1.1.7.2` 指向新镜像并仅重建 `app`（`docker compose ... up -d --force-recreate --no-deps app`）。上线后 `/version=1.9.87`、healthy；`/api/system/load` 显示 account_lock 计数器已重置：slow_waits 0 / slow_holds 0 / max_hold 78ms。部署前数据库快照 `/root/qingmeng_before_187.sql.gz`。

## [1.9.86] 2026-12-20 02:40

### Fixed — 开启图床/远端存储时 URL 模式不再在 pending/重试中返回系统链接
- `services/image_storage_service.py`：`IMAGEBED_URL_WAIT_SECS` / `_LARGE_SECS` 默认改为 `0.0`（无短上限）；`_wait_for_imagebed_remote` 默认等待到明确终态：**成功 `remote_url` 出现 → 返回远端链接；`imagebed_failed=True` 或 `imagebed_pending` 被移除且无 remote → 认为上传失败并回退本地链接**。pending/queued/retrying（含 `imagebed_attempts>0`、`imagebed_next_attempt_at`）继续等待，不提前本地回退。
- 删除 URL 等待中的 `backlog`/oldest-stale/oversized 提前返回本地捷径（常量保留兼容诊断）；新增 `imagebed_url_wait_failed`（附 elapsed/error）与 `imagebed_url_wait_item_missing` 事件。`imagebed_url_wait_timeout` 仅在显式 `IMAGEBED_URL_WAIT_SECONDS`/`_LARGE_SECONDS` 调试 cap 或 `deadline_monotonic` 到期时出现；`0` 环境值的新语义为“无上限”，正数仍为显式回滚 cap。
- URL 模式（`response_format != b64_json`，conversation 已设置 `wait_for_remote=True`）的 `imagebed` 异步上传成功只返回远端 URL；同步上传失败、R2 无可用目标/全部目标失败、oversized 被 worker 一次 give_up 等明确失败路径返回本地 fallback（不改变旧失败可用性）。R2 成功仍只返回远端 URL；`webdav`/`both` 的既有失败抛错语义不变。无新增异常/502 分支，`services/protocol/conversation.py` 未改。
- 影响：图床重试预算最坏为 4 次×300s 上传 + 30/120/300s backoff（约 27.5min，另有排队），URL 模式请求在 pending 时可能等待到终态；调用方/gateway/反代读超时需放宽，或由运维用 `IMAGEBED_URL_WAIT_SECONDS` 显式设 cap。生产当前无 IMAGEBED_URL_WAIT* 环境变量。

### Verification
- `tests/test_image_storage_imagebed.py`：**100 passed**（30.09s）；新建 `tests/test_remote_storage_strict.py`：**10 passed**（6.56s），覆盖 pending 不回本地、retry 中继续等到远端、重试预算耗尽的 `imagebed_failed` 才回本地、oversized give_up 才回本地、非 URL 模式后台上传保持、R2 全失败回本地/成功只回远端、conversation 仅 URL 模式设置 `wait_for_remote`。
- 定向 `pytest tests -q -k 'image or imagebed or gallery'`：**336 passed, 800 deselected**；全量 `pytest -q`：**1135 passed, 1 skipped**（135.27s，skip 为既有无 console assets 测试）。
- 线上（2026-12-20 02:46 部署，commit `42a5a3a`，Actions run `50525082946` success）：`/version=1.9.86`、healthy、restarts 0；生产实际配置 `mode=imagebed`、`imagebed_async_upload=True`、`imagebed_upload_concurrency=32`、`imagebed_delivery_max_edge=0`、`imagebed_timeout_seconds=60`，部署后 6m 无 ERROR/Traceback、容器无 IMAGEBED_URL_WAIT* env；`services/image_storage_service.py` 含 `IMAGEBED_URL_WAIT_SECS = 0.0` 与 `imagebed_url_wait_failed` 标记；`/api/system/load` adaptive `limit=16, in_use=0, waiting=0, latency_ewma_ms=2747`；最新 8 张图全部 `storage=imagebed`、`imagebed_pending=False`，无本地链接，今日 455 笔 / 失败 0，changelog 最新/当前均 1.9.86。

### Compatibility / Migration
- 破坏性行为变更（按用户 2026-12-20 明确要求）：启用 imagebed/R2 后，URL 模式不再因短超时或积压而返回 `free.317ak.cc` 本地链接；只有上传明确失败才回退本地。无配置/数据库迁移；旧 `IMAGEBED_URL_WAIT_BACKLOG_*` 常量仅保留导入兼容，不再短路等待。`IMAGEBED_URL_WAIT_SECONDS=0` 从“立即回本地”改为“无上限”，如需旧行为设正数 cap 或本地模式。

## [1.9.85] 2026-12-20 02:10

### Changed — 控制台首屏、静态资源与主要慢页面
- `web-vue/index.html`、`web-vue/src/lib/echartsLoader.ts`、`web-vue/src/views/dashboard/useDashboardPage.ts`：删除入口全局同步的 `vendor/echarts/echarts.min.js`（1,034,102B，约 340KB gzip），改为 Dashboard 路由单飞按需注入、与 `/api/dashboard` 并行加载；非 Dashboard 路由首屏不再下载 ECharts。loader 在脚本失败后移除 script 可重试，已有 `window.echarts` 时不重复注入。
- `web-vue/src/views/Accounts.vue`：`AccountTestModal` 改 `defineAsyncComponent` + `v-if`，解除 `markdown-it`/`highlight.js` 共享 chunk 的静态加载；Accounts 初始 JS gzip 110.99kB→40.25kB，共享 markdown chunk 178.10kB→1.72kB。
- `web-vue/src/api/logs.ts`、`web-vue/src/views/Logs.vue`、`web-vue/src/views/logs/logsView.ts`：日志请求支持 AbortSignal；facet 仅在筛选签名变化或 60s 过期时请求，15s 轮询默认 `include_facets=false` 并保留上次 facets；新版后端兼容旧的默认模式。`web-vue/src/api/gallery.ts`、`Gallery.vue`、`galleryQueryRuntime.ts`：图库 storage 统计与列表请求并行；`ApiDocs.vue`/`apiDocs.ts`：120s 单飞模块缓存 + 强制刷新；`ChangelogDialog.vue`：首包 limit 20→5、点击加载更多 20→35→50、错误保留正文。
- `web-vue/package.json`、`package-lock.json`：package version 同步为 1.9.85（lock 同步 name/version）；根 `web_dist` 与当前 `web-vue/dist` 重新同步（101 files），修复本地旧 `web_dist` 缺 ApiDocs chunk 的问题。生产镜像仍由 Dockerfile 从 `web-vue` 源码构建。

### Changed — 日志 / 更新日志读路径
- `services/storage/call_record_repository.py`、`services/call_record_service.py`、`api/system.py` `/api/logs`：`list_page` 把 total、image_count、outcome 合并为一次 `GROUP BY outcome`；分页行改为 Core `select(payload)` 避免 200 个 ORM 实例与 deepcopy；`facets` 按 count desc/key asc 取 topN；新增可选 query 参数 `include_facets`（默认 true）与 `facet_limit`（默认 200，`0` 保留旧全量语义），返回字段、stats、total_scope/facets_scope 不变。新增 summary LRU(2048) 与整页响应 LRU(8)，以 `call_records` 的 count/max(sequence)/generation fingerprint 失效（非 TTL）；`/api/logs` 在线程池 `json.dumps` 后直接 `Response`，跳过 FastAPI 对 200 行的重复校验序列化。
- `services/changelog_service.py`、`api/system.py` `/api/system/changelog`：缓存序列化 JSON bytes + 基于 CHANGELOG 哈希/VERSION/limit 的 ETag；`If-None-Match` 命中返回 304（`Cache-Control: private, no-cache`），文件变化即失效；200 body 不变。
- `api/http_observability.py`、`api/app.py`：新增最外层 `RequestObservabilityMiddleware`，所有响应增加 `Server-Timing: app;dur=…`（流式为响应头 TTFB）并回显/生成 `X-Request-ID`，CORS 暴露这两个头；不缓冲 body。
- `api/web_cache.py`、`api/app.py`：`/assets/*` 内容哈希文件 `Cache-Control: public, max-age=31536000, immutable`；`/vendor/*` 一天 + stale-while-revalidate；根静态文件 1 小时；`index.html` 保持 `no-cache, must-revalidate`。

### Fixed — 账号批量导入与号池一致性
- `api/accounts.py` `create_accounts`：导入后的 `sync_accounts_and_quota` 显式 `remove_invalid=False`，防止刚新增的号在校验失败时被同一请求自动移除；sync 抛异常时返回 200 + 已保存计数 + `errors[{code:"import_sync_failed"}]`，不再 500；`POST /api/accounts/sync` 同样不自动删号（与 /check 只读口径一致）。
- `api/accounts.py`、`services/account_service.py`：导入响应/审计新增 `updated`（已有账号真实改写数，区别于纯重复 skipped）、`invalid`（缺 access_token 条目）、`removed`、`still_present`、`duration_ms`、`auto_remove_invalid`、`sync_error`；`_add_account_payloads_impl` 精确统计 updated，不改 skipped/item_results 语义。
- 现场取证（注册机只读库/日志）：清空前 registered=2021、三件套齐全1411；大量号在注册机 exporter 的 RT 补全/Codex RT 校验阶段被跳过（日志 5342 条 skip、1641 条补全后仍缺 RT），nginx `POST /api/accounts` 历史次数远少于完整号数；号池 id 跨度仅约25个删除，不存在“1000个入库后大量删除”。注册机侧还需修 exporter 成功判据（看 response.added，而非 HTTP 200）与 `sync_after_import`/timeout。

### Changed — 自适应上传调度与运行时
- `gateway/internal/imagebed/adaptive.go`：`tick()` 增加 `queueBacklog = Waiting>0`；增长条件为 `target>limit && !failureCooling && (queueBacklog || (!latencyHigh && InUse>=limit))`。高 EWMA 但有真实 waiter 且资源 target 允许时，每 tick 仅 +1（新 reason `queue_backlog_growth`）；无 waiting 时保留 EWMA 保护，failure cooldown、resource_pressure、demand_decay、restore_base、max32 均不变。`adaptive_test.go` 新增 4 组队列/延迟/失败冷却/回落测试。
- `services/log_service.py`：`LoggedCall` 新增 `_persist_log`，从 event loop 中调用（原 8 处同步 `self.log`）全部改为 `await run_in_threadpool(self.log, ...)`；日志写失败只记录有界 `call_record_persist_failed` warning，不把已成功响应变 500，业务异常仍原样抛出。流式 generator 内原线程池路径（2 处）保持。
- `services/application_database.py`：文件型 SQLite 由 NullPool 改为显式 QueuePool（复用 connect hook/PRAGMA），使用 `DATABASE_POOL_SIZE`/`DATABASE_MAX_OVERFLOW`/`DATABASE_POOL_TIMEOUT_SECONDS`；内存 SQLite 保持 NullPool，PostgreSQL 路径不变。
- `api/app.py`：lifespan 退出时补 `stop_loop()`（legacy_sync/pool_alert/account_governance/local_backup）、`debug_log_service.stop()` 与 `dispose_all_database_engines()`，避免后台循环/备份与 DB 引擎关闭竞态。
- 新增 `scripts/bench_read_paths.py`：零第三方依赖的读接口基线脚本（`QINGMENG_ADMIN_TOKEN` + `--base-url`）。

### Verification
- Python 全量（本地 .venv，含新增测试）：**1125 passed, 1 skipped**；定向：`tests/test_call_record_list_page.py tests/test_changelog_service.py` 23 passed，`tests/test_account_import_resilience.py` 等 16 passed，`tests/test_log_persistence_async.py tests/test_log_database_pool.py` 19 passed，`tests/test_web_static_cache.py`/`tests/test_http_observability.py` 8 passed。
- Go（gateway）：`go test -count=1 ./...` 全包 ok；`go vet ./...` 无输出；`gofmt -l` 两文件无输出。
- 前端：`npm run build`（icons:check + tsc + vite build）通过；`node tests/echarts-lazy-runtime.mjs` 12 checks、`node tests/frontend-perf-contract.mjs` 17 checks 通过（含 `web_dist==dist` sha256）。`npm run test:runtime` 因既有 `web-vue/tests` 23 个 runtime 测试文件在本 checkout 缺失而 blocked（未伪造/未删测试声明）。
- 服务端同生产容器数据副本测量（backend-logs）：`/api/logs?limit=200` 209.3ms→首次/变化 98.6ms、重复轮询 16.5ms；gzip 74.7→26.3KB；limit=50 83.8→50.6ms 冷/10.8ms 重复、57.4→9.2KB；`changelog?limit=50` 18.5→9.3ms（If-None-Match 304 4.2ms/0 body）。输出均通过 `CallSummaryPage.model_validate`。
- 运行时测量（runtime-opt，本机 Windows SQLite）：40 次 append 中位 98.5ms→1.6ms、p95 1454.8→2.9ms；250ms 慢 log stub 时 event loop 最大停顿 253.9→24.7ms；真实 SQLite 非流式耗时 180.8→10.2ms。SQLite 池并发写 64线程×128 全成功、结束 checkedout=0。
- 线上（2026-12-20 02:19 部署，commit `2e87427`，Actions run `50522226929` success）：`/version=1.9.85`、healthy、restarts 0；生产内网 3 次中位 `/api/logs?limit=200` **20.8ms / 26,265B**、`limit=50` 13.3ms/9,178B、`changelog?limit=10` 7.4ms、`changelog?limit=50` 10.0ms、`dashboard` 5.9ms、`monitor compact` 4.0ms、`system/load` 11.9ms、`accounts page50` 20.5ms；`changelog` ETag 命中 304 为 3.6ms/0B。`/api/logs` facets.accounts 默认 top200（4645→200），`include_facets=false` 返回四空对象且 stats 相同，`facet_limit=0` 保留全量 4539 项。`Server-Timing: app;dur=14.08` 与 `X-Request-ID` 已出现在响应头。入口 `index-Bs2Qq3zh.js` 288,260B（gzip 100,523B）且无 echarts 全局 script，hashed 资产 `public, max-age=31536000, immutable`；`/api/system/load` adaptive `limit=16, in_use=1, waiting=0, latency_ewma_ms=6934`，启动日志 `imagebed adaptive uploads min=8 max=32 interval=2s`，启动后 8m 无 ERROR/Traceback。新二进制含 `queue_backlog_growth` 标记，线上源码含 `call_record_persist_failed`。

### Compatibility / Migration
- `/api/logs` 默认 `facets.accounts` 从全量改为 top200（`facet_limit=0` 恢复旧行为；`include_facets=false` 各 facet 为 `{}`）；`facets_scope`/`stats_scope`/`total_scope`/`stats` 字段不变。`/api/system/changelog` 200 结构不变，新增 ETag/304。
- 无数据库迁移。SQLite 文件库连接池新增可调 env（默认 size10/overflow20/timeout30s）；PG 与内存 SQLite 行为不变。adaptive 仍由 env 控制，高 EWMA+waiter 时新增每2s +1 的小步扩容；无 waiting 时旧保护不变。
- 账号导入的 `sync_after_import=true` 仍执行校验，但校验失败不再自动删刚导入行；导入客户端仍应把 `response.added`/`skipped`/`updated` 纳入成功判据。旧版前端/外部调用方不受新可选参数影响。

## [1.9.84] 2026-12-19 15:25

### Fixed — 补齐 `imagebed_upload_concurrency=32` 的两处运行时 clamp（1.9.83 后续）
- 1.9.83 放宽了契约/配置归一化/设置字段元数据到 32，但上线验证发现仍有两处硬编码 16：`services/settings_management_service.py` `_build_view` 的 `_clamped_int(..., 1, 16)`（API 返回 `imagebed_upload_concurrency=16`、`changed_fields=[]`，尽管 raw `config.get()` 已写入 32）与 `services/image_storage_service.py` `_imagebed_upload_concurrency()` 的 `_setting_int(..., 1, 16)`（容器内 verifier 显示 `config=32 / normalized=32 / service=16`）。两处均改为 32。
- 当前生产 raw config 已在 1.9.83 PATCH 中保存为 32；1.9.84 重启后 `_imagebed_upload_concurrency()` 应读到 32，`_build_view` 也会正确显示 32，16 个新增上传 worker 才真正可用（与 Go 侧 1.9.82 自适应闸门 8..32 配合）。
- 新增 Python 回归：`test_async_upload_concurrency_accepts_32`（`async_service._imagebed_upload_concurrency()==32`）。

### Verification
- Python 定向：`tests/test_image_storage_imagebed.py -k 'config or contract or settings or accepts_32'` 18 passed；全量 `pytest -q` → **1076 passed, 1 skipped**（新增 `test_async_upload_concurrency_accepts_32`）。
- 线上：1.9.84 于 15:23 部署后，`/api/settings` 显示 32，容器内 config/normalized/service 均==32；16:21 生产日志实测自适应 `limit 16→20→23→26`（in_use 16→23，wait2），需求回落后逐级回落16。

### Compatibility
- 仅修复 clamp；默认仍 4，旧值不变；1.9.83 的 Go 滞回/契约调整保留。无数据库迁移。

## [1.9.83] 2026-12-19 15:10

### Fixed — 自适应上传扩容滞回 + Python 上传 worker 上限 16→32
- **线上问题（12-19 10:00/13:00/14:00）**：高并发时段 URL 模式响应出现 `free.317ak.cc` 本地链接（10:00 30 笔、13:00 90 笔、14:00 103 笔；15:00 15m 事件 `imagebed_url_wait_skipped_backlog=50`），根因是上传队列超过 `backlog_limit=max(8,worker=16)=16` 后 `_wait_for_imagebed_remote()` 按 1.9.72 提前返回本地 URL。
- **Go 自适应闸门滞回**（`gateway/internal/imagebed/adaptive.go`）：`demand_decay` 条件从 `waiting==0 && inUse < limit` 改为 `waiting==0 && inUse < base`。旧逻辑在 16 个 worker 持续满载时日志出现 `limit 16→20→19→18→17→16` 每 2s 锯齿（`inUse=16<limit=20` 立刻触发回落），扩容保持不住；新逻辑在基线仍饱和（`inUse >= base`）时保留已获得的额外槽位，只有使用量低于基线才逐 tick 回退。配合 1.9.82 的资源/EWMA/失败保护，达到上限的额外容量可稳定被上传队列利用。
- **Python worker 上限**：`contracts/settings.py` `_ImageStorageFields.imagebed_upload_concurrency` 上限 16→32；`services/config.py` 归一化上限 16→32；`services/settings_management_service.py` `image_storage.imagebed_upload_concurrency` 字段元数据 max 16→32。默认仍为 4，生产设置为 16，兼容旧值；本次部署后将运营设置提升到 32，使 Python 侧 32 个上传 worker 能与 Go 侧的 8..32 自适应闸门配合（此前 Go 侧即使扩到 20+ 也只有 16 个 worker，多出的槽位空闲）。
- **测试**：`gateway/internal/imagebed/adaptive_test.go` 新增 `TestAdaptiveGateHoldsGrowthWhileBaselineSaturated`（满载基线时扩闸后不振荡、低于基线才回落）；更新 `tests/test_image_storage_imagebed.py` 上限断言（32 合法、33 拒绝、99 归一化为 32；字段 max=32）。

### Verification
- Go：`go test ./... -count=1`、`go vet ./...` 全通过；自适应用例（含新增滞回回归）`-count=3` 通过。
- Python：定向设置/契约测试 17 passed；全量 `pytest -q` → **1075 passed, 1 skipped**（跳过项为既有本地 console assets 用例）。
- 线上：1.9.83 于 15:11 部署后，Go 启动日志 `imagebed adaptive uploads min=8 max=32 interval=2s`；设置字段上限均为32，随后 1.9.84 补齐两处运行时 clamp（见上）。

### Compatibility
- 无数据库迁移；设置默认值 4 不变；旧配置≤16 原样有效。上传 worker 数/设置上限扩大需要用户显式改设置（本次由运维将生产值 16→32），Go 侧仍受 `min 8 / base16 / max32` 的 EWMA/资源/失败保护约束，链路高延迟（EWMA≥60s）时不扩闸。
- 本次修复不改变重试次数/超时/本地回退触发阈值；`imagebed_url_wait_skipped_backlog` 仍是过载保护。高负载时通过更高有效上传吞吐避免触发，而非取消保护。

## [1.9.82] 2026-12-18 17:35

### Added — 图床自适应上传调度（空闲资源感知）
- 新增 `gateway/internal/imagebed/adaptive.go`：
  - `uploadGate`：带上下文的计数闸门（FIFO waiter 队列），支持运行时 `setLimit`。扩容会唤醒排队 waiter；缩容不打断在途上传；`acquire()` 取消时移除自身 waiter（若已被 grant 则归还槽位）。`Uploader` 原固定 `sem chan struct{}` 替换为 `gate *uploadGate`，获取槽位失败语义保持 `waiting for an imagebed upload slot`。
  - `ResourceProbe` / `NewProcResourceProbe`：读 `/proc/stat` CPU 增量与 `/proc/meminfo`（MemAvailable，缺失时用 MemFree）计算宿主 CPU/内存占用百分比；首帧/读取失败返回 `valid=false`，调度器保持当前 limit 不变。
  - `uploadAdaptive`：默认每 2s 采样一次；CPU 低/高水位 35%/75%，内存低/高水位 60%/85%，`headroom=min(cpuHeadroom,memHeadroom)`；`resourceTarget = min + round((max-min)*headroom)`。仅当 `target>limit` 且（有 waiter 或 `inUse>=limit`）、最近 90s 无上传 attempt 失败、上传耗时 EWMA <60s 时扩容，步长 `max(1,(target-limit+3)/4)` 并封顶 target；CPU/内存压力（`target<limit`）立即降到 target；失败冷却期向 base 回退；无需求且有余量时向 base 回退。不改变重试次数、超时、回退策略或同 rel 合并。
  - 新增 `UploadStats.Adaptive *UploadAdaptiveStats`（`json:"adaptive,omitempty"`，仅在启用时输出）：`enabled / limit / base / min / max / in_use / waiting / cpu_percent / memory_percent / headroom / resource_target / latency_ewma_ms / last_change_at / last_reason`；随 `/v1/ops/summary` → `/api/system/load` 的 `gateway.imagebed.uploads.adaptive` 可观测。
- **配置**（`gateway/internal/imagebed/uploader.go`，`Config.FromEnv` 文档同步）：新增 `Config.Adaptive / MinConcurrency / MaxConcurrency / AdaptiveInterval / ResourceProbe / Logf`。环境变量：`IMAGEBED_UPLOAD_ADAPTIVE`（默认 1，0 回到完全固定并发）、`IMAGEBED_UPLOAD_MIN_CONCURRENCY`（默认 max(1, concurrency/2)）、`IMAGEBED_UPLOAD_MAX_CONCURRENCY`（默认 min(64, concurrency*2)）、`IMAGEBED_UPLOAD_ADAPTIVE_INTERVAL_MS`（默认 2000，范围 100–60000）。默认 `Concurrency=16` → 自适应范围 8..32；`Config{Concurrency:N}` 零值 Adaptive=false，既有测试仍是硬上限 N。`NewUploader` 校验并归一化 min/max/interval，`Close()` 幂等停止调度 goroutine。
- **网关接入**（`gateway/cmd/gateway/main.go`）：`ConfigFromEnv` 后设置 `Logf = log.Printf`；启动日志新增 `gateway: imagebed adaptive uploads min=.. max=.. interval=..`；`defer uploader.Close()`；顶部环境变量注释补齐。
- **连接池**（`gateway/internal/imagebed/client.go`）：`MaxIdleConns` 64→128、`MaxIdleConnsPerHost` 32→`MaxConcurrency`（64），与自适应上限对齐；HTTP/1.1 隔离（`ForceAttemptHTTP2=false`、空 `TLSNextProto`）不变。
- **反馈指标**（`gateway/internal/imagebed/stats.go`）：`uploadCounters` 新增 `latencyEwmaMs`（仅 `attempts>0` 的完成调用参与，α=0.2）与 `lastAttemptFailureAt`（仅 attempt 级失败，validation failure 不触发冷却）；`Stats()` 末尾挂载 `Adaptive` 快照，既有上传字段与 `/v1/ops/summary` 结构保持加法兼容。
- **测试**：新增 `gateway/internal/imagebed/adaptive_test.go`——`/proc/stat` CPU 与 meminfo 解析、waiter 取消清理、低资源时因需求扩闸/高压力缩闸/adaptive JSON 序列化、env 默认与覆盖及非自适应不启动调度、最近失败冷却阻止扩容；计数型并发测试仍验证非自适应 `Config{Concurrency:2}` 峰值 ≤2。

### Verification
- Go：`go test ./... -count=1` 全通过（cmd/gateway、internal/imagebed、internal/scheduler、internal/upstream）；`go vet ./...` 无输出；自适应/闸门解析用例 `-count=5` 连续通过。
- Python：`pytest -q` → **1075 passed, 1 skipped**（本版无 Python 业务逻辑改动，仅 VERSION/CHANGELOG 变更；跳过项为既有本地 console assets 用例）。
- 线上（部署后 `sh /root/verify1982.sh`）：`/version` **1.9.82**，healthy、restarts 0；启动日志 `gateway: imagebed adaptive uploads min=8 max=32 interval=2s`；`/api/system/load` 的 `gateway.imagebed.uploads.adaptive` 已输出：`enabled=true, limit=16, base=16, min=8, max=32, in_use=1, waiting=0, cpu_percent=5.1, memory_percent=14.7, headroom=1, resource_target=32, latency_ewma_ms=9417, last_change_at=null`；约 1 分钟后复查 `watch.last_probe_ok=True/elapsed_ms=178`，adaptive 仍 `limit=16/waiting=0`（当前流量无排队，故未扩容）、`cpu_percent=2.3, memory_percent=14.6`；`today=1901, today_failed=0`，pending=1，API 文档 175 接口正常（200）。

### Compatibility
- 无数据库迁移；不改上传重试/超时/回退策略、账号租约或 Python 调用方；`IMAGEBED_UPLOAD_ADAPTIVE=0` 恢复 1.9.81 固定 16 并发行为。
- 默认并发仍从 16 起步，仅在确有排队需求且资源空闲时最多扩到 32；缩容不会中断在途 HTTP 上传。`UploadStats.Adaptive` 为新增可选字段，旧消费方无需改动。
- 资源探测基于宿主 `/proc`（容器内为节点视角）；非 Linux/读取失败会保持当前 limit。调度器只解决并发排队与服务器资源利用，不缩短图床远端单连接时延；当前外网退化期间上传并发约 5–11、未触及 16 的固定闸门，因此不能把当时单次 55s 的等待归因于并发上限。

## [1.9.81] 2026-12-18 14:05

### Changed — 1.9.80 之后的 P1/P2 优化收官
- **账号列表排序控件接入**：`web-vue/src/api/accounts.ts` 新增 `AccountSortKey`（9 个值）与 `AccountListParams.sort`；`web-vue/src/views/accounts/accountRouteQueryRuntime.ts` 把 `sort` 纳入 `ACCOUNT_ROUTE_MANAGED_KEYS` / `AccountListRouteState` / 白名单解析 / `stateToQuery`（非 default 才写 URL）/ `sameState` / `applyRouteQuery`（作为 `filtersChanged` 触发重载与清选择）/ `hasNonDefaultState` / watch；`accountPageLifecycleRuntime.ts` 的 `sortFilter` 加入筛选监听，切换排序时清空选择、回到第 1 页并防抖重载；`useAccountsPage.ts` 用 `initialRoute.state.sort` 初始化 `sortFilter`，`accountsApi.list()` 传入 `sort`，并导出 `sortFilter`、`sortFilterOptions`（默认顺序、额度升/降、最近/最久使用、失败次数、创建时间升/降、AT 即将到期）；`Accounts.vue` 在凭据筛选后新增 `GroupedSelectMenu`（`aria-label="账号排序方式"`，placeholder 排序方式）。URL 可直接分享 `#/accounts?sort=quota_asc`；不选排序时行为与 1.9.80 一致（默认插入顺序，O(page) 快路径）。`AccountTableRow` / 批量选择 / 导出逻辑未改。
- **日志页自动刷新**（`web-vue/src/views/Logs.vue`）：`PanelHeader` actions 增加 `StateBadge`（自动刷新 / 已暂停）、间隔 `Input`（5–300 秒，默认 15）与 暂停/继续 按钮；`useSerialVisibilityPolling`（key `logs:poll`）在 `pageRuntime` activate/show 启动、deactivate/hide 停止，`action` 在 `isFetching` 时跳过避免与手动刷新重叠；间隔与开关写入 `localStorage['qingmeng_logs_refresh_interval_secs']`；`usePageVisibilityReload` 的原有 reload 保留；手动「刷新」按钮行为不变。
- **Dashboard 缓存单飞/请求合并**（`api/system.py`）：新增 `_dashboard_build_lock` 与 `_build_dashboard_cached(app_version, ttl)`；TTL 到期或缓存为空时，第一个线程在锁内再检查一次缓存并调用 `build_dashboard_view()`，其余并发请求等锁后直接使用刚写入的结果；`get_dashboard` 改为 `run_in_threadpool(_build_dashboard_cached, app_version, ttl)`。`QINGMENG_DASHBOARD_CACHE_SECS=0` 仍每次重建；TTL 语义、响应结构、`build_dashboard_view` 调用参数不变。
- **`/api/system/load` 的 `governor.history` 裁剪**（`api/system.py`）：新增 `_LOAD_GOVERNOR_HISTORY_LIMIT=60` 与 `_governor_load_snapshot()`；`history` 多于 60 条时只返回最近 60 条，并附 `history_total`（原长度）/ `history_truncated: true`；短于等于 60 条时原样返回。governor 专属端点（`/api/system/scheduler` 等仍返回完整 snapshot）不受影响；`/api/system/load` 其它字段与 `governor` 其它键不变。
- **Signal 触控热区**（`web-vue/src/styles/signal.css`）：新增 `@media (pointer: coarse)`，默认皮肤下 `.ui-btn` `min-height:40px`、`.ui-btn-icon/.ui-btn-icon-sm` `min-width:40px`、`.ui-select-trigger/.ui-input-sm/.ui-input-md` `min-height:40px`；鼠标/触控板视觉密度不变。账号表粘性表头在 1.9.80 之前已由 `TableShell` 的 `sticky-header` 属性提供，本次无需改动。
- **测试**：新增 `tests/test_p2_load_cache.py`（3 项：240 条 history → 60 条与总数/标记、短 history 不变、8 线程并发只构建一次 dashboard）。

### Verification
- 后端全量：`pytest -q` → **1075 passed, 1 skipped**（较 1.9.80 新增 3 项 `test_p2_load_cache.py`；跳过项为既有本地 console assets 用例）。
- 前端：`npm run build`（`icons:check` + `tsc` + `vite build`）通过。
- 本地无头 Edge：打开 `#/accounts?sort=quota_asc&page_size=20`，排序控件显示「额度从低到高」，`/api/accounts` 请求带 `sort=quota_asc`；真实点击下拉「额度从低到高」后 URL 变为 `#/accounts?page_size=20&sort=quota_asc` 并重新请求；`#/logs` 的 16.5s 观察窗内产生 1 次 `/api/logs?` 自动请求，点击「暂停刷新」后 16s 内 0 次自动请求并显示「继续刷新」；390px `has_touch/is_mobile` 下媒体查询 `(pointer: coarse)` 为 true、`.ui-btn` 实测最小高度 40px、`.ui-btn-icon` 最小宽度 40px；无 console/page error。
- `web-vue/tests` 在本机 checkout 缺失，`npm run test:runtime` 未运行（与 1.9.80 相同）。

### Compatibility
- 无数据库迁移；排名默认值/响应字段不变；`sort` 由 1.9.80 后端支持，本版只接前端控件与 URL 状态。
- Logs 自动刷新仅页面可见且激活时轮询；切到后台/离开页面停止；手动刷新与分页/筛选逻辑不变。
- Dashboard 单飞只影响并发重建，不改变 TTL 到期后的重建行为和 JSON 结构；`/api/system/load` 的 `governor.history` 新增可选字段 `history_total` / `history_truncated`，消费方忽略未知字段即可；完整历史仍由 governor 端点提供。
- P2 的 Go gateway 批量 acquire 与旧 4 套皮肤统一**未在本版实施**：当前无热路径的 Python `acquire_lease` 调用方（网关 inflight/leases 仅 0–2），批量接口无收益；旧 4 套 palette 保留为兼容选项，不影响默认 Signal 主题。

## [1.9.80] 2026-12-18 13:45

### Added — 后台 API 文档
- **后端文档数据源**：新增 `api/api_docs.py`，在 `api/app.py` 注册 `GET /api/api-docs`（`require_admin` 鉴权）。端点读取 `request.app.openapi()`，由 `build_api_reference()` 规范化后缓存到 `app.state._api_reference_cache`（按 `app.version` 失效）；返回 `{version, generated_at, total, groups, methods, content_types, endpoints[]}`。
- **覆盖范围**：当前 OpenAPI 的 173 个操作 + 2 个 `include_in_schema=False` 的图片读取路由（`GET /images/{image_path}`、`GET /image-thumbnails/{image_path}`）= **175 个接口**，分 8 组（对外 API 12 / 登录与用户密钥 10 / 账号与号池 31 / 图片任务、图库与存储 33 / 代理与外部服务 26 / 日志、监控与概览 6 / 系统设置与运维 54 / 公共资源与其他 3）。Go gateway 内网端点（`/v1/lease/*`、`/v1/accounts/*`、`/v1/ops/summary`）与 SPA 静态路由不在 FastAPI OpenAPI 内，未列入本页。
- **每个 endpoint 字段**：`method` / `path` / `group` / `title` / `summary` / `description` / `auth{type,label,header,description}` / `content_types` / `parameters[]`（`name,in,required,type,description,default,example,enum`）/ `request_body{required,content_types,fields[],fields_truncated,example,notes}` / `responses[]`（status、description、content_types）/ `notes[]` / `curl`。`request_body.fields` 由 `_resolve_schema()` + `_field_rows()` 展开 `$ref`、`anyOf/oneOf`、数组与嵌套对象（最多 2 层、最多 80 字段并标记 `fields_truncated`）；`_FIELD_DESCRIPTIONS` 为常见字段补中文说明。
- **请求格式与鉴权**：`content_types` 直接取 OpenAPI `requestBody.content`；额外用 `_CURATED` 为 OpenAPI 无法声明的 raw-body 接口补齐——`POST /v1/images/edits` 与 `POST /api/image-tasks/edits` 同时支持 `multipart/form-data`（`image/images/image[]/images[]` 上传）与 `application/json`（`image_url/images` 引用），字段含 `prompt/model/n/size/quality/response_format/output_format/output_compression/stream`（任务接口强制 `client_task_id`）。`_auth_for()` 区分 `api_key`（/v1）、`admin`（多数 /api）、`identity`（`require_identity` 的 `/api/image-tasks*`、`/api/prompts`、`/api/third-party-apps`、`/api/model-catalog`）、`public`（`/auth/config`、`/files/{file_path}`、`/version`）、`optional`（`/auth/status`）与 `conditional`（`/auth/login`）。参数表中的 `authorization` / `x-api-key` 归并到 AUTH 区块，避免被显示成“可选参数”。
- **cURL 示例**：`_curl_example()` 生成 `curl -X <METHOD> "{{BASE_URL}}..."`，自动带 query/path 示例与 `Authorization`；JSON 用 `-d`，multipart 用 `-F`（不再手写无 boundary 的 `Content-Type: multipart/form-data` 头）。公开 API 示例（`/v1/images/generations`、`/v1/images/edits`、`/v1/chat/completions`、`/v1/responses`、`/v1/messages`、`/v1/search`、`/v1/editable-file-tasks*`、`/v1/ppt|psd/generations`、`/files/{file_path}`）与 `/auth/login`、`/api/accounts` 等提供中文标题、示例和调用说明；`/api/accounts` 的 `sort` 取值写进参数描述与 notes。
- **前端页面**：新增 `web-vue/src/api/apiDocs.ts`（类型 + `fetchApiReference()`）与 `web-vue/src/views/ApiDocs.vue`；路由 `web-vue/src/router/routes.ts` 增加 `/api-docs`（name `api-docs`，`meta.requiredCapability='admin_console'`）。`AppShell.vue` 在系统组增加「API 文档」导航、`routeTitleMap`/`routeEyebrowMap`（`DEVELOPER / API REFERENCE`）/`routeViewLoaders`；原 API 接口弹窗页脚新增「完整 API 文档」按钮。`SettingsIntegrationsPanel.vue` 的「常用接口」增加完整文档链接。
- **文档页交互**：175 条可搜索（匹配 method/path/title/summary/description/参数名/notes）、按方法（GET/POST/PUT/PATCH/DELETE）与分组筛选、接口列表 + 详情双栏；详情展示认证、请求格式、参数表、请求体字段/示例、响应状态、调用说明与 cURL。cURL 在浏览器端把 `{{BASE_URL}}` 替换为 `window.location.origin`、把 `{{ADMIN_TOKEN}}` 替换为当前登录密钥；`{{API_KEY}}` 保留占位并提示到「系统设置 → 用户密钥与额度」创建。支持复制路径/JSON/ cURL；390px 以下表格横向滚动、双栏单列化；`prefers-reduced-motion` 关闭骨架动画。
- **图标**：`web-vue/src/lib/localLucideIcons.generated.ts` 经 `npm run icons:generate` 增加 `lucide:refresh-cw`、`lucide:search`、`lucide:x`、`lucide:search-x` 等（`icons:check` 通过）。
- **测试**：新增 `tests/test_api_docs.py`（5 项：175 覆盖/字段完整、请求格式与字段、auth/参数顺序/sort 文档、公共与条件鉴权、端点 admin 鉴权与缓存）、`tests/test_credential_summary_swr.py`（SWR single-flight 与 LRU 容量）、`tests/test_account_list_sort.py`（9 种排序、过滤+分页、非法 sort 回退、epoch/ISO 解析）。

### Changed — 凭证汇总 SWR、上传长尾指标、账号排序 API
- **credential-summary 跨分钟冷扫描**（`api/accounts.py`、`services/account_credentials.py`）：`_decode_access_token_payload_cached` 8192→32768、`project_upstream_credential_availability_cached` 16384→32768（8.4k 账号×多分钟桶不再立即逐出）；`_credential_summary()` 超过 `_CREDENTIAL_SUMMARY_CACHE_TTL_SECONDS` 后立即返回旧快照（5s TTL），并用单飞（`_CREDENTIAL_SUMMARY_REFRESH_ACTIVE` + `threading.Lock`）后台线程调用 `_scan_credential_summary()` 刷新；`_CREDENTIAL_SUMMARY_GENERATION` 与 `account_service`/`cache_key` 校验防止过期刷新覆盖新数据。store version 变更（导入/删除/更新/刷新/快照重载）仍同步全量扫描，不返回旧计数。`tests/test_credential_summary_cache.py` 相应断言改为 SWR 后等待后台刷新。
- **Go 上传时延分位**（`gateway/internal/imagebed/stats.go`）：`UploadStats` 新增 `p50_ms`/`p95_ms`/`max_ms`/`samples`/`slow_60s`/`slow_120s`；`statsFinish()` 把每次完成耗时写入 `uploadDurationSampleCapacity=512` 环形窗口，`Stats()` 以 nearest-rank 计算分位（不改既有 started/completed/succeeded/failed/retries/coalesced/inflight/avg_ms/last_ms/total_ms/*_at/last_error）；`/v1/ops/summary` 的 `imagebed.uploads` 自动多出这些字段。`stats_test.go` 新增分位/慢计数与环窗口滚动测试。
- **账号列表服务端排序**（`api/accounts.py`）：`GET /api/accounts` 新增可选 `sort` 查询参数，`ACCOUNT_SORT_KEYS` 包含 `default`、`quota_asc`、`quota_desc`、`last_used_desc`、`last_used_asc`、`failures_desc`、`created_desc`、`created_asc`、`expires_asc`；`_accounts_page(sort=...)` 对完整过滤结果计算 `_account_sort_key()`（额度未知/无限排最后、缺失 exp 最后、failures 以最后使用时间破平）后分页；`default` 保留原有 `iter_account_window` O(page) 快路径，非法值回退 default，响应字段不变。该参数的后端已就绪，前端排序控件尚未在本版接入（后续版本）。

### Verification
- 后端全量：`pytest -q` → **1072 passed, 1 skipped**（含本版新增 11 项测试；跳过项为本地未构建 console assets 的既有用例）。
- Go：`go test ./...`（gateway）全部通过：`cmd/gateway`、`internal/imagebed`、`internal/scheduler`、`internal/upstream`。
- 前端：`npm run build`（`icons:check` + `tsc` + `vite build`）通过；`web-vue/dist` 生成 `ApiDocs-*.js`。`web-vue/tests` 目录在本机 checkout 缺失，`npm run test:runtime` 无法执行（非本次改动导致的 `MODULE_NOT_FOUND`）。
- 本地联调（`uvicorn api.app:create_app --factory :8000` + Vite `:5173`，Playwright 无头 Edge 159）：`/api/api-docs` 返回 175 接口 / 257KB JSON；页面 `h1` “API 文档”、首屏列表 175 项、默认选中 `POST /v1/images/generations`；搜索 `images/edits` 命中 2 项，详情含 `multipart/form-data` 与 `-F "image=@./input.png"`；GET 筛选 68 项；1440px / 390px 均无页面横向溢出、无 console/page error；移动端表格为容器内横向滚动。
- 合成 8,406 账号基准（本地脚本）：`_decode_access_token_payload_cached` 8192→32768 后，跨分钟 `_scan_credential_summary()` 约 189.5ms→45.9ms（本地合成，不含线上开销）。

### Compatibility
- 无数据库迁移；上传/重试/回退/网关租约策略未改；Go 指标为加法字段，旧消费方忽略未知 JSON 字段即可。
- `/api/api-docs` 为新增管理员端点；错误返回同 `require_admin` 约定（未认证 401 / 非管理员 403）。文档响应缓存按 app 实例与 `app.version`，重启或版本变化后首次请求重建。
- `credential-summary` 在 TTL 到期后的首次请求会先返回上一快照并在后台刷新（最多一个 TTL 秒的展示滞后）；任何账号存储版本变更立即同步重算，不等待后台线程。
- `sort` 为可选查询参数，不传或非法值行为与 1.9.79 完全一致；前端控件接入前不会影响现有账号页。

## [1.9.79] 2026-12-18 02:05

### Removed
- 删除 1.9.78 的 `editorial`（纸墨·头版）皮肤：`web-vue/src/styles/editorial.css`、`web-vue/src/lib/theme.ts` 的 `editorial` palette / `layout` / `badge` 元数据、`web-vue/src/main.ts` 的样式引入，以及 `web-vue/src/views/settings/SettingsOpsPanel.vue` 的布局预览卡与「全新界面」徽标；`AppShell.vue` 的主题菜单恢复为 5 项。
- `normalizePalette()` 对遗留的本地存储值 `theme-palette=editorial` 自动回退到 `default`，无需数据迁移。

### Changed — UI 架构重做为 Signal 控制台（默认皮肤）
- **默认皮肤 (`data-palette="default"`) 全量重构**：新增 `web-vue/src/styles/signal.css`（约 1.3k 行，作用域 `html[data-palette="default"]`）。方向为高密度运维控制台：墨蓝导轨侧栏 + 冷雾画布、发丝边框平面卡片、单一钴蓝动作强调色、IBM Plex Sans / JetBrains Mono 字阶；无渐变/玻璃/装饰光效。旧 4 套 palette（jade / aurora / sakura / obsidian）保留 `style.css` 原视觉，不在此作用域。
- **Token 体系**：`signal.css` 重定义 light/dark 语义 token（`--background/card/foreground/muted-foreground/border/primary/destructive`、`--tone-{success,warning,error,info}-*`、`--side-*`、`--chart-*`）；几何为 12px 面板 / 10px 分组卡 / 8px 控件 / 6px chip，统一 `--shadow-elevated` / `--shadow-floating`；面板内边距收敛到 1.25rem×1.35rem（移动端 1rem）。
- **字阶落地**：`web-vue/src/style.css` 的 Google Fonts 引入增加 IBM Plex Sans 400–700、JetBrains Mono 400–600（保留 Noto Sans SC 中文回退与 Noto Serif SC 供旧皮肤）；`signal.css` 把 Tailwind `text-xs/sm/base/lg/xl/2xl/3xl` 折到 10/11/12/13/15/17/22/26px 字阶，`.tabular-nums`/code 使用等宽，表单标签/eyebrow/kicker 统一 10px mono。
- **壳层**（`web-vue/src/layouts/AppShell.vue`）：`menuItems` 按 `navigationGroupByPath` + `navigationGroupOrder` 聚合为 `visibleMenuGroups`（总览 / 运营 / 系统），nav 模板由单层 `space-y-1` 改为 `.shell-nav-groups > .shell-nav-group > .shell-nav-group-items` 分组；新增 `routeEyebrowMap` / `currentPageEyebrow` 并在标题上方渲染 10px mono eyebrow。`aria-current` / `aria-busy` / capability 过滤 / 折叠 rail / 移动抽屉 / 路由进度 / 快捷键逻辑保持不变；侧栏宽 16rem→14.75rem（`theme.ts`）。
- **组件覆盖**（`signal.css`）：`.ui-btn*`、`.ui-input-*`/textarea/select/`.ui-select-trigger`、`.ui-meta-chip`/`.ui-badge`、`.ui-segmented*`、`.ui-menu-*`、modal/drawer/tooltip/toast、表格表头/行态；Dashboard KPI 及中性化图标瓦片、运行环境面板、账号摘要卡 / 选择条 / 表格行、`metric-strip-*`、监控 `monitor-metric-group/cell`、图库卡、Studio 历史/主面板/输入壳/消息气泡、Proxy `form-section`/`proxy-node-summary-card`、设置与 palette picker、登录页（墨蓝图格画布 + 16px 白卡），及 390px/1024px/1440px 响应式与 `prefers-reduced-motion`。
- **登录页**（`web-vue/src/views/Login.vue`）：header 区新增 `login-brand-mark` 图标瓦片与 `login-eyebrow`（`QINGMENG · CONTROL PLANE`）；表单/登录逻辑未改；两个新类的基础样式对所有 palette 生效，默认皮肤在 `signal.css` 中细化。
- **设置页**（`web-vue/src/views/settings/SettingsOpsPanel.vue`）：恢复 5 张 palette 卡片并加 `.palette-picker` / `.palette-picker-grid` / `.palette-card` / `.is-active` 样式钩子；文案说明默认「信号台」为新控制台、其余 4 套保留旧视觉；`theme.ts` 的 default 元数据改为 `信号台 · 默认` / 新描述 / swatches `#0c1523,#f3f5f8,#2557d6` / `sidebarWidth: 14.75rem`。
- **图表主题**（`web-vue/src/lib/chartTheme.ts`）：新增 `isSignalPalette()` / `cssVar()` / `getSignalTextStyle()` / `getSignalTooltipConfig()` / `signalModelPalette`；`getModelColor()` 在 Signal 下把已知模型按原 palette index 重映射到 10 色数据序列（未知模型按 hash），避免撞色；`getLineChartTheme()` 与 `getPieChartTheme()` 从 `--chart-axis/--chart-grid/--chart-tooltip-*` 解析轴/网格/tooltip/饼标签配色并随 light/dark 变化；非默认 palette 仍走旧逻辑。
- **对比度修复**（`signal.css`）：`text-muted-foreground/40..80` 统一解析为实色 muted token；`.text-emerald-600` 等状态文字工具类映射到 `--tone-*-strong`；`account-summary-card__value` 的 scoped tone 颜色改用 tone token。修复前 `design_audit` 报 Accounts 13 项 / Settings+Theme 7 项 WCAG AA 失败（最差 2.69:1）；修复后启用文本 0 项。
- 新增设计文档 `docs/design/signal-ui.md`、更新日志规范 `docs/CHANGELOG_STYLE.md` 与仓库约定 `AGENTS.md`；自本版起 CHANGELOG 以开发视角撰写。

### Verification
- 前端：`npm run build`（icons:check + tsc + vite build）通过。
- 后端全量回归（本轮无 Python 业务代码改动）：`pytest -q` → **1061 passed, 1 skipped**。
- `design_audit`（渲染快照，Dashboard / Accounts / Settings·Theme，1440px 与 390px）：高严重度 contrast 违规 0；单页文本字号数由 13–15 降至 8–9。剩余 medium：spacing-grid（旧组件 Tailwind rem 步进）、palette 数量（状态色 + 图表 + 旧 palette 色点）、tap-target（仅 `sr-only` 自定义 checkbox 与 13px 原生 checkbox，label 提供点击区）；边界与取舍记录在 `docs/design/signal-ui.md`。
- 无头 Edge/CDP 实机回归（`http://127.0.0.1:5173` 代理线上 API）：1440px 浅/深色 + 390px 的 Dashboard / Accounts / Logs / Monitor / Gallery / Studio / Proxy / Settings / Login；侧栏 rail 折叠（60px、标签隐藏）、移动抽屉（宽 233px、三组导航）、palette 卡片切换 default→jade→default、`theme-palette=editorial` 自动回退 default、图表在 Signal 下的 light/dark token 生效；无 JS 异常。
- 线上（部署后）：`/version` → `1.9.79`，UI 资源 hash 更新；无 ERROR/Traceback，业务指标正常。

### Compatibility
- 仅前端改动：未改后端 API、数据库、上传/重试策略或 Go gateway。
- 默认 palette id 仍为 `default`（仅 label/描述/宽度/视觉变更）；4 套旧 palette 可选且行为未变。
- 主题切换 API（`getStoredPalette` / `applyPalette` / `setStoredPalette`）、`theme-mode`、storage key 不变；旧值 `editorial` 由 `normalizePalette()` 回退，无需迁移脚本。
## [1.9.78] 2026-12-18 00:35

全新「纸墨 · 头版」界面风格（布局级重构，非换色）：报头式顶栏导航 + 编辑风视觉体系，并升级界面主题切换器。

### 背景
- 需求：重新开发一个全新的 UI 风格（不要换色型），并接入界面主题切换界面。
- 原有 5 套 palette 主要在配色、圆角、字体和局部描边上做差异，导航仍是左侧栏 + 内容区的同一套结构，缺少布局级变化。

### 改动
- **新增第 6 套界面「纸墨 · 头版」**（`web-vue/src/styles/editorial.css`，palette id `editorial`；仅作用于 `html[data-palette="editorial"]`，不影响其余 5 套）：
  - 桌面端改为**报头式顶栏布局**：左侧品牌 + `01~08` 序号导航 + 右侧版本/退出区，吸顶并带 2px 墨线；移动端保留抽屉导航，仅应用新视觉。
  - 视觉语言：暖纸底 + 极淡格纹、墨色 1px 边框、2px 小切角、4~5px 硬投影、朱砂红（浅色）/ 余烬橙（深色）强调；衬线大标题、等宽数字与字段标签、账本式表格（大写等宽表头 / 细墨分隔线 / 朱砂细边选中态）、印章式 KPI 图标与 chip、方形按钮、纸页式登录卡。
  - 覆盖主要页面与控件：Dashboard KPI/运行环境/图表容器、Accounts 凭证摘要卡/工具栏/表格行、Logs 指标条/表、Monitor 指标分组/详情抽屉、Gallery 卡片/指标条、Studio 会话栏/主面板/输入区、Proxy 表单/节点卡、Settings、登录页，以及弹窗、抽屉、菜单、tooltip、toast、分段控件、输入框、按钮、表格等；支持浅色与深色（墨夜版）。
- **界面主题切换器升级**（`web-vue/src/views/settings/SettingsOpsPanel.vue`）：设置 → 智能调度与维护 → 界面主题；由 5 列改为 3 列卡片，每张卡新增**布局迷你预览**（侧栏式 / 报头式）、当前标记；新皮肤带「全新界面」徽标；文案同步说明新增报头式布局。
- **主题元数据与入口**：`web-vue/src/lib/theme.ts` 增加 `editorial`（纸墨 · 头版）及可选 `layout`/`badge` 字段；`AppShell.vue` 的顶栏主题菜单显示「纸墨 · 头版 · 全新界面」，选中后即时切换并持久化；`main.ts` 引入新样式表。
- 未改后端接口、号池/上传策略、图床或现有 5 套皮肤样式。

### 验证
- 前端：`npm run build`（icons:check + tsc + vite build）通过。
- 无头 Edge 实测：1440×1000 浅色/深色 Dashboard、Accounts、Logs、Monitor、Gallery、Studio、Proxy、Settings、Login 正常；390×844 移动端正常；顶栏主题菜单与设置页卡片均可一键切换到「纸墨 · 头版」，`data-palette`/`theme-palette` 持久化，切回默认及其他皮肤后原界面不变。
- 后端回归：全量 pytest **1061 passed / 1 skipped**（本轮无 Python 业务逻辑改动）。
## [1.9.77] 2026-12-17 21:45

号池框架优化：令牌刷新单行持久化（降低账号锁竞争）+ Go 网关批量账号同步 + 优雅关闭。

### 背景（运行观察）
- 白天高峰账户锁 `account_lock_slow` 累计 82 次、max_wait 1.5s，`blocked_by` 多为 `_apply_refreshed_tokens`：AT 续期成批刷新时每个令牌都在全局账号锁内调用 `_save_accounts()`（O(pool) 差异计算 + 写出所有脏运行字段 + DB 事务），47 个续期请求会连续占锁。
- 启动/全量同步时 Python 通过 `sync_accounts` 对 8,406 个账号逐个 POST `/v1/accounts/upsert`（耗时长且 gateway 逐条写 PG）；Go 网关无 SIGTERM 优雅关闭（部署时在途请求/流直接断开）。
- 当天 11:10~16:30 外网拥塞事件中 pending 峰值 102、gave_up 少量；已由 1.9.72/74 积压跳过+本地回退兜底，无调用级失败；16:30 后恢复，未改上传重试策略。

### 改动
- **Python 令牌刷新持久化单行化**（`services/account_service.py`）：`_apply_refreshed_tokens` 改用 `_save_refreshed_account_locked()`，只 upsert 当前刷新/轮换后的账号行（轮换时删除旧 token 行），不再为单个续期做全池 diff 与脏行扫库；存储 revision 冲突仍按原有 CAS/凭证代际校验处理；其它脏运行行留给下一次常规保存。新增 2 个测试（轮换仅写目标行、不扫其它脏账号；同 token 刷新单行 upsert + 重载校验）。
- **Go 批量账号同步**：`store.UpsertMany`（pgx.Batch 单往返）+ `POST /v1/accounts/upsert-batch`（`{"accounts":[...]}`，单批最多 1000，跳过空 token，返回 ok/upserted/changed/skipped，DB 失败 500）；Python `sync_accounts` 改为每 200 个账号一次批量请求，批量接口失败/旧网关时逐条回退 `/v1/accounts/upsert`；批间 sleep 50ms→10ms；全量同步 8,406 HTTP 调用→43；`gateway_sync_done` 日志增加 elapsed_ms 便于核对。新增 4 个 Python 测试（单批、分片、回退、回退失败计数）与 3 个 Go 批量 upsert 用例。
- **Go 网关优雅关闭**（`gateway/cmd/gateway/main.go`）：SIGTERM/SIGINT → `srv.Shutdown` 限时排空（`GATEWAY_SHUTDOWN_TIMEOUT_SECS`，默认 8s、范围 1~30s），同时取消租约 sweeper 与看门狗 context；超时强制 Close；正常退出打印 `gateway: stopped cleanly`。新增 `serveAndWait`/`shutdownTimeoutFromEnv` 与 3 个测试（在途请求完成、取消即停、超时参数校验）。
- 测试：全量 pytest **1061 passed / 1 skipped**；`go vet ./...`、`go test ./...` 全绿（Go 新增 6 个用例）。

### 验证
- 上线后：启动日志 `gateway_sync_done` 的 elapsed_ms（预计 8,406 账号批量同步降至 ~1s 级）、`gateway: listening` 后即可服务；手动 POST `upsert-batch` 空批返回 ok；账号 8,406 tracked/ready 一致；观察峰值 `account_lock_slow` 是否下降（下次 AT 续期批次）；部署重启日志出现 `gateway: shutdown requested` / `stopped cleanly`（若容器重建可查旧日志或下一次重启）；业务/图床/监控指标无回归。

### 边界
- 令牌单行持久化不改变内存状态与租约迁移；未持久化的其它运行字段仍由常规保存路径写入（与既有语义一致）。
- 批量 upsert 保留旧接口；Python 对批量失败自动逐条回退，兼容旧网关。
- 优雅关闭窗口默认 8s（Docker 默认 10s 停服宽限）；长 SSE/上传超过窗口会被强制断开，由既有重试/回退机制兜底。

## [1.9.76] 2026-12-17 00:35

glibc 内存分配器调优 + 定时 malloc_trim：抑制图像大缓冲导致的 RSS 虚高。

### 背景（00:00 巡检发现）
- 1.9.75 降线程后（136 线程）uvicorn RSS 仍从 449MB（21:58 重启）→ 1.24GB（23:00）→ 2.06GB（00:01），容器 2.04GB；同期 158 次图床上传（2~30MB 缓冲）、12/16 共 2,559 笔；线程数稳定。
- 内存映射分析（host `/proc/<pid>/smaps`）：2.0GB 匿名私有脏页、1,128 个映射，含多个 50~120MB 匿名块 + 211MB heap；判断为 glibc 动态 `M_MMAP_THRESHOLD` 放大后大图缓冲落入线程 arena 堆、释放后不回 OS 的碎片滞留（非单一对象泄漏）。
- 容器内对照实验（8 线程 × 25 次 8MB 分配/释放）：默认 RSS 76MB；`mallopt(M_MMAP_THRESHOLD=128KB, M_TRIM_THRESHOLD=128KB, M_ARENA_MAX=4)` 后仅 11MB。

### 改动
- 新增 `utils/glibc_memory.py`：
  - `configure_allocator()`：Linux/glibc 下设置 `M_MMAP_THRESHOLD=128KB`、`M_TRIM_THRESHOLD=128KB`、`M_ARENA_MAX=4`（非 glibc / 非 Linux 安全 no-op，不抛异常）。
  - `trim_malloc()` 调用 `malloc_trim(0)` 归还空闲 arena 页；`start_memory_trim_scheduler(stop_event, interval_seconds=60)` 起守护线程（环境变量 `QINGMENG_MALLOC_TRIM_INTERVAL_SECS` 可调，`<=0` 关闭）。
- `api/app.py`：`create_app()` 启动即调用 `configure_allocator()` 并记录 `memory_allocator_configured`；lifespan 启动 `malloc-trimmer` 线程、关闭时 join。
- 测试：新增 3 个用例（跨平台安全 / diagnostics、trim 调度启停、禁用方式）；全量 pytest **1055 passed / 1 skipped**（1.9.54~1.9.76 累计 +163）。

### 验证
- 上线后：启动日志应出现 `memory_allocator_configured`（mmap_threshold / trim_threshold / arena_max 均为 true）；重启 RSS 约 450MB，持续上传后增长应显著低于此前（2h 内 450MB→2.06GB）；后续巡检对比 RSS 与线程；业务链路不受影响。

### 边界
- 仅 Linux glibc 生效；其他平台自动 no-op。
- 参数可通过环境/常量调整；如 glibc 版本不支持某 mallopt 参数，对应项为 false 但不影响其他项。
- 不改变业务缓存/对象生命周期；如未来确认仍有真实对象泄漏，再做针对性修复。

## [1.9.75] 2026-12-16 22:20

后台接口 gzip 压缩 + 监控列表紧凑投影；线程/内存参数优化（512→64 / 64→32）。

### 背景（审计发现）
- 管理接口全部未压缩：`/api/monitor/realtime` 实测 **803KB**（80 recent + 50 slow，每条约 5.9KB：presentation 2.4KB 其中 slow_metrics 1.96KB、images 1KB、timings 0.57KB、metrics 0.55KB…），监控页每 10s 轮询；`/api/logs?limit=200` 328KB；`/api/accounts?page_size=100` 178KB；`/api/dashboard` 29KB。
- uvicorn 进程 RSS 达 2.9GB、**596 个线程**：其中 490 个 `account-job-worker`（`account_check_workers=512`，但批量刷新/同步 max_active=16、批量检查=32，实际最多用 32 个），64 个 image-task、16 个上传、8 个 genbox 等；大量空闲线程带来内存碎片与调度开销。
- 监控列表 UI 只渲染少量字段（call_id/endpoint/model/status/时间/账号 + presentation 摘要），详情已有独立记录接口 `/api/monitor/realtime/{call_id}`。

### 改动
- **Python 管理接口 gzip**：新增 `api/http_compression.py` 的 `AdminGZipMiddleware`（仅 `/api/*` JSON/text、有 Content-Length 且 ≥1KB 才压缩，gzip level 5；重写 content-length 并追加 Vary；`/v1/*`、SSE、ZIP/图片/流式下载保持原样）；`api/app.py` 注册；新增 7 个单测。
- **监控紧凑投影**：`services/monitor_view.py` 新增 `build_monitor_list_view`（列表记录仅保留 8 个标量字段 + presentation；recent/active 去掉 slow_metrics（置 []）；slow 保留 slow_metrics；丢弃 summary/window/metric_labels 等详情段）；`/api/monitor/realtime?compact=1` 返回紧凑视图（独立 2s TTL 缓存；默认不带参数行为不变，详情接口不变）；前端 `monitorApi.realtime()` 改用 `compact=1`；新增 3 个单测。
- **运行时参数**（已通过设置 API 生效）：`account_check_workers` 512→64（线程 596→170，CPU 约 25~33%→约 11%）；`image_task_workers` 64→32（随重启生效）；`worker_threads` 等未动。
- 测试：全量 pytest **1052 passed / 1 skipped**（1.9.54~1.9.75 累计 +160）；前端 `npm run build` 通过。

### 验证
- 上线后测量：`/api/monitor/realtime?compact=1` 原始大小（预计 788KB→约 180KB）+ gzip 后（预计 <30KB）；`/api/accounts?page_size=100`、`/api/logs?limit=200` gzip 后大小；监控页刷新耗时；重启后线程数（预计约 140）与 RSS（预计从 2.9GB 回落至约 1GB 级）；业务链路（/v1 图片、/api/system/load、new-api）不受影响。

### 边界
- gzip 仅作用于 `/api/*` 有 Content-Length 的 JSON/text 响应；流式/二进制/`/v1/*` 不压缩。
- 紧凑列表仅用于监控页轮询；直接 API 调用默认仍返回完整视图，详情接口始终完整。
- `account_check_workers` 降至 64：批量刷新/同步上限 16、批量检查上限 32，仍有余量；若未来有 >64 并发任务需求可再调高（线程按需扩缩）。

## [1.9.74] 2026-12-16 20:35

URL 等待年龄判定排除在途上传：大图慢传不再误触发本地回退。

### 背景（20:00 观察）
- 19:52~19:58 出现 10 次 `imagebed_url_wait_skipped_backlog`：当时 pending 仅 2~12、worker=16，但最老“未尝试”项年龄 116~331s；实际是 1 个 4.2MB 大图正在上传（in-flight，`imagebed_attempts` 在上传失败前一直为空），被 1.9.73 的年龄判定误判为“未尝试积压”，导致同批新请求提前回退本地 URL；随后另有 1 笔 4.35MB 上传超过 120s → `imagebed_url_wait_timeout` + fallback。
- 1.9.73 已排除 attempts≥1 的重试项；本次把**正在上传（in-flight）**的项也排除出年龄统计。

### 改动
- `_wait_for_imagebed_remote`：读取 `_imagebed_upload_inflight` 快照；年龄只统计「pending 且 attempts 为空 且 不在 in-flight」的项（真正排队等待的项）；在途慢传不再触发跳过；pending 数量判定不变（> max(8, workers)）。
- 测试：新增 1 个用例（在途大图不触发年龄跳过）；既有 1.9.72/73 用例保持通过。

### 验证
- 全量 pytest：**1042 passed / 1 skipped**（1.9.54~1.9.74 累计 +150）；Go 与前端未改。
- 上线后：大图上传期间不应再出现 `skipped_backlog`（除非 pending > 16 或确有未尝试排队项 > 90s）；URL 等待恢复 120/240s 正常窗口。

### 边界
- 仅调整跳过条件；上传、重试、回退、索引与清理策略不变。

## [1.9.73] 2026-12-16 17:05

细化 URL 等待的积压判定：按 worker 容量放行，重试中的旧项不再长期禁用图床等待。

### 背景（16:45 恢复期观察）
- 16:45 上传链路已恢复：15 分钟 `upload_done=126`、`pending 108→9`、最新 5 张重新全为 imagebed；但 pending 中仍有 1 个 15:33 的旧项（`imagebed_attempts=3`）→ `oldest_pending_secs` 持续 >90s，导致 `imagebed_url_wait_skipped_backlog` 仍每请求触发（15m 19 次），新请求继续被强制回退本地 URL，即使上传已恢复。
- 根因：1.9.72 用「pending > 8 或最老 pending > 90s」判定积压；少量已进入重试（attempts ≥ 1）的历史遗留项会长期满足年龄条件；且固定 8 未考虑 16 worker 的并发容量。

### 改动
- `services/image_storage_service.py` `_wait_for_imagebed_remote`：
  - 积压上限改为 `max(IMAGEBED_URL_WAIT_BACKLOG_MAX, imagebed_upload_concurrency)`（线上 16 worker → 16；默认 4 → 8）：队列不超过 worker 容量时仍正常等待 URL；
  - 年龄判定只统计**尚未尝试**（`imagebed_attempts` 为空/0）的 pending 项；已进入重试的旧项不再触发跳过，避免链路恢复后仍长期强制本地 URL；
  - `imagebed_url_wait_skipped_backlog` 事件的 `pending` / `oldest_pending_secs` / `limit_pending` 语义同步更新。
- 测试：新增 2 个用例（worker 容量 16 时 9 项排队仍等待；旧的重试中项不触发跳过）；既有 1.9.72 用例保持通过。

### 验证
- 全量 pytest：**1041 passed / 1 skipped**（1.9.54~1.9.73 累计 +149）；Go 与前端未改。
- 上线后：pending 9 且 worker=16 时应恢复 URL 等待（`imagebed_url_wait_skipped_backlog` 停止、`imagebed_url_wait_done` 出现、最新图重新为 imagebed）；仅当队列超过 worker 容量或出现长期未尝试积压时才跳过。

### 边界
- 仅调整跳过条件；上传、重试、回退、索引与清理策略不变。
- 重试中的旧项仍会继续按 30/120/300s 重试直至成功或放弃（4 次上限），不会因为不再触发跳过而被丢弃。

## [1.9.72] 2026-12-16 16:35

上传队列积压时跳过 URL 等待，优先返回本地原图（外网链路拥塞保护）。

### 背景（16:00 高峰实测）
- 外网链路（运营机 → 武汉 HTTPS 上传）严重拥塞：1.3MB 上传 60s 超时（约 13KB/s）；同时段 SFTP 1.3MB 仅 1.6s、健康探测 0.49s、武汉本地上传 5.2MB 0.26s、下载 >500KB/s → 非服务/代码问题；临时测试 8080/8443 端口同样慢（非端口 QoS），已还原 nginx/UFW。
- 结果：网关上传 avg=119s、last=231s、failed=54、retries=56；Python fallback 22 次/15m（gateway 320s 读超时）；`imagebed_url_wait_timeout` 10 次/15m；pending=37；new-api 15m avg=214.5s、≥120s=21/28、max=536s。

### 改动
- `services/image_storage_service.py`：
  - 新增 `IMAGEBED_URL_WAIT_BACKLOG_MAX = 8`、`IMAGEBED_URL_WAIT_BACKLOG_AGE_SECS = 90`。
  - `_wait_for_imagebed_remote` 开头检查上传队列：若 pending 数 > 8 或最老 pending 已等待 > 90s，则**立即返回当前条目（本地 URL 回退）**并记录 `imagebed_url_wait_skipped_backlog`（pending / oldest_pending_secs / limits），不再等 120/240s；后台上传继续，成功后索引仍会更新为图床 URL；积压恢复（pending ≤ 8 且最老 < 90s）后自动恢复正常等待；超大图（1.9.71）与压缩判断保持优先。
  - 上传重试 / 回退 / 超时策略不变。
- 测试：新增 3 个用例（pending 超限跳过、最老 pending 超时跳过、积压恢复后正常等待/超时）；既有 URL 等待与超大图测试保持通过。

### 验证
- 全量 pytest：**1039 passed / 1 skipped**（1.9.54~1.9.72 累计 +147）；Go 与前端未改。
- 上线后：积压期间新请求应立即返回本地 URL（无 120/240s 等待），`imagebed_url_wait_skipped_backlog` 出现、`imagebed_url_wait_timeout` 归零、new-api 15m avg / ≥120s 显著回落；pending 仍由后台 worker 继续上传/重试，链路恢复后恢复图床 URL。

### 边界
- 仅在积压/超龄时跳过等待；正常负载（pending ≤ 8 且新鲜）仍按 120/240s 等待图床 URL。
- 跳过仅影响本次响应的 URL 选择；上传、重试、索引更新、清理策略均不变，原图本地完整保留。

## [1.9.71] 2026-12-16 13:35

超大原图（> 图床 32MiB 上限）快速本地回退，不再白等 240s 并空转 4 轮重试。

### 背景（高峰实测 12:48~12:58）
- 4K 原图（`imagebed_delivery_max_edge=0` 原图直传）达 29~33.6MiB：33.5MiB / 33.6MB 两张超过 PHP 图床单文件上限 33,554,432 字节，网关与 PHP 回退均返回 HTTP 413；另一张 30.6MB 上传超时（网关 320s）→ URL 等待 240s 后回退本地并后台重试。
- 结果：请求被迫等待 120/240s 才拿到本地 URL；超大图（>32MiB）被永久 413 拒绝却仍按 30/120/300s 重试 4 轮，`pending` 滞留且占用上传 worker；本地原图始终保留，无数据丢失。

### 改动
- `services/image_storage_service.py`：
  - 新增 `IMAGEBED_MAX_UPLOAD_BYTES = 32 * 1024 * 1024`（对齐 PHP `IMAGE_BED_MAX_BYTES` 默认值；图床 health 也返回 33554432）。
  - `_wait_for_imagebed_remote`：当交付副本即原图（`imagebed_delivery_max_edge <= 0`）且条目大小超过上限、无 `remote_url` 时立即返回（记 `imagebed_url_wait_skipped_oversized` INFO），不再等待 120/240s；开启压缩时（`max_edge > 0`）仍正常等待（压缩后可能低于上限）。
  - `_process_imagebed_upload`：交付副本超过上限时直接判定永久失败（`give_up=True`，不请求网关/PHP、不排重试），索引置 `imagebed_failed=true / storage=local / local=true`，保留本地原图；`_record_imagebed_upload_failure` 新增 `give_up` 参数。
  - 重试预算 / URL 等待策略 / 压缩设置均不变；仅跳过确定不可能成功的上传。
- 测试：新增 3 个用例（异步上传超限立即放弃且不请求网关/PHP；原图直传超限时 URL 等待立即返回；开启压缩时仍等待）。

### 验证
- 全量 pytest：**1036 passed / 1 skipped**（1.9.54~1.9.71 累计 +144）；Go 与前端未改。
- 上线后：下一张 >32MiB 原图应立刻返回本地 URL（无 240s 等待、无 gateway/fallback 请求、无重试），索引无 pending 残留；正常尺寸上传不受影响；观察 `imagebed_url_wait_skipped_oversized` 与 pending 归零。

### 边界
- 上限常量按 PHP 默认 32MiB；若未来调整 PHP `IMAGE_BED_MAX_BYTES`，需同步该常量（或从 health `max_bytes` 读取）。
- 仅替换本地 URL 回退时机与永久失败判定，不改变压缩/保留/清理规则。

## [1.9.70] 2026-12-16 11:20

修复图床 Go 客户端 HTTP/2 单连接拥塞：并发大图上传与健康探测不再互相拖死。

### 背景（高峰实测，10:35~11:05）
- 流量升至约 148 笔/h 后，网关图床上传变为 150~320s/张（avg 117s、inflight 14、failed 14、retries 15）；15 分钟内 `imagebed_url_wait_timeout` 43 次，请求回退本地 URL；看门狗 `imagebed_health_degraded` 连续失败 13~15 次（15s 超时）。
- 同时段从同容器用 curl 新建连接上传同一 2.1MB 图片仅 **4.2s**、health 0.54s；武汉机负载 0.05、内存 1.3G/16G、PHP-FPM 34/150、磁盘 9%、网卡 rx 峰值 >1MB/s。说明不是图床或带宽故障，而是 Go 客户端把并发上传与健康探测都复用到**一条 HTTP/2 连接**，在并发大 POST 下被 nginx HTTP/2 流控拖慢/饿死（同连接上的 health 也被拖到 15s 超时）。
- Python 侧回退 PHP 上传（HTTP/1.1）正常，因此用户请求通过本地 URL 回退仍成功（monitor sr=100%），但耗时被拉长。

### 改动
- `gateway/internal/imagebed/client.go`：`NewClient()` 关闭 HTTP/2（`ForceAttemptHTTP2=false` + 空 `TLSNextProto`），改走 HTTP/1.1 连接池（每主机最多 32 空闲、总 64 空闲）；并发上传各用独立 TCP 连接，健康探测不再与上传共享单连接；保留 10s dial / 15s TLS 超时等配置，并注释记录本次实测数据。
- `client_test.go` 新增 `TestNewClientDisablesHTTP2ForUploadIsolation`（断言 h2 关闭与连接池容量）。
- Python 与前端无改动。

### 验证
- 全量 pytest：**1033 passed / 1 skipped**；Go `internal/imagebed` 测试通过、`go vet` 通过。
- 上线后验证：`imagebed_gateway_upload_done` 耗时回落（预期 ~5~20s）、`uploads.inflight` 清零、`imagebed_url_wait_timeout` 归零、watchdog `last_probe_ok=true`；再用压测确认上传/租约正常；观察高峰 `≥120s` 与 `avg` 回落。

### 边界
- 关闭 h2 后单主机最多 32 个空闲 HTTP/1.1 连接（活跃连接不受限）；上传并发很高时会多占少量本机 TCP 连接，量级可控。
- 不改变上传超时/重试/URL 等待策略；图床真实不可用时仍按原超时与 PHP 回退逻辑处理。

## [1.9.69] 2026-12-16 09:05

本地保留清理后联动裁剪图床索引，消除保留期边界死链。

### 背景
- 1.9.67 裁剪只删除 `local=false` 的过期 imagebed 行；1.9.68 上线后发现 12 条 12/15 08:05~08:10 的旧图：图床清理时本地副本仍在（24h 保留未到）→ 被保留；随后本地 24h 清理删掉本地副本 → 变成 imagebed-only 死链，需等下一次图床清理（约 1h）才清掉。
- 根因：本地图片保留清理与图床索引裁剪没有联动。

### 改动
- `services/image_service.py` 新增 `_prune_imagebed_index_after_local_cleanup()`：本地清理（`cleanup_image_retention` 与 `cleanup_expired_images`）完成后，若当前存储模式为 `imagebed` 且 `imagebed_retention_hours > 0`，调用 `prune_expired_imagebed_index(retention_hours)`；有删除时记 `imagebed_index_prune_after_local_cleanup` INFO；失败仅 debug，不影响清理结果。
- 测试：新增 1 个用例（imagebed 模式触发；local 模式 / retention=0 不触发）。

### 验证
- 全量 pytest：**1033 passed / 1 skipped**（1.9.54~1.9.69 累计 +141）；Go 与前端未改。
- 上线后：本地清理（24h 保留）执行后旧图床死链立即被裁剪；配合 1.9.67/1.9.68，图库索引只保留有效条目（本地 24h + 图床 10h 内），旧图链接回退本地 URL。

### 边界
- 仅在 imagebed 模式且 retention>0 时触发；联动只裁剪索引行，不再删除文件。
- 边界宽限仍为 30 分钟（与 1.9.67 一致）。

## [1.9.68] 2026-12-16 08:50

图库旧图链接回退：图床已过保留期但本地副本仍在时改用本地 URL。

### 背景
- 1.9.67 清理后索引 2,194 项：`imagebed+local` 1,767（本地 24h 回退副本）+ `local-only` 427；其中约 1,415 项创建于 10h 前（PHP 图床已按 10h 保留删除远端文件），但 `list_items` 仍优先返回 imagebed 远程 URL → 图库旧图链接 404（本地副本尚存）。
- 本地图片保留 24h，因此 10~24h 窗口内应回退本地 `/images/...`。

### 改动
- `list_items`：读取 `imagebed_retention_hours`；对「imagebed 远程 URL 且 `local=true` 且非 pending 且 `created_at < now - retention - 30min`」的条目返回本地 `_public_url`；R2 条目、local-only、pending、保留期内的图床条目保持原逻辑；`retention=0` 时禁用回退。
- 测试：新增 2 个用例（过期回退 / 新鲜保留 / R2 / 本地 / 待上传不受影响；retention=0 禁用回退）。

### 验证
- 全量 pytest：**1032 passed / 1 skipped**（1.9.54~1.9.68 累计 +140）；Go 与前端未改。
- 上线后验证 `/api/images` 中 >10h 的 imagebed+local 条目 URL 变为 `/images/...`，近期条目仍为 `image.317ak.com`；旧图链接可正常打开。

### 边界
- 回退判定基于 `created_at` + retention + 30min 宽限；若容量清理（`max_mb`）提前删除远端，仍可能短暂保留远程 URL 至创建时间超过保留期；本地 24h 清理后条目按既有本地清理逻辑处理。

## [1.9.67] 2026-12-16 08:35

图库索引陈旧条目清理：图床清理后同步裁剪死链。

### 背景（线上实测）
- 图库索引 10,995 项（11MB），其中 imagebed-only 8,801 项；PHP 图床 10h 保留清理后只剩 ~306 张图片，但索引从不删除对应行 → 图库出现大量死链、`total` / `total_size_bytes` 虚高（10,964 项 / 15GB，实际 ~306 张 / 725MB），且列表耗时与索引体积随天数增长。
- 本地 24h 保留原图 2,194 张（索引 `local=true` 2,194，与磁盘一致）；imagebed 资源按 10h 清理。

### 改动
- `ImageStorageService.prune_expired_imagebed_index(retention_hours, grace_minutes=30)`：删除满足「`imagebed=true` 且 `local=false` 且非 pending 且 `created_at < now - retention - grace`」的索引行；保留本地回退副本、待上传、宽限期内条目与本地资源；持久化并返回删除数。
- `imagebed_cleanup` 在 `retention_hours > 0` 且清理成功后调用（best-effort，失败只记 `imagebed_index_prune_failed`，不影响清理结果）；有裁剪时在返回/日志追加 `index_pruned`（无裁剪时保持旧结构，兼容既有调用与测试）；`imagebed_scheduled_cleanup_done` 同样仅在 >0 时追加 `index_pruned`。
- 测试：新增 2 个用例（旧 imagebed-only 裁剪、grace / 本地回退 / pending / 坏时间保留、持久化与幂等、retention=0 / 空索引）；既有清理测试保持通过。

### 验证
- 全量 pytest：**1030 passed / 1 skipped**（1.9.54~1.9.67 累计 +138）；Go 与前端未改。
- 上线后触发一次手动清理验证：索引条目应从 ~10,995 降到 ~2,500（本地 24h 副本 + 近 10.5h 图床条目），`/api/images` 的 `total` / `total_size_bytes` 与图床实际一致，列表延迟进一步下降；`imagebed_scheduled_cleanup_done` 出现 `index_pruned`。

### 边界
- 裁剪依据 `created_at` + retention + 30min 宽限（覆盖上传延迟）；刚过保留期但仍在宽限内的死链最多短暂保留至下次清理。
- 仅裁剪 imagebed-only 行；本地副本按 24h 图库保留策略处理；tags 文件不主动清理（按路径，量极小）。
- 手动清理接口响应模型不含 `index_pruned`（只保留既有字段）；内部结果/日志可见。

## [1.9.66] 2026-12-16 08:15

网关账号池裁剪：同步后清理陈旧账号，消除失效 token 租约与旁路窗口。

### 背景（线上观察，07:38 压测）
- 8 并发图片压测成功 8/8，但期间触发 `gateway_auth_bypass_open`（120s）：网关 `tracked=41,655`，本地号池仅 8,407 → 约 3.3 万个历史/轮换后的旧 token 长期留在 `gw_accounts`（`sync_accounts` 只 upsert 不删除）。
- 网关因此可能租到已吊销 token → `auth_invalid` 尝试 → 触发旁路窗口；旧 token 也污染索引并干扰租约观测。

### 改动
- **Go**：
  - `store.RetainUpdatedBefore(ctx, cutoff)`：删除 `gw_accounts.updated_at < cutoff` 的行并返回被删 token。
  - 新增 `POST /v1/accounts/retain`（Bearer，`{"updated_before": RFC3339}`）：校验时间格式且必须早于当前至少 30s（防误删正在同步的池）；删除 DB 行并从调度索引 `Remove`；返回 `{ok, removed, scheduler_removed, updated_before}`；未配置 store 返回 503。
  - 单测覆盖鉴权 / 非法时间 / 过近 cutoff / 无 store。
- **Python**：
  - `gateway_client.retain_accounts(updated_before, request_timeout=10.0)`：epoch 或 RFC3339 → UTC RFC3339；失败返回 None。
  - `_sync_gateway_accounts_async` 抽出 `_push_gateway_accounts`：仅当 `errors == 0 且 sent > 0` 时调用 retain（cutoff = 同步开始 - 60s），记录 `gateway_retain_done`（removed>0 用 INFO）；retain 失败不影响主流程。
  - 新增 7 个用例（客户端格式/禁用/失败、同步后 retain 条件、错误不裁剪、缺方法/失败容错）。

### 验证
- 全量 pytest：**1028 passed / 1 skipped**（1.9.54~1.9.66 累计 +136）；Go `go test ./...` 全绿（cmd/gateway 40、imagebed 70、scheduler 24）、`go vet` 通过。
- 上线后：等待快照刷新/启动同步触发 retain，观察 `/v1/stats` tracked 从 ~41.6k 降至 ~8.4k、`db` 同步下降、`gateway_retain_done` 记录 removed≈33k；随后 `auth_invalid` / `gateway_auth_bypass_open` 应显著减少；再跑并发验证网关租约路径。

### 边界
- 仅在全量 upsert 无错误时裁剪；同步部分失败时跳过，避免误删尚未更新的当前账号。
- 若本地号池临时为空（同步 sent=0）不调用 retain；cutoff 必须早于 30s 前，双重防误删。
- 网关池裁剪后，`gw_accounts` 与本地号池一致；旧账号的租约/历史统计不保留（按设计）。

## [1.9.65] 2026-12-16 07:50

账号可选性/索引分类共享凭据投影缓存：dashboard 与账号列表继续提速。

### 背景（线上 profile，07:25）
- `/api/dashboard` 冷构建 0.48s、`/api/accounts?page_size=500` 0.16~0.21s；cProfile 显示 `_is_account_selectable` 在 3 次 dashboard 构建中被调用 25,221 次，每次调用未缓存的 `project_upstream_credential_availability`（JWT 解码/生命周期投影）。
- 该函数同时被 `get_stats()`（额度统计）、每行 `_account_available`（`is_image_account_available`）和 `classify_account_for_index`（视图/索引重建）调用。

### 改动
- `services/account_service.py` 新增 `_credential_availability(account)`，统一走 `project_upstream_credential_availability_cached`（分钟桶共享缓存）；`classify_account_for_index`、`_is_account_selectable`、`_credential_projection` 改用它。
- 语义不变（状态门禁 / 限流允许 / pending scope / 恢复型凭据可选中）；`valid→expiring` 边界按分钟桶最多延后 1 分钟（与 1.9.61+ 其它投影一致）。
- 测试：新增 2 个用例（可选性/分类语义 + 缓存命中 + token 轮换即时生效）。

### 验证
- 全量 pytest：**1021 passed / 1 skipped**（1.9.54~1.9.65 累计 +129）；Go 与前端未改。
- 上线后测量 dashboard 冷构建、账号列表 page_size=500/筛选、credential-summary、load。

### 边界
- 与 1.9.61/1.9.62 相同的分钟桶语义；无接口/字段/配置变化。

## [1.9.64] 2026-12-16 07:40

图库索引解析缓存：`/api/images` 再提速。

### 背景
- 1.9.63 后 `/api/images` 热请求 0.228~0.242s；剩余成本主要是每次读取并解析 11MB / 10,964 项的 `image_index.json`（约 0.13s）以及索引清理循环。
- 索引由单进程 `_save_index` 写回；外部改动只可能来自测试/运维脚本。

### 改动
- `ImageStorageService` 增加解析缓存：`_load_index` 按 `(mtime_ns, size)` 复用已解析 items；`_save_index` 主动失效；`_load_clean_index` 始终复制每个 item，保持调用方可自由修改快照再保存的原语义（避免共享缓存被原地修改污染）。
- 本地微基准（10,955 项合成索引，3.4MB）：`_load_clean_index` 50~55ms → 19~24ms（约 2.5x）；生产 11MB 索引收益更大。
- 测试：新增 4 个用例（缓存命中 / 磁盘变更重载 / 快照隔离 / save 失效 / 缺失文件后创建）。

### 验证
- 全量 pytest：**1019 passed / 1 skipped**（1.9.54~1.9.64 累计 +127）；Go 与前端未改。
- 上线后测量 `/api/images` 热请求延迟（预期 0.23s → ~0.14s）。

### 边界
- 缓存键为 `(mtime_ns, size)`；若外部进程以相同大小且不更新 mtime 的方式改写索引（极罕见），需重启或触发一次索引保存刷新；单进程写路径 `_save_index` 显式失效。
- 内存增加约一份解析后的索引（约 20~30MB 量级），容器内存余量充足（当前 ~1.35GB / 31GB）。

## [1.9.63] 2026-12-16 07:30

图库列表与图床索引性能：只投影当前页 + 扩展名快路径 + 凭据汇总复用缓存。

### 背景（实测，07:05）
- `/api/images?page=1&page_size=50` 1.2~1.4s（仅 36KB 响应）：`gallery_page` 先为全部 ~10,955 个索引项构建完整 gallery 行（到期时间解析、tag 清洗、genbox 状态、缩略图 URL）再分页；`_is_image_rel` 每次都用完整路径校验（Path/PurePosixPath/逐字符控制字符检查），一次列表调用约 2.2 万次。
- `/api/accounts/credential-summary` 在 store_version 变化后重算约 0.30s：`_scan_credential_summary` 对 8.4k 账号逐个做未缓存凭据投影。
- 图库索引 11MB / 10,955 项；列表请求还逐项读取 storage settings。

### 改动
- **图库分页先过滤后投影**（`services/gallery_view.py`）：`gallery_page` 先按 tag/search 过滤原始项并累计 total / total_size_bytes / facets，再仅对当前页窗口（≤500）调用 `gallery_row`；分页、标签、搜索、媒体类型、过期字段语义不变（新增 27 个语义与投影数量测试）。
- **`_is_image_rel` 快路径**（`services/image_storage_service.py`）：规范化相对路径（ASCII、非绝对、无盘符/回溯/控制字符/空段）直接后缀校验；异常形态仍走完整 `normalize_image_relative_path`，安全语义一致（与完整校验器参数化对比测试）。
- **`_load_clean_index` 免拷贝**：仅当需要补 `local/webdav/r2/imagebed` 标志时才复制 item；`list_items` 每次调用缓存 `public_base_url`，避免逐项读取 settings。
- **凭据汇总复用共享投影缓存**（`api/accounts.py`）：`_scan_credential_summary` 改用 `project_upstream_credential_availability_cached`（分钟桶），与账号筛选/行投影共享缓存。
- 测试：新增 27 个 gallery / 扩展名用例（含「仅投影请求页」断言）。

### 验证
- 全量 pytest：**1015 passed / 1 skipped**（1.9.54~1.9.63 累计 +123）。
- 本地微基准（10,955 项合成索引）：`gallery_page` page 50 145ms→14.6ms；tag 过滤 140.7→9.8ms；search 165.7→36.7ms；`_is_image_rel` ×10,955 223→5.9ms。
- 上线后测量 `/api/images` 与 `/api/accounts/credential-summary` 延迟（预期图库 1.2s→~0.4s；凭据汇总 miss 0.30s→~0.1s）。

### 边界
- `gallery_page` 输出字段与语义不变；`media_type` 仅 image 资产（未知值返回空集，与旧实现一致）。
- `_is_image_rel` 快路径仅用于常见规范路径，异常输入回退完整校验；无安全语义变化。
- 索引 JSON 仍每次从磁盘读取（11MB≈0.13s）；如需进一步降低可在后续版本加 mtime 校验的内存缓存。

## [1.9.62] 2026-12-16 07:10

自建 PHP 图床源码一键下载 + Go 上传指标 + 账号行投影缓存。

### 背景
- 自建 PHP 图床原先只有部署在服务器上的源码，设置界面没有下载入口，用户无法自行搭建图床。
- Go 网关 `/v1/ops/summary` 只有租约/清理/用量观测，没有上传成功/失败/重试/合并等运行指标（巡检只能数 Python 日志）。
- 账号列表默认 `page_size=500` 的行投影（凭据展示块、代理投影、记忆投影）逐行重复计算；默认分页约 0.17s，筛选页同样受此影响。

### 改动
- **图床源码包与下载**：
  - 仓库新增 `imagebed/` 通用源码包：`api.php`、`lib.php`、`config.example.php`、`nginx.conf.sample`、`.htaccess`、`upload.html`、`upload_image.py`、`README.md`（通用部署说明；占位域名 `img.example.com`；不含 `config.php` 与内部主机信息）；`Dockerfile` 打入镜像。
  - 新增 `GET /api/image-storage/imagebed/source`（admin）：按固定清单打包 ZIP（`qingmeng-imagebed-php-source.zip`，顶层目录 `qingmeng-imagebed/`），按（路径, mtime, 大小）缓存、文件变更自动重建；清单缺文件返回 404；**永不打包 `config.php`**。
  - 设置 → 自建 PHP 图床：新增「下载源码」按钮与提示；前端经 Bearer fetch + Blob 下载（`downloadApiFile`），并在面板说明里提示可下载源码自行部署。
- **Go 上传指标**（`gateway/internal/imagebed/stats.go`）：`Upload` 记录 started / completed / succeeded / failed / retries / coalesced / inflight / avg_ms / last_ms / total_ms / last_at / last_error（token 脱敏、截断）；`/v1/ops/summary` 的 `imagebed.uploads` 输出（`uploads` 恒存在，无上传时为 0）；既有 `/v1/stats`、`/v1/lease/stats`、`/v1/imagebed/*` 字段不变。
- **账号行投影缓存**（`services/account_view.py`）：凭据展示块、代理投影、记忆投影按输入值做 LRU（凭据含分钟桶）；`_text` 增加字符串快路径；结果只读共享、`account_row` 展开为独立 dict。本地 500 行热投影基准 15.6ms→8.0ms（约 2x）。
- 测试：新增 4 个源码下载用例、6 个账号行投影缓存用例、6 个 Go 上传统计用例、2 个 ops summary uploads 用例。

### 验证
- 全量 pytest：**988 passed / 1 skipped**（1.9.54~1.9.62 累计 +96）；前端 `npm run build` 通过。
- Go：`go test ./...` 全绿（cmd/gateway 38、imagebed 70、scheduler 24 用例）、`go vet`/`gofmt` 通过。
- 上线后验证：设置页「下载源码」ZIP 内容与解压；`/api/system/load` 的 `gateway.imagebed.uploads` 随上传变化；账号列表 page_size=500 / 筛选延迟。

### 边界
- 源码包为通用发行版（不含测试脚本与任何真实配置）；用户仍需自行准备域名、证书与 PHP/Nginx。
- 上传指标为网关进程内累计（重启归零），只统计经 Go 网关的上传；Python 回退路径不计入。
- 行投影缓存：账号字段变化即生成新 key；凭据 `valid→expiring` 边界按分钟桶最多延后 1 分钟反映（与 1.9.61 一致）。

## [1.9.61] 2026-12-16 07:05

只读接口性能：dashboard / monitor 短 TTL 缓存 + 账号筛选/状态投影缓存 + Monitor 默认轮询 5s→10s。

### 背景（实测）
- `/api/dashboard` 约 0.49s（历史 3~6s），每次仍重建账号/指标/运行时/存储视图；`/api/monitor/realtime` 忙时 raw ~883KB、总耗时 1.65s（TTFB ~510ms），且在事件循环内同步构建；Monitor 页默认每 5s 轮询。
- 账号列表筛选：`status=normal` ~0.33s、`keyword=zzzz` ~0.24s、`credential=at_expiring` ~0.25s——每次全池 8.4k 账号重建 11 字段小写 haystack，并对每个账号做凭据生命周期投影（状态分类还额外构建完整展示 dict）。

### 改动
- **视图 TTL 缓存**（`api/system.py`）：`/api/dashboard` 默认 10s、`/api/monitor/realtime` 默认 2s（`QINGMENG_DASHBOARD_CACHE_SECS` / `QINGMENG_MONITOR_CACHE_SECS`，<=0 关闭）；monitor 构建移入线程池，避免阻塞事件循环；缓存按进程内单视图保存（两端点均 admin-only、无查询参数），输出 schema 不变。
- **账号搜索/筛选缓存**（`api/accounts.py`）：
  - `_keyword_haystack`：11 字段小写拼接结果按字段值元组做 LRU（16384），字段变更自动生成新 key；`search_token=true` 仍走直连路径；不可哈希字段有回退。
  - `_credential_status_snapshot`：按（access_token, refresh_token, confirmed_invalid, refresh_invalid, 分钟桶）缓存凭据可用性/刷新/AT 状态；分钟桶确保 `valid→expiring→invalid` 随时间正确变化。
  - `_account_credential_bucket` / `_credential_matches_filter` 复用同一缓存；`at_expiring` 语义不变。
- **状态分类快路径**（`services/account_view.py`）：`account_status_category` 只计算凭据可用性桶（共享缓存 `project_upstream_credential_availability_cached`），不再为状态筛选构建完整 lifecycle 展示 dict；`_credential_lifecycle` 同样改用共享缓存。
- **前端**（`web-vue/src/views/Monitor.vue`）：默认轮询间隔 5s→10s（可选 1~300s；旧默认 5s 通过一次性迁移键升级为 10s，之后用户显式选择仍持久化）。
- 测试：新增 6 个视图缓存用例 + 8 个搜索/凭据缓存用例。

### 验证
- 全量 pytest：**978 passed / 1 skipped**（1.9.54~1.9.61 累计 +86）；前端 `npm run build` 通过；Go 未改（1.9.60 已通过）。
- 本地微基准（8407 合成账号）：缓存命中后 `status=normal` 65.3→16.1ms（4.1x）、`credential=at_expiring` 67.6→12.4ms（5.5x）、`credential=usable` 68.0→13.8ms（4.9x）、keyword 18.3→15.8ms（1.2~1.4x）；冷启动与旧实现同量级。
- 上线后测量：`/api/dashboard` 缓存命中、账号筛选耗时、monitor 忙时耗时/流量（次日高峰复核）。

### 边界
- 视图缓存为进程内单份（admin-only 视图）；多副本部署各自缓存，TTL 内数据最多陈旧 10s（dashboard）/2s（monitor）。
- 凭据状态按分钟桶缓存：`valid→expiring` 边界最多延迟 1 分钟反映在筛选/状态分类中（实际 24h 窗口，影响可忽略）。
- 本次未改 list 分页默认 page_size（仍 500）；Monitor payload 字段/容量未变，仅缓存与降频。

## [1.9.60] 2026-12-16 06:35

Go 网关运维聚合与图床健康看门狗 + `/api/system/load` 网关视图。

### 背景
- 巡检需要 `docker exec` 查 `/v1/stats` 才能看到网关 inflight/leases/expired；`/api/system/load` 没有网关视图。
- 图床 health 依赖 Python 主动调用，Go 网关没有后台健康探测；cleanup / usage 最近结果无集中记录。

### 改动
- **Go 图床健康看门狗**（`gateway/internal/imagebed/watchdog.go`）：从任意 `/v1/imagebed/*` 请求学习目标（`base_url`/`api_path`；也可用 `IMAGEBED_HEALTH_BASE_URL` / `IMAGEBED_HEALTH_API_PATH` 作为初始种子）；后台每 `IMAGEBED_HEALTH_INTERVAL_SECS`（默认 60s，0 关闭，5~3600）探测 health（`ok && storage_writable` 才算健康）；记录 `last_probe_at / last_probe_ok / last_ok_at / consecutive_failures / last_error（脱敏截断）/ elapsed_ms`；仅在状态转换时输出 `imagebed_health_ok` / `imagebed_health_degraded`；目标切换重置探测状态；启动时未知目标则跳过探测。
- **cleanup / usage 记录**：最近一次 cleanup 的成功/失败、`removed/freed_mb/elapsed_ms/error`（token 脱敏，不泄漏）与最近 usage 时间。
- **新增 `GET /v1/ops/summary`**（Bearer）：`{ok, uptime_secs, db, index（与 /v1/stats 一致，含 leases/expired/oldest_lease_secs/lease_ttl_secs/by_bucket）, imagebed:{watch, last_cleanup, last_usage_at}}`；原 `/v1/stats`、`/v1/lease/stats`、`/v1/imagebed/*` 行为不变。
- **Python**：`gateway_client.ops_summary(timeout=0.5)`（超时/传输/非 2xx/坏 JSON 返回 None，不抛异常、不记录 token）；`/api/system/load` 新增 `gateway` 字段（线程池调用 + 0.6s 硬上限，网关异常时为 null，不拖慢 load）。
- 测试：新增 16 个 Go 看门狗/ops handler 用例、3 个 gateway_client 用例、4 个 load 网关视图用例。

### 验证
- 全量 pytest：**964 passed / 1 skipped**（1.9.54~1.9.60 累计 +72）。
- Go：`go test ./...` 全绿（cmd/gateway 36、imagebed 64、scheduler 24 用例）、`go vet ./...`、`gofmt -l` 通过。
- 上线后验证：`/api/system/load` 的 `gateway` 块；上传/usage 后 60s 内 `imagebed_health_ok`；手动 cleanup 后 `last_cleanup` 更新。

### 边界
- 未配置初始种子时，看门狗需先观察到一次 `/v1/imagebed/*` 请求才开始探测（启动初期 `watch.target=null`，属预期）。
- 看门狗只观测、不改变上传/清理流程；cleanup 仍由 Python 调度触发（经 Go `/v1/imagebed/cleanup`）。

## [1.9.59] 2026-12-16 04:35

Go 网关租约释放配对修复（1.9.58 线上回归发现）。

### 背景（线上证据）
- 1.9.58 上线后回归：1 笔图片请求结束、Python `image_inflight_total=0`，但 Go `/v1/stats` 显示 `acquires=6 / inflight=2 / leases=2`；04:00~04:15 泄漏累积到 13 条（TTL 900s 在 04:14:48 自动回收 2 条：`lease_expired count=2 oldest_age=925.5s`，安全网有效）。
- 根因（三处）：
  1. `release_image_slot` 把 alias 解析后的新 token 传给 `_gw.release`，网关租约登记在旧 token → 轮换账号租约无法释放；
  2. `mark_image_result` 落账路径只释放本地 inflight/selection lease，**从未调用 `_gw.release`**（winner 租约泄漏；与 acquires=6/inflight=2 吻合）；
  3. power-of-three 候选解析后落到同一 active token 时，重复的 winner 候选租约不会释放。

### 改动
- 新增 `_gateway_lease_tokens: dict[str, deque[str]]`（active token → 网关 raw lease token FIFO，由图片锁保护）；acquire 快路径在图片锁内同时记 inflight 与映射（deadline 过期/记录异常先释放 raw 租约）。
- `release_image_slot`：按输入 token → resolved token 查映射 FIFO 弹出，锁外 `_gw.release(raw_token)`；本地释放仍按 resolved token；映射缺失时保留 best-effort 兜底；无槽位/无映射的重复释放跳过。
- `mark_image_result` 外层 finally 释放映射中的网关租约（正常/早退/异常均覆盖，不重复）。
- `_move_account_runtime_token_locked` 轮换时映射随 inflight 迁移（FIFO 保序）；`_remove_account_runtime_state_locked` / `delete_accounts` 清理映射并（锁外/异步）释放网关租约；视图发布保留映射。
- `_select_available_access_token` 新增候选释放：重复 active 候选与获取下一候选异常时释放多余租约。
- 测试：新增 15 个网关租约配对用例（alias/旧 token/轮换/删除/视图/mark 异常/重复候选/deadline/并发）。

### 验证
- 全量 pytest：**954 passed / 1 skipped**（基线 939；1.9.54~1.9.59 累计 +62）。
- 修复后回归预期：正常 1~3 笔请求结束，Go `/v1/stats` 的 `inflight/leases` 回到 0（并发期间允许 >0），`expired` 不再增长；TTL 900s 继续兜底。
- Go 代码不变（1.9.58 已上线）。

### 说明
- `mark_image_result` 现做一次 best-effort `_gw.release`（客户端超时 2s，网关健康时毫秒级，不持锁）。
- 回退仅需还原 `services/account_service.py`（但会重新引入租约泄漏）。

## [1.9.58] 2026-12-16 04:05

视图重建锁外化 + Go 租约 TTL 安全网 + 图片槽位锁可观测性。

### 背景（实测）
- 1.9.57 后视图切换（快照刷新）仍持账号锁→图片锁完成 8k 全量构建/索引同步（约 110ms 持锁）；强制重建压力下 `account_lock` slow_holds 9 次、slow_waits 167~181；外部写入/轮换触发的 snapshot reload 仍会让 `get_account` 等待。
- Go 网关 `scheduler` 租约无 TTL：若 Python 异常漏调 release，账号 `inflight/saturated` 永久泄漏；`/v1/stats` 缺少租约生命周期观测。
- 1.9.57 新拆出的图片槽位锁没有指标，巡检无法观测图片等待/持锁。

### 改动
- **视图重建锁外化**：新增 `_AccountView` 与 `_prepare_account_view()`：`_build_account_store()`（纯化）、runtime 索引、management_id→token 映射、新 `AccountSelectionIndex` + sync、persisted 深拷贝全部在**账号锁/图片锁之外**构建；`_publish_account_view_locked()` 仅做 revision/store_version 校验、轮换 key 差集、租约/inflight/别名迁移与引用交换（8k 池约 10ms）；构建期间若 revision 变化则**放弃本次构建**，绝不覆盖并发写；refresh 前增加无锁 TTL 快检；`_passive_token_rotations_locked` 支持 candidate 集合，避免 O(池) 扫描。
- **租约迁移**：`AccountSelectionIndex.export_leases()` / `import_leases()`；发布时把旧索引租约/饱和状态导入新索引，保持 `_image_inflight`、别名、selection_index 一致。
- **图片槽位锁指标**：`_FairReentrantLock` 复用 InstrumentedLock 口径（`max_wait_ms / max_hold_ms / slow_waits / slow_holds`，阈值 1s；慢事件 `image_slot_lock_slow`，与 `account_lock_slow` 分离）；`/api/system/load` 新增 `image_slot_lock`（含 waiting）与 `image_inflight_total`。
- **Go 租约 TTL 安全网**：`scheduler.Index` 为每条租约记录时间戳（FIFO，`Acquire/Release` 协议不变）；`GATEWAY_LEASE_TTL_SECS`（默认 900s，范围 60~3600，<=0 关闭）；惰性（Acquire/Release/Stats）+ 30s sweeper 过期回收，恢复 saturated 并重新入队；过期批次日志 `lease_expired`（只打印 token 前 8 位）；`/v1/stats` 新增 `leases / expired / oldest_lease_secs / lease_ttl_secs / by_bucket`，新增 `/v1/lease/stats` 别名。
- 测试：新增 16 个 scheduler 用例、5 个 cmd/gateway 用例、11 个 Python 用例。

### 验证
- 全量 pytest：**939 passed / 1 skipped**（基线 882；1.9.54~1.9.58 累计 +57）。
- Go：`go test ./...` 全绿（scheduler 24 用例、cmd/gateway 31 用例）、`go vet ./...`、`gofmt` 通过。
- 压测（8k 池、每 0.4s 强制重建）：账号锁单次持锁 104~115ms → **10~12ms（约 -90%）**；5s 内视图发布持锁总量 0.82s → 0.085s；slow_holds 9 → 0；稳态 slow_waits=0、image wait p95 约 35ms。
- 上线后观察：`/api/system/load` 的 `image_slot_lock / image_inflight_total`；`/v1/stats`（容器内）的 `leases/expired/oldest_lease_secs`；晚高峰 `account_lock.slow_waits`。

### 边界
- 保存事务冲突/恢复路径仍锁内构建视图（极少触发、构建时不持图片锁）；强制高频重建下 reader 公平队列/GIL 竞争仍在（已非视图持锁导致）。
- 无租约续期心跳；TTL 900s 为安全网，远大于当前最长 4K 请求（约 5~6 分钟），如未来更长请求需调大 TTL 或加续期。

## [1.9.57] 2026-12-16 03:45

账号锁结构拆分：图片槽位/选号迁出全局账号锁。

### 背景（实测）
- 1.9.55 低峰实测：一次小图片突发（约 5 并发 + watcher）即产生 63 次 `account_lock` slow_wait（1.0~2.5s），调用方 `get_account` ×30、`__enter__`（图片槽位条件锁）×29；根因：`_image_slot_condition = Condition(self._lock)` 与全局账号锁共用。
- 本地 8k 账号压测（16 图片 worker 争 10 槽位 + 4 reader，5s）：图片等待 p95 75ms→34ms、max 2.29s→69ms；`get_account` 读吞吐 +39%；极端视图切换场景（每 0.4s 全量视图重建）账号锁 slow_waits 348→170（-51%）、max_wait 463→198ms、无 deadline 失败。

### 改动
- 新增独立图片锁 `_FairReentrantLock`（FIFO 公平、可重入）+ `Condition`；图片选号、槽位等待/释放、`_image_inflight` 增减、`selection_index` 租约全部只持图片锁，不再进入账号锁。
- 固定锁顺序 **account lock → image slot lock**；图片路径不再获取账号锁（别名解析改用锁外辅助 `_resolve_access_token_unlocked`）；rotation / 视图切换 / 更新 / 图片结果落账在持有账号锁时再取图片锁提交，保证 inflight 与租约一致。
- 视图刷新不再借用图片条件锁；`_apply_account_view_locked` 在账号锁内取图片锁完成视图/索引替换、租约捕获与恢复（`account_index` 新增 `capture_leases()` / `restore_leases()`，修复轮换/视图切换时旧 token 租约与饱和状态丢失的隐患）。
- 图片等待公平性：新增 `_image_slot_waiting` 等待计数，新到达请求在存在 waiter 时排队，避免释放者反复插队导致 waiter 被饿到 deadline；deadline/超时语义不变。
- 无 schema、配置键、接口返回、日志事件名变更；`account_lock_slow` 仍只反映账号锁（图片锁不产生新的监控事件）。

### 验证
- 全量 pytest：**927 passed / 1 skipped**（基线 882；1.9.54~1.9.57 累计 +45；本次新增 11 个锁拆分/并发/轮换/公平性/无饥饿用例）。
- Go 测试不变（1.9.56 已通过）；`go test ./...` 全绿。
- 上线后重点观察：`account_lock_slow` 不再出现 `blocked_by: __enter__`（Condition 等待）；`image_account_selected.wait_ms` p95；晚高峰 `slow_waits`。

### 边界
- 视图切换仍持两把锁完成 8k 视图重建（本地 ~110ms 级），外部 watcher 高频换版本时图片 acquire 仍可能短暂等待图片锁；彻底无锁化（不可变索引发布/读写锁）列为 1.9.58 方向。
- 压测脚本与结果在临时目录，未入库；生产默认 slow 阈值（1s）未改。

## [1.9.56] 2026-12-16 03:10

大图原图 URL 等待延长 + 图床运维接口 Go 化。

### 背景（实测）
- 4K 原图 9.4~10.6MB 并发上传武汉图床：Go 网关单张 142~188s 成功，但 URL 模式等待仅 120s → 客户端拿到本地慢链接（`free.317ak.cc`，10MB 国内约 7 分钟）；上传完成 2~3 分钟后图库才切到 `image.317ak.com`。
- 图床 `usage / cleanup / delete` 仍由 Python 直连 PHP；Go 网关已有 `upload / health`。

### 改动
- **大图 URL 等待**：新增 `IMAGEBED_URL_WAIT_LARGE_SECS=240`（≥6MiB 原图；`<6MiB` 仍 120s）；`IMAGEBED_URL_WAIT_SECONDS` 全局覆盖保持最高优先级；`IMAGEBED_URL_WAIT_LARGE_SECONDS` 可调且不小于基础值。等待上限按索引 `size` 动态判定（首轮条目未可见时先用基础值，可见后重算）；超时回退记 WARNING `imagebed_url_wait_timeout`，慢成功（≥30s）记 INFO `imagebed_url_wait_done`。
- **Go 图床运维接口**：新增 `POST /v1/imagebed/usage`（别名 `/stats`）、`POST /v1/imagebed/cleanup`、`POST /v1/imagebed/delete`（`X-Gateway-Token` 鉴权）；Go 实现 PHP `stats/cleanup/delete` 协议与归一化（返回结构与 Python 一致）；`IMAGEBED_OPS_TIMEOUT_SECS`（默认 60s，cleanup +30s）；单次调用不重试。
- **Python 接入**：`imagebed_usage` / `imagebed_cleanup` / `test_imagebed` / 两处 delete 在网关可用时优先 Go，失败单次回退直连 PHP 并记 `imagebed_gateway_fallback`（`op=usage|cleanup|delete|health`）；`gateway_client` 新增对应方法与实时 env 读取；`imagebed_client.py` 保持原样（回退/同步路径）。
- 测试：新增 10 个 Go imagebed 用例、7 个 gateway handler 用例、34 个 Python 用例。

### 验证
- 全量 pytest：**916 passed / 1 skipped**（基线 882）；Go `go test ./...` 全绿（imagebed 52 用例）、`go vet ./...` 通过。
- 上线后验证：4K/大图 URL 模式应返回 `image.317ak.com`；`imagebed_url_wait_done` / `timeout` 事件可观测；usage/cleanup 走 Go 网关（返回与 Python 一致）。

### 说明
- 大图 URL 模式最长等待 240s（原 120s）；若客户端（如 new-api/终端）自身读超时更短，仍可能提前断开。
- Go 运维接口单次尝试；失败由 Python 回退直连兜底。

## [1.9.55] 2026-12-16 02:50

Go 网关启动韧性修复（1.9.54 部署时发现）。

### 背景（实测）
- 1.9.54 部署时 compose 同时重建 qingmeng-postgres 与 qingmeng-gpt，Go 网关启动早于 PostgreSQL 就绪，`gateway: connect to PostgreSQL ... ping` 失败后直接 `log.Fatal` 退出；容器入口只启动一次、不会拉起，导致 PG 就绪后网关仍缺席：
  - 账号租约同步失败（`gateway_sync_errors`），
  - 图床上传全部 `imagebed_gateway_fallback`（回退 Python，功能不受影响但 Go 并发/重试未生效）。
- 手动 `docker restart qingmeng-gpt` 后网关立即恢复（加载 35,963 个 PG 账号），Go 图床上传实测成功：`imagebed_gateway_upload_done` attempts=1、elapsed_ms=4379（2.1MB 原图），国内下载 3.84MB/s。
- 1.9.54 其余验证：按 `management_id` 搜索命中、`at_expiring` 正常、`credential-summary` 0.29s→3ms（缓存）、列表 50 条 16~20ms、图床链接/清理均正常。

### 改动
- `gateway/cmd/gateway/main.go`：新增 `waitForStore()` —— PostgreSQL 连接失败时 2s 起步指数退避重试（上限 30s、最长 2 分钟），不再首次失败即退出；连接成功后再加载账号索引。
- `deploy/docker-entrypoint.sh`：Go 网关改为守护循环 —— 进程退出后按 2s→4s→…→30s 退避自动重启，不再只启动一次。
- 新增测试 `gateway/cmd/gateway/store_retry_test.go`：重试后成功、达到上限放弃、context 取消；`go test ./...` 全绿。

### 验证
- Go：`go test ./...`、`go vet ./...`、`go build ./...` 通过；`sh -n deploy/docker-entrypoint.sh` 通过。
- 部署后：容器重建（PG + 应用同时重建）时网关自动重试并就绪，无需人工重启；图床上传走 `imagebed_gateway_upload_done`，无新增 `imagebed_gateway_fallback`。
- 全量 pytest：882 passed / 1 skipped（本次仅 Go/入口脚本改动，无 Python 变更）。

## [1.9.54] 2026-12-16 02:40

号池管理企业级优化（性能 / 交互 / Go 图床上传）+ 图床迁移武汉新机。

### 背景（实测）
- 晚高峰账号锁 `slow_wait` 1~4.8s、`slow_waits` 持续上升：1.9.47 的维护并发上限未覆盖账号页批量任务（refresh/sync/check 走 484+ worker），导入/同步/AT 续期仍逐账号取全局锁。
- 账号列表搜索搜不到账号 ID（placeholder 与实际不符）、Token 全量 `.lower()` 扫描慢；`credential-summary` 全量扫描无缓存；筛选类请求 TTFB 0.5~5s。
- 交互：加载失败静默、无页码跳转/URL 保持、批量删除范围不明确、AT 临期无入口、导出无进度/ZIP、批量轮询无法恢复。
- 4K 原图（16~22MB）上传慢/超时；图床迁移至武汉 171.80.2.230（16C/16G，电信 BGP，数据盘 89G）。

### 改动
- **批量任务并发上限**：新增 `account_batch_concurrency`（默认 16，refresh/sync）、`account_check_batch_concurrency`（默认 32，check）；`account_check_queue` 支持 `max_active`，达到上限的 job 跳过而不阻塞 worker（Condition 精确唤醒）。
- **消除逐账号取锁**：新增 `accounts_for_tokens` / `accounts_for_token_identities` / `credential_snapshots` 批量快照；导入身份检查、同步目标构造、AT 续期、记忆调度、目标解析均改为一次批量读取。
- **搜索**：默认不再扫描 `access_token`（显式 `search_token=1` 才查 Token）；新增 `management_id` / `display_name` / `account_id` / `plan_type` 匹配；前端加“包含 Token”开关、300ms 防抖、AbortController 取消过期请求。
- **汇总与筛选**：`credential-summary` 5s TTL 缓存（按 `store_version` 失效）；新增 `credential=at_expiring`；账号页摘要卡（总数/可用/可恢复/AT 临期/RT 失效/死号）点击筛选。
- **导出**：TXT 走轻量 `build_export_tokens()`；JSON/ZIP 支持 `fields=full|compact`；全量构造、ZIP 打包、序列化移入线程池；前端暴露 ZIP（精简备份）与 TXT（仅 Token）、导出进度提示。
- **审计**：refresh-access-token / sync / check / import / export / group bind 写审计（操作人、选择范围/数量、job_id/progress_id，不记明文 token 或 keyword 原文）。
- **前端账号页**：持久错误条+重试、失败与空态区分、已有数据时加载进度；分页页码跳转+首尾页、`page/page_size/keyword/status/group_id/credential/search_token` 写入 URL；常驻选择条、删除确认显示范围/筛选、大数量需输入“删除”；批量轮询接入 AbortSignal/页面隐藏暂停/sessionStorage 恢复；移动端自动卡片视图。
- **Go 网关图床上传**：新增 `gateway/internal/imagebed`（PHP 图床协议客户端、并发/超时/重试/去重、`rel` 路径安全校验）+ `POST /v1/imagebed/upload`、`GET /v1/imagebed/health`（X-Gateway-Token 鉴权）；Python 异步 worker 优先走 Go（`QINGMENG_IMAGEBED_VIA_GATEWAY` 默认开），网关失败单次回退 Python 逻辑并记录 `imagebed_gateway_fallback`；原图从 `/data/images` 流式读取，无需改 compose/.env。
- **图床迁移**：`image.317ak.com` → 武汉 171.80.2.230（宝塔 9.5.0 / nginx 1.30.9 / PHP 8.2.36 + 8.1 / MySQL 5.7.44 / Docker / 数据盘 89G 挂载 /www）；旧站点 1.5G、证书、nginx 配置迁移；清理策略保持 10h。

### 验证
- 全量 pytest：**882 passed / 1 skipped**（基线 832 passed；新增 50 用例）。
- Go：`go test ./...` 全绿（新增 54 个测试）、`go vet ./...`、`go build ./...` 通过。
- 前端：`tsc --noEmit`、`npm run build` 通过（Accounts chunk 134KB）。
- 新图床端到端：生成 41.5s → `https://image.317ak.com/i/...`；国内下载 3.09MB/0.72s（4.3MB/s）；法兰克福→武汉上传单流 103KB/s、4 并发聚合 516KB/s；手动清理 removed=970、释放 514MB（10h 保留正常）。

### 风险/说明
- ZIP“精简备份”为 compact 字段集，仍含 AT/RT/ID Token，仅建议可信环境保存；完整备份请用“完整 JSON”。
- 锁结构拆分（图片槽位独立锁、读快照/RW lock、分片批量写库）与导入导出流式化列为 1.9.55 方向。

## [1.9.53] 2026-12-13 22:30

图片放大器（2K/4K 放大）链接修复。

### 背景（客户反馈“图片放大器无法使用”）

- 放大请求（如 2048x2048、3840x2160）会返回“本地超慢链接”或“分辨率被压小的图床图”：
  1) 图床投递副本上限仍是 2048，4K 放大结果被压成 2048 宽，客户拿到的图比接口声明的尺寸小；
  2) 4K 投递副本较大，旧 45s 等待窗口内传不完，URL 模式回退到 `https://free.317ak.cc/images/...`（海外窄带上行，客户侧基本打不开）。

### 改动

- `IMAGEBED_URL_WAIT_SECS` 45 → 120 秒：URL 模式最多等放大图传完，避免回退慢链接（b64 模式不受影响）。
- 投递副本新增“大图降质”：最长边 >2048 时 WebP 质量上限 82（本地原图仍保存全质量），4K 副本体积约降 30-40%，窄带上传更快。
- 运行侧把 `imagebed_delivery_max_edge` 由 2048 调到 4096：2K/4K 放大结果不再被压小，链接分辨率与接口声明一致。
- 新增测试：4K 投递副本保持 3840x2160 且体积小于同级 q88；全量 832 passed / 1 skipped。

### 验证

- 4K 请求：接口返回 width=3840、height=2160，URL 为 image.317ak.com 图床链，下载校验实际分辨率 3840x2160。
- 2K/4K 请求响应时间约 60-100s（含放大 + 上传等待），但链接稳定可用；普通 1024 出图不受影响。

## [1.9.52] 2026-12-13 10:05

URL 模式返回的图片链接修复：不再把内网/本地地址交给客户端。

### 背景（线上故障）

- new-api 渠道切到内网 `http://172.21.0.1:3100` 后，图片接口按请求 Host 生成 URL，客户端拿到的链接是 `http://172.21.0.1:3100/images/...`（内网地址，外部不可访问）。
- 即使 Host 正确，`response_format=url` 的响应会直接带出本地原图链接 `https://free.317ak.cc/images/...`：海外窄带上行下载只有 ~15KB/s，客户端常常超时；本地文件又会被 24h 保留清理删除，链接在一天后 404。

### 改动

- `services/image_storage_service.py`：
  - `save()` 新增 `wait_for_remote` 参数（默认 False）；图床异步模式下，URL 响应最多等待 45s（`IMAGEBED_URL_WAIT_SECONDS` 可调）直到后台投递副本上传完成，返回图床公网链接；超时/失败回退到本地公网链接，不阻塞请求。
  - 等待逻辑放在单资源锁之外，避免与上传 worker 互相阻塞。
- `services/protocol/conversation.py`：`save_image_bytes()` 透传 `wait_for_remote`；`format_image_result()` 仅在 `response_format != "b64_json"` 时启用等待（b64 响应不受影响，保持 0 额外延迟）。
- 新增测试：URL 模式等待后返回 imagebed 链接、上传卡住时超时回退本地链接；更新 deadline 测试的 fake 签名。

### 验证

- 全量测试 831 passed, 1 skipped。
- 线上 URL 模式生成一次：返回 `https://image.317ak.com/i/...`（图床公网链接），本机及国内均可直接打开。
- 运营侧同步设置 `image_storage.public_base_url=https://free.317ak.cc/images`，任何回退本地链接也不会再暴露内网 Host。

## [1.9.51] 2026-12-12 01:45

图床上传 worker 并发化：消化 1.9.50 单线程上传造成的 pending 队列堆积。

### 背景（实测）

- 1.9.50 上线后出图时长已恢复到 20-27s，但单线程上传 worker 只有 ~7 张/分钟，而高峰期出图 ~28 张/分钟，`imagebed_pending` 队列持续堆积，图库 URL 切换滞后。
- 运营机→图床实测：单流 329KB 上传 18.0s（~18KB/s）；**8 个并发上传 2.63MB 只用 25.1s（聚合 ~105KB/s，约 5.8 倍单流）**，并发能线性提升吞吐。

### 改动

- 新增配置 `imagebed_upload_concurrency`（默认 4，范围 1-16，`/api/settings` 可读写，运行中调大 ≤60s 自动扩容，调小需重启）。
- `start_imagebed_upload_worker` 改为启动 N 个 daemon 线程共享同一 due-time 堆队列；幂等启动、`stop` 全部 join。
- 多线程安全：新增 `_imagebed_upload_inflight` 集合，同一 rel 永不并发重复上传；重试退避在释放 in-flight 后统一调度；索引更新仍走原有锁。

### 验证

- 全量测试 829 passed, 1 skipped（新增 3 个并发用例，含 Barrier 证明 3 worker 真并发、同 rel 不重复上传、扩容复用与 stop join）。
- 真客户端并发冒烟：concurrency=4 时 8 张图保存 103ms 全部返回本地 URL，后台 8 个并发上传全部成功且 URL 唯一（max_parallel=4，0.88s vs 串行 2.4s）。
- 生产验证：上线后 `imagebed_async_upload_done` 每分钟数量应明显上升、`imagebed_pending` 回落、图库 `storage=imagebed` 占比提升。

## [1.9.50] 2026-12-12 01:15

修复 1.9.49 图床同步上传导致的出图延迟回归：图床上传改为异步 + 投递副本压缩，出图不再等待图床。

### 背景（运营机实测）

- 运营机（法兰克福）→ 国内图床（43.139.53.57）实测上传仅 **11-15KB/s**：200KB JPG 上传 16-21s，2.25MB PNG 上传超过 150s。
- 1.9.49 同步上传时，PNG 请求会先等 60s 超时再落本地，导致 12/12 凌晨出图 avg 从昨天 ~30s 涨到 **60-100s**（多数请求 ≥60s）。
- 12/12 00:37 已临时把图片存储切回 local 止损，出图恢复到 ~20-25s。

### 修复

- `services/image_storage_service.py`：
  - `imagebed` 模式改为**异步上传**：出图先写本地原图并立即返回本地 URL（索引标记 `imagebed_pending`），守护线程 `imagebed-upload-worker` 后台上传；成功后索引切换为图床 URL，失败按 30/120/300s 重试 3 次后保留本地并记 `imagebed_error`；重启时扫描 pending 续传。
  - 上传前生成**投递副本**：PIL exif_transpose + LANCZOS 缩到最长边 `imagebed_delivery_max_edge`（默认 2048）+ WebP `imagebed_delivery_quality`（默认 88）；GIF/动图跳过压缩用原图；压缩失败或不变小用原图；**本地原图字节不变**。
  - 上传超时下限 300s（适配慢速国际链路）；`imagebed_async_upload=false` 可回退 1.9.49 同步行为。
- 新增配置（contracts/config/设置元数据，默认值）：`imagebed_async_upload=true`、`imagebed_delivery_max_edge=2048`、`imagebed_delivery_quality=88`。

### 验证

- 全量测试 826 passed, 1 skipped；新增 16 个异步/压缩用例（保存立即返回本地 URL+pending、worker 后切图床、压缩生效且原图不变、max_edge=0 原图、GIF 不压缩、重试成功、重试耗尽回退、重启续传、pending 列表/下载/删除、worker 幂等）。
- 真实客户端冒烟：2.40MB PNG save 后 12ms 返回本地 URL，后台投递 101KB WebP（约 4.2%）上传并切换 URL；619KB JPEG → 100KB WebP。
- 生产验证：重新开启图床后出图 avg 应回到 ~30s 量级；`GET /api/images` 新图 URL 出图时是本地、约 10-30s 后切换为 `https://image.317ak.com/...`。

## [1.9.49] 2026-12-12 00:10

新增“自建 PHP 图床”图片存储模式：出图自动上传到国内自建图床并返回图床 URL，解决运营机（法兰克福）上行窄导致用户下载图片慢的问题。设置、用量、清理全部收敛到号池后台，图床 PHP 端只提供 API。

### 背景

- 运营机国际出口上行仅 ~1.4Mbps，用户下载 1.8MB 的 PNG 要十几秒到几分钟；8K 更大。
- 方案：图片生成后上传到国内服务器（43.139.53.57）的 PHP 图床，用户从国内线路下载；图床可随时更换域名/接口路径，无需改代码。

### 新增

- 图床 PHP API（独立目录 `imagebed/`，部署在 `/www/wwwroot/image.317ak.com/GPT`）：`api.php` 提供 health / upload / delete / stats / cleanup；图片按 `/i/年/月/日/文件名.扩展名` 存储，Nginx 静态直出；支持 png/jpg/gif（含动图）/webp（含动图）/bmp/avif，原图字节原样保存；cleanup 由号池下发 `max_mb` / `retention_hours` 执行容量与时长清理。
- 号池后端（`services/imagebed_client.py` 等）：新增图片存储模式 `imagebed`，可配置图床域名 `imagebed_base_url`、接口路径 `imagebed_api_path`（默认 `/GPT/api.php`）、令牌 `imagebed_token`、公开访问域名 `imagebed_public_base`、容量上限 `imagebed_max_mb`、保留时长 `imagebed_retention_hours`、清理间隔 `imagebed_cleanup_interval_minutes`（默认 60）、超时 `imagebed_timeout_seconds`（默认 60）。出图后自动上传并返回图床 URL；图床失败时按 R2 同款方式落本地并记录 `imagebed_error`，不影响出图。
- 号池后台接口：`GET/PUT /api/image-storage/imagebed/settings`、`POST .../test`、`GET .../usage`、`POST .../cleanup`。
- 号池前端（`web-vue/`）：设置 → 图片存储新增“自建 PHP 图床”模式与配置面板（同 R2 体验）：域名/接口路径/令牌/公开域名/容量上限/保留时长/清理间隔/超时，支持保存、测试连接（延迟/存储可写/PHP 版本/格式）、查看用量、立即清理；图库与仪表盘契约同步支持 `imagebed`。
- 定时清理：后端守护线程按配置间隔调用图床 `cleanup`，仅在 `mode=imagebed` 且策略非 0 时执行。

### 验证

- 全量测试 810 passed, 1 skipped；前端 `npm run build`（tsc + vite）通过。
- 图床 PHP 端在 43.139.53.57 实测：6 种格式上传/下载字节一致、路径 `/i/YYYY/MM/DD/`、delete、stats、cleanup 两种策略、health 均通过。
- 生产联调：设置 → 测试连接 → 生成图片返回图床 URL → 下载校验一致（见部署记录）。

## [1.9.48] 2026-12-11 22:40

默认关闭 1.9.44 引入的响应压缩，并修复升采样把图片内容“压扁”（宽高比失真）的问题。

### 背景

- 用户反馈：8K 图片返回只有几百 KB，压缩过狠；同时部分图片明明请求正方形，内容却被压扁。
- 生产日志统计（近 72h，2,410 次 `image_upscale_done`）：69 次的 source 与 target 宽高比不一致（如 source 1254×1254 → target 1456×1248，source 1536×1024 → target 2048×2048）。
- 原因：`_pillow_lanczos` 用 `resize(target)`、`upscale.mjs` 用 `fit: 'fill'`，两个轴独立缩放，宽高比不同时内容被拉伸；1.9.44 的默认 JPEG q88 又让大图体积骤降。

### 修复

- `utils/image_payload_policy.py`：`IMAGE_DEFAULT_OUTPUT_FORMAT` 默认改为空（不做格式转换，返回上游原始 PNG/WebP）；`IMAGE_EDIT_INPUT_MAX_BYTES` 默认改为 0（编辑输入不压缩）。需要省流量时可显式开启，旋钮保留。
- `services/image_upscale_service.py`：新增 `_aspect_fit()`；宽高比不一致（>1%）时改为 cover + 居中裁剪（等比缩放后裁边），一致时仍等比直缩；`sharp`/`pillow` 两条路径都生效，日志新增 `fit` 字段（fill/cover）。
- `scripts/image_upscale/upscale.mjs`：接受第 4 个参数 `cover`，用 `sharp.resize({fit:'cover', position:'centre'})`。
- `tests/test_account_scoring.py`：`restore_at` 改为相对当前时间，避免硬编码日期过期后用例恒失败（非产品缺陷）。

### 验证

- `IMAGE_DEFAULT_OUTPUT_FORMAT`/`IMAGE_EDIT_INPUT_MAX_BYTES` 缺省时 `resolve_output_defaults` 返回 `("", None)`、`compress_edit_inputs` 原样返回（测试覆盖）。
- 宽高比不一致用例：100×50 圆点图升采样到 200×200，圆点 bbox 宽高差 ≤4px（旧实现约 100×200 椭圆）；宽高比一致时仍精确缩放。
- 全量测试 745 passed, 1 skipped。

## [1.9.47] 2026-12-07 02:50

限制账号后台维护（token 续期 / 额度同步）的并发池，消除其占满全局账号锁导致的查询排队。

### 背景（运营机实测）

- 12/07 01:39–02:26（1.9.46 刚上线、期间无加号操作）account 锁 `slow_waits` 从 0 涨到 3,479，`max_wait` 9.0s，但 `slow_holds=0`（没有任何单次长持锁）
- 日志显示 account-watcher 每轮 `renewing 92–268 expiring access tokens`，续期线程池按全局 512 槽位开满，
  数百线程同时刷新令牌并回写账号，全部争抢同一把账号锁；该时段只有 42 笔图片请求，慢等全部来自维护任务
- 这种排队会和白天高峰流量叠加，抬高选号等待

### 优化

- `services/account_processing.py`：新增 `MAINTENANCE_WORKER_CAP = 16` 与 `maintenance_worker_count()`，
  后台维护池上限 16，前台批量仍使用全局上限
- `services/account_service.py`：`_exchange_access_tokens()`（令牌续期）与 `sync_accounts_and_quota()`（额度同步）
  改用有界并发
- `tests/test_maintenance_worker_count.py`：2 个用例（维护池上限、前台池不受影响）

### 验证

- 全量测试 `743 passed, 1 skipped`
- 部署后观察下一轮 watcher 续期：slow_waits 增量应大幅下降、max_wait 回落

## [1.9.46] 2026-12-07 01:45

修复「添加账号」时访问令牌超长导致 500、并持全局账号锁约 5 秒阻塞全池的问题。

### 背景（运营机实测）

- 12/07 00:03–00:57 用户在 Web 后台添加账号 4 次失败：`POST /api/accounts` 返回 500，
  容器日志为 `psycopg2.errors.StringDataRightTruncation: value too long for type character varying(2048)`
- 加号路径在持有全局 account 锁时执行全池去重索引 + `_save_accounts()` 落库：
  每次失败的尝试持锁 4.9–5.3 秒，期间所有图片请求的账号查询排队
  （slow_waits 由 1,704 涨到 8,883，慢等峰值 740 次/分钟），仅因发生在凌晨低峰才没有产生 503
- 物理根因：`accounts.access_token` 为 `varchar(2048)`，真实 OAuth 令牌已达 ~1.99k 且偶尔超限

### 修复

- `services/storage/database_storage.py`：`AccountModel.access_token` 由 `String(2048)` 改为 `Text`
- `services/account_service.py`：新增 `_MAX_ACCESS_TOKEN_CHARS = 8192` 守卫，
  在获取账号锁**之前**校验 token 长度；超长直接抛 `ValueError`，
  API 层将其映射为 400 并返回可读中文提示，不再进入落库、不再长时间持锁
- 生产库同步执行 `ALTER TABLE accounts ALTER COLUMN access_token TYPE text`（唯一索引保留）

### 验证

- 新增 `tests/test_bulk_import.py::test_oversized_access_token_is_rejected_before_storage`
  （超长拒绝 + 拒绝后正常加号仍可用）；全量测试 `741 passed, 1 skipped`
- 部署后验证：超长 token 提交返回 400 可读错误；正常加号 200；account 锁 slow_waits 停止增长

## [1.9.45] 2026-12-06 20:20

修复 1.9.44 默认 JPEG 输出把 Images 2.6 「动图 / GIF」响应压成单帧静态 JPEG 的问题。

### 背景（运营机实测）

- 12/06 20:05 用户反馈「无法绘画 GIF 动态图片」；同 prompt 对照：
  - 旧机 1.9.43：返回 `image/gif`（101KB，动图正常）
  - 新机 1.9.44：返回 `image/jpeg`（7KB，只剩首帧，动图丢失）
- 根因：1.9.44 引入 `output_format` 默认 `jpeg`，`format_image_result()` 对 GIF 也执行 `convert_image_output()`，Pillow 转 JPEG 时只保留第一帧

### 修复

- `utils/image_tokens.py`：新增 `is_animated_image()`（GIF / 动画 WebP(ANIM/VP8X) / APNG(acTL) 头部识别）
- `services/protocol/conversation.py`：输出转换增加动画保护——`is_animated_image()` 为真时跳过 `convert_image_output()`，动画资源原样返回（含显式要求 jpeg 的情况；静态图仍按默认 JPEG 压缩）
- `utils/image_payload_policy.py`：`compress_edit_inputs()` 对动画 GIF 输入跳过压缩，避免编辑上传时把动图压成静态 JPEG
- 测试：`tests/test_image_26_gif.py` 新增「显式 jpeg 仍保留 GIF」回归用例；`tests/test_image_payload_policy.py` 新增动画识别与输入保护用例

### 验证

- 新增 3 个用例；全量测试 `739 passed, 1 skipped`
- 部署后复测：GIF 动图请求返回 `image/gif`（动画），静态图默认仍为 JPEG（~185KB）

## [1.9.44] 2026-12-05 16:30

降低图片响应体积与编辑上传体积（默认输出 JPEG、编辑输入图自动压缩），解决迁移法兰克福后「出图慢 / 图生图 120s 流超时」。

### 背景（迁移后实测）

- 12/04 机房从美西迁到法兰克福，出口代理节点仍全在美国（LA/Houston），国际上行严重不足：新机 `iperf3` 到美西仅 **1.14–1.57 Mbps**，而本机 Ookla 上行 34–45 Mbps、下行 900+ Mbps
- 同一出口节点上传 5MB：旧机 **0.64s**（8.15 MB/s），新机 **>180s**（13 KB/s，超时）
- 后果 1：`/v1/images/edits` 上传多 MB 图片超时，12/05 14:36–15:20 集中出现 `image_stream_timeout` 502（单笔 246s）
- 后果 2：1024×1024 默认 PNG 响应约 **2.3 MB**，国际链路慢时客户端下载即「出图时间」大幅拉长
- 同 prompt 实测输出：PNG 2.29MB / JPEG q85 175KB / JPEG q92 293KB / WebP q85 81KB

### 优化

- `utils/image_payload_policy.py`（新增）
  - `resolve_output_defaults()`：请求未指定 `output_format` 时默认 `jpeg`，未指定 `output_compression` 时默认 88；显式传参（含 `output_format="png"`）行为完全不变
  - `compress_edit_inputs()`：编辑输入图 >900KB 时等比缩到长边 ≤2048 并重编码 JPEG(q90)；解码失败或无收益时保留原图，绝不因优化导致请求失败
- `services/protocol/openai_v1_image_generations.py` / `openai_v1_image_edit.py`：接入默认值（生成与编辑同策略）
- 可选环境变量：`IMAGE_DEFAULT_OUTPUT_FORMAT`（jpeg/webp/png/空=关闭）、`IMAGE_DEFAULT_OUTPUT_COMPRESSION`、`IMAGE_EDIT_INPUT_MAX_BYTES`、`IMAGE_EDIT_INPUT_MAX_EDGE`、`IMAGE_EDIT_INPUT_QUALITY`

### 预期效果

- 图片响应体积 2.29MB → 约 0.17–0.3MB（8–13x），客户端下载时间同比缩短
- 编辑上传体积下降，降低 120s 流超时失败率

### 验证

- 新增 `tests/test_image_payload_policy.py` 8 个用例；全量测试 `736 passed, 1 skipped`
- 部署后实测：`/v1/images/generations` 响应体积 ~175KB（jpeg q88），图生图成功率恢复、单笔耗时下降

## [1.9.43] 2026-12-02 17:30

修复文本流式缓存持锁跨 yield 导致的 `RuntimeError: cannot release un-acquired lock`。

### 背景（运营机实测）

- 12/02 16:57 一笔 `/v1/chat/completions`（gpt-6 流式）失败，`public_error` = `cannot release un-acquired lock`，容器日志同栈：`sse_stream_error RuntimeError: cannot release un-acquired lock`
- 定位：`services/protocol/chat_completion_cache.py` 的 `get_or_compute_stream()` **在 `with self._lock:` 内 `yield from` 缓存结果**
  - 该锁是 `threading.RLock`，必须由持有线程释放；SSE 生成器会被线程池任意线程恢复，`with` 退出时在别的线程 release → 报错
  - 同时缓存命中路径把整个 yield 过程包在锁内，会阻塞其他缓存调用
- 本地复现：线程 A 取首个 chunk、线程 B 继续消费 → 旧代码稳定抛 `RuntimeError('cannot release un-acquired lock')`

### 修复

- `services/protocol/chat_completion_cache.py`：`get_or_compute_stream()` 改为「锁内只做读取/复制/登记 inflight，锁外 yield」
  - 缓存命中：锁内 `deepcopy` 出快照后退出锁，再 `yield from`
  - inflight 跟随者：`Condition` 等待完成后取出快照、锁外 yield
- `tests/test_chat_completion_cache_stream_locking.py`：新增 2 个用例（跨线程恢复缓存流不抛错、持锁不阻塞其他调用）

### 验证

- 修复前：新用例稳定复现 `RuntimeError: cannot release un-acquired lock`
- 修复后：全量测试 `728 passed, 1 skipped`
- 运营机 1.9.43 实测：流式文本请求正常，容器日志不再出现该 RuntimeError
## [1.9.42] 2026-11-29 10:40

降低 account 锁瞬间排队：快照 TTL 5s→15s、TTL 判定与 token 解析改无锁快路径。

### 背景（运营机实测）

- 11/29 08:16–10:16：`slow_waits` 157 → 834（每小时 +300），`max_wait` 4.8s → 6.3s，而 `max_hold` 始终只有 848ms
- 慢等待调用方集中在 `_refresh_accounts_snapshot_if_stale`、`get_account`、`__enter__:304`（快照重建持锁）；本地基准 `_build_account_store`（8.3k 账号）仅 85ms
- 结论：不是长持有，而是**高频短持有把读路径排队**——每次账号操作都要为「TTL 是否过期」拿一次全局锁，快照重建又在 5s 周期上反复触发
- 诱因：生命周期 watcher 每轮批量续期 10–25 个 expiring token（每笔写库都会 bump revision，触发整视图重建）

### 修复

- `services/account_service.py`：
  - `_refresh_accounts_snapshot_if_stale()` 的 TTL 快速判定改**无锁读**（浮点在 GIL 下原子；最坏情况只把刷新推迟到下一次调用），去掉每操作 1–2 次锁获取
  - `resolve_access_token()` 增加无锁快路径：token 已在号池内直接返回，只有需要走 alias 映射时才加锁
  - `_ACCOUNT_SNAPSHOT_TTL_SECONDS` 5.0 → 15.0：整视图重建频率降为 1/3，减少锁持有窗口（外部变更最多晚 15s 生效，被吊销 token 至多多一次跨账号重试）

### 验证

- 全量测试：`726 passed, 1 skipped`
- 运营机 1.9.42 实测：`slow_waits` 增速与 `max_wait` 明显回落（对比 1.9.41 的 6.3s/834 次），零失败
## [1.9.41] 2026-11-29 01:45

死号自动清理定时任务 + 可编辑文件任务失败原因落日志。

### 背景（运营机实测）

- 11/28 一天内出现三轮 token 吊销潮，分别堆积 **71 / 90 / 70** 个 `at_invalid_rt_invalid` 死号（AT+RT 双失效）
- 宿主自动清理节奏太慢（生命周期 watcher 每轮只确认并移除 1–2 个），可用账号从 8,599 掉到 8,436，三次都要人工调 `POST /api/accounts/credential-cleanup` 才恢复满员
- 另有 11/24 一笔 15.4 分钟的 PPT 任务失败，`editable_file_task_service` 失败分支不写服务端日志，只留通用文案，无法定位真实原因

### 修复

- `services/account_cleanup_service.py`（新增）：每 10 分钟扫描一次 strict 死号（AT+RT 双确认失效），候选 ≥20 个时批量删除并记 `account_strict_cleanup_done`；启动延迟 90s，随 lifespan 启动/停止，异常不打断调度
- `services/account_service.py`：新增 `auto_cleanup_strict_credentials(min_candidates=20)`——扫描后**逐条二次校验**再删，避免用过期的扫描结果误删已恢复的账号；只处理 strict 类，RT 缺失/未确认的仍留给人工接口
- `services/editable_file_task_service.py`：失败分支补 `editable_file_task_failed` 日志（含 `elapsed_ms`、`exc_type`、原始 error），不再只留公开文案
- `api/app.py`：lifespan 启动/停止该调度线程
- `tests/test_account_auto_cleanup.py`：新增 4 个用例（低于阈值跳过、批量删除且不误删活号、异常不抛出、调度线程可启停）

### 验证

- 全量测试：`726 passed, 1 skipped`（新增 4 用例）
- 运营机 1.9.41 实测：死号堆积后 10 分钟内自动清理，`unavailable` 回到 0；`account_strict_cleanup_done` 日志可见

## [1.9.40] 2026-11-28 02:40

account 全局锁改为 FIFO 公平锁，修复死号批量清理期读路径被饿死导致的 503 `task_interrupted`。

### 背景（运营机实测）

- 11/28 00:16–02:16：account 锁 `max_wait_ms` 1,400 → 57,459 → 87,772，`slow_waits` 8 → 20,190
- 同窗口出现 3 笔 503 `task_interrupted`（54.4s / 79.4s，`account_email` 为空、`attempt_count=0`）——死在选号阶段的锁等待上
- `recent_slow` 里等待方全是**读路径**：`_refresh_accounts_snapshot_if_stale`、`get_account`、`resolve_access_token`；而 `max_hold_ms` 始终只有 1,564ms —— 说明不是某次长持有，而是**大量短持有把读路径饿死**（`threading.Lock` 不公平，新来的写者可以插队）
- 触发源：01:18 前后 refresh_token 批量刷新 + 死号 401 集中的写入风暴（账户日志 3 秒内 7+ 笔刷新）

### 修复

- `services/lock_diagnostics.py`：`InstrumentedLock` 新增 `fair=True` 模式（FIFO 票据队列 + 元锁 + 单持有者位），保留原有计时/慢事件诊断；超时路径会把队头事件重新唤醒，避免漏唤醒；`Condition(lock)` 语义保持不变（acquire/release/_is_owned 兼容）
- `services/account_service.py`：account 锁启用 `fair=True`
- `tests/test_lock_diagnostics_fair.py`：新增 6 个用例（互斥计数、FIFO 顺序、超时返回 False 且不留悬挂所有权、非阻塞获取、作为 Condition 使用、诊断计数）

### 验证

- 全量测试：`722 passed, 1 skipped`（新增 6 用例）
- 运营机 1.9.40 实测：`/api/system/load` 的 account_lock 带 `fifo: true`；死号清理期 `max_wait_ms` 与 `slow_waits` 不再暴涨；同期 503 `task_interrupted` 归零
## [1.9.39] 2026-11-24 09:45

图生图上传损坏 PNG 时返回 400（修复 00:30 的 11 笔 HTTP 500 `internal_error`）。

### 背景（运营机实测）

- 2026-11-24 00:30:12–00:30:13，同一客户端（172.19.0.1:45572）在 2 秒内重试 11 次 `/v1/images/edits`，全部 500 `internal_error`，耗时仅 6–20ms、`account_email` 为空
- 容器日志定位到真实异常：`broken PNG file (bad header checksum in b'IDAT')`——Pillow 的 PNG 插件把损坏的 IDAT 块校验和报成 **`SyntaxError`**
- `_validate_image_bytes()` 只捕获 `(UnidentifiedImageError, OSError, ValueError, TypeError)`，`SyntaxError` 漏网 → 原始异常冒泡到 handler → 500
- 影响面：仅客户端上传损坏文件时触发；正常请求、上游长尾均无影响（当日其余 414 笔成功）

### 修复

- `services/protocol/openai_v1_image_edit.py`：
  - `_validate_image_bytes()` 改为捕获 `Exception`（注释说明 Pillow 各插件会抛 `OSError`/`ValueError`/`SyntaxError`），损坏图/掩码统一转 400 `invalid_image_input`，不再切换账号、不再返回 500
  - `_composite_mask()` 的解码/合成整段加 `try/except`：`verify()` 对部分插件只是浅校验，像素解码仍可能失败，统一转 400
- `tests/test_image_edit_input_validation.py`：新增「IDAT CRC 损坏的 PNG」与「掩码损坏」两个用例，断言 `invalid_image_input` / 400

### 验证

- 全量测试：`716 passed, 1 skipped`（新增 2 用例）
- 运营机 1.9.39 实测：损坏 PNG → 400 `invalid_image_input`（原为 500 `internal_error`）；正常图生图 → 200

## [1.9.38] 2026-11-20 02:40

网关 token 批量吊销期自动绕开网关、回落到本地可刷新号池（修复 02:31–02:33 的全量 401 风暴）。

### 背景（1.9.37 上线后实测）

- 02:31:06–02:32:24 的 90 秒内新增 10 笔 `auth_invalid`，每笔都跑满 16 次预算，单笔耗时 20–26s
- 尝试明细：`account_email` 全为空（网关租约），每次仅 1.2–1.5s 即 401
- 关键反例：02:33:12 一笔成功请求（`gpt-image-2`）attempts 显示 **a1–a15 全是网关 401，a16 换成本地号 `folds-untying9w@icloud.com` 后成功**（37.7s）
- 结论：**网关自己的 token 池被上游批量吊销污染，而本地 8,894 个带 RT 的账号是健康的**；但选号逻辑优先走网关，请求要烧完整套预算才会摸到本地池，运气差就直接 401 失败

### 修复

- `services/account_service.py`：
  - 新增网关认证失败滑动窗口（30s 内 ≥3 次）与 120s 旁路窗口；触发时打 `gateway_auth_bypass_open` 日志
  - `_acquire_next_candidate_token()` 在旁路窗口内跳过网关快路径，直接走本地索引（本地号可刷新 RT，天然抗封）
  - 窗口过期后自动恢复走网关，无需重启
- 语义：单笔偶发 401 仍按 1.9.37 的方式换租约重试；只有出现批量特征才切换来源，不会因为个别坏号就放弃网关

### 验证

- `pytest` 全量 714 passed（新增 2 个用例：爆发开启旁路、旁路期不租网关）
- 部署后观察：`auth_invalid` 最终失败应归零，日志出现 `gateway_auth_bypass_open` 后请求改由本地号完成

## [1.9.37] 2026-11-20 02:20

再次放宽认证类失败的重试预算（8 → 16 次）：成批封号时 8 次采样仍可能全部撞到已吊销的网关租约 token。

### 背景（1.9.36 上线后实测）

- 2026-11-20 02:11:44、02:15:10 各 1 笔 `auth_invalid`（模型均为 `gpt-image-2.5-sunburst`）
- attempt 明细：各 8 次尝试全部 `auth_invalid`，`account_email` 为空（网关租约 token），每次仅 1.5–2.5s，总耗时 14.2s / 24.1s
- 同一模型在失败前后持续成功（02:12–02:15 连续 5 笔成功，28–41s），说明**不是号池为空、也不是模型不可用**，而是该时段网关 token 库里已吊销比例偏高，8 次预算用完
- 1.9.36 的 8 次预算相比 1.9.35 的 4 次已改善，但面对「成批吊销 + 每次尝试仅 1.7s」的场景仍不够

### 修复

- `services/protocol/conversation.py`：认证类失败的 `attempt_budget` 由 `min(8, max(2, max_account_attempts) * 2)` 提升为 `min(16, max(4, max_account_attempts) * 4)`
- 认证失败代价极低（~1.7s/次、换的是不同凭据），16 次采样最坏约 27s，仍远小于图片请求总预算，不影响正常慢速上游场景
- 非认证类失败的重试预算保持不变（`image_max_account_attempts`），避免慢速上游失败时放大总耗时

### 验证

- `pytest` 全量通过
- 部署后观察：认证类最终失败码应为 0，`auth_invalid` 仅作为中间 attempt 出现

## [1.9.36] 2026-11-19 11:00

延长认证类失败的重试预算：网关封号波动期不再因为「4 次都撞到已吊销 token」而返回 401。

### 背景（1.9.35 上线后实测）

- 10:57:55 仍有 1 笔 `auth_invalid`（7.6s）
- attempt 明细：4 次全部 `auth_invalid`、`account_email` 为空（= 网关租约 token），每次仅 1.7–2.0s
- 结论：不是选号或本地池的问题，而是**网关 token 库里当时的已吊销比例偏高**，4 次预算用完了
- 认证失败的特点是「快而便宜」（~2s、换的是不同凭据），比慢速上游失败更适合多试几个账号

### 修复

- [修复] `retry_with_different_account`：认证类失败（`failure.capability == "auth"`）的重试预算放宽到 `min(8, max_attempts × 2)`（默认 4 → 8），其它失败类型预算不变
- 配合 1.9.35 的网关失效 token 黑名单：被拉黑的 token 不会在同一批里被反复租到，8 次预算基本都能落到健康 token 上

### 验证

- 全量测试 713 用例：712 通过 / 1 跳过
- 上线后并发压测 + 持续观察 401/503 是否归零

## [1.9.35] 2026-11-19 10:25

**回滚 1.9.33 / 1.9.34，恢复 1.9.32 的选号行为，并用「网关失效 token 黑名单」修掉残留 401。**

### 1.9.33 / 1.9.34 已回滚的原因

- 1.9.33 增加「选号后账号必须仍在本地池中，否则跳过」→ 8 并发压测 **8/8 全部 503**
- 1.9.34 试图用「解析别名 + 拒绝未知 token」修复 → 仍然大部分 503
- 线上生产在 09:59 用镜像回滚到 1.9.32（`docker tag` + compose 重建），恢复稳定
- 已定位真因：**Go 网关在独立账号库上租约**（实测网关 16,493 个账号 / ready 16,479，而本地 store 只有 9,741），网关租来的 token 本来就不在本地 store 里。1.9.33/34 把「不在本地 store」当成异常处理，等于把网关租约全部丢掉 → 503

### 1.9.35 的改动

- [回滚] 代码回到 1.9.32 的选号/校验行为（信任网关租约、不因「查不到账号」拒绝）
- [修复] 新增网关失效 token 黑名单：生图 attempt 遇到认证失败且该 token 不在本地 store（= 网关租约）时，记入 `_gw_bad_tokens`（TTL 10 分钟），下次 `_gw.acquire` 通过 `excluded` 传给网关，避免同一批已吊销 token 在 burst 内被反复租到（实测 09:39 那笔失败是 4 个不同账号连续 401）
- 该黑名单只影响网关租约路径；本地池选号逻辑与 1.9.32 一致

### 验证

- 新增 `tests/test_gateway_token_blacklist.py`（4 用例：标记/过期清理/空 token/确实传给网关 excluded）
- 全量测试 713 用例：712 通过 / 1 跳过

## [1.9.32] 2026-11-19 09:45

修复高峰批次间歇出现的 `auth_invalid`（401 token_revoked）：选号对了，但请求拿到的 access token 正好在 watcher 轮换窗口里被上游吊销。

### 背景（1.9.31 早高峰实测）

- 09:00–09:36 共 110+ 笔请求，出现 2 笔 `auth_invalid`（09:19:56 一次、09:28:02 一次），成功率 98.9%
- 两次失败形态完全一致：4 次换号全部在 `/backend-api/files` 上传阶段 `401 token_revoked`，每个 attempt 仅 0.4–2.9s；`account_wait=98ms`、`egress=16ms`（选号与出口均正常）
- 根因：watcher 批量刷新 token 时上游立即吊销旧 AT，本地存储晚一拍才发布新 AT；请求正好读到「本地看着有效、上游已吊销」的旧 token
- 1.9.28 的 `image_auth_token_retry` 没生效：`refresh_access_token(image_scope=True)` 在账号处于 image busy 时直接返回原 token（短路），`fresh_token == token` 于是放弃重试

### 修复

- [修复] 认证失败重试改为 `image_scope=False` 的真刷新（账号 AT 已被吊销，没有“等图跑完再刷新”的意义）
- [新增] `account_service.wait_for_rotated_access_token()`：刷新仍拿不到新 token 时，用最多 0.75s（3~5 次轮询）等待轮换落库并重新解析；拿到新 token 就用同一账号重试，避免白烧一个账号
- 该路径只在上游返回认证失效时触发，正常请求零开销

### 验证

- 新增 `tests/test_wait_for_rotated_token.py`（4 用例：未变化返回空、轮换落库后返回新 token、立即可见、空 token 直接返回）
- 全量测试 709 用例：708 通过 / 1 跳过

## [1.9.31] 2026-11-19 05:55

修复信任选号最后一个已知问题：不再选中「refresh token 已失效」的账号，消掉剩余 `auth_invalid`（401 token_revoked）。

### 背景（1.9.30 上线后实测）

- 1.9.30 后 `no_available_account` 归零，新增流量全部正常出图；剩余失败只有 `auth_invalid`（05:23–05:55 期间 5/43 ≈ 11.6%）
- 逐笔看 attempt：4 次换号全部 `401 token_revoked`（`/backend-api/files` 上传阶段），账号各不相同
- 账号池矩阵显示 `at_expiring__rt_invalid = 244`：这批账号 **refresh token 已失效**，AT 无法续期，上游随时可能吊销，选中它们必然烧掉一次 attempt
- 1.9.28 加的 `image_auth_token_retry`（同账号强制刷新后重试）对这批账号无效——RT 已死，刷新必然失败，只能换号

### 修复

- [修复] `_local_candidate_usable` 增加 `refresh_token_invalid_at` 判断：RT 已失效的账号不再进入信任选号（占池子约 2.4%，损失可忽略），把 attempt 留给可续期的健康账号
- 说明：这些账号本身会被后台核查逐步清理（今日池子 10,125 → 10,039），本修复只是**提前避开**，避免在清理完成前继续产生 401

### 验证

- 新增用例 `test_gateway_trust_skips_dead_refresh_token_account`
- 全量测试 705 用例：704 通过 / 1 跳过

## [1.9.30] 2026-11-19 05:20

修复 1.9.29 信任路径实际上仍然失效的问题：本地 index 中不存在的 token 被错误拒绝，导致信任路径找不到任何候选后回落到验证路径。

### 根因

1.9.29 上线后日志显示信任路径有触发（`source=gateway_trust`），但大多数请求仍然 503：`_local_candidate_usable` 在本地 index 中找不到 token 时直接 `return False`，而 gateway 租来的 token 可能还未同步到本地快照，导致所有候选均被拒绝，回落到带 `RefreshCredentialsChangedError` 的全量验证路径。

### 修复

- [修复] `_local_candidate_usable`：token 不在本地 index 时改为 `return True`（信任 gateway 租约，让真正失效的凭据在生图阶段通过跨账号重试暴露），而不是直接拒绝

## [1.9.29] 2026-11-19 05:10

**彻底修复并发批量请求下的 503 no_available_account 根本原因。**

### 根因分析（调试日志实证）

- 生产容器未设置 `GATEWAY_TOKEN`，`gateway.is_enabled()=False`，1.9.27/28 的「信任路径」从未生效（全天只触发 4 次）
- 失败全部是 `RefreshCredentialsChangedError:4, remote_checks:0` → 走的是**并行轻量探测**路径，token 刷新竞态在探测里抛出，该路径没有任何恢复逻辑
- `image_auth_token_retry: 0` → 1.9.28 新重试代码从未执行（失败在选号阶段，未到生图阶段）

### 修复（两处，均在 account_service.py）

- [修复] **信任路径去掉对 `gateway.is_enabled()` 的依赖**：本地账号状态筛选不需要 Go gateway 运行，直接用本地 index 判断候选是否可用；`QINGMENG_IMAGE_SELECTION_TRUST_GATEWAY=0` 可回退到全量验证路径
- [修复] **并行探测失败里对 `RefreshCredentialsChangedError` 做恢复**：所有探测路径（包括 `remote_checks=0` 的并行探测）遇到刷新竞态时调用 `_recover_after_refresh_race`，等待并重新解析最新 token 再返回，而不是直接丢弃候选

### 验证

- 全量测试 704 用例：703 通过 / 1 跳过
- 给 test_account_selection_cache.py / test_account_selection_deadline.py 加 autouse fixture 显式禁用信任路径，确保验证路径测试不被绕过

## [1.9.28] 2026-11-19 05:10

修复 1.9.27「信任网关租约」后暴露的 `401 auth_invalid / token_revoked`：被上游吊销的旧 access token 不再直接透传给客户端。

### 背景（1.9.27 线上 8 并发实测）

- 1.9.27 后 8 并发：4 笔成功拿到图片、4 笔返回 **401**（此前为 8/8 503，已不再 503）；
- 失败调用 `attempt_count=4~5`，每笔 attempt 的 `upstream_error` 都是
  `chat_requirements_prepare failed: status=401 ... "code": "token_revoked"`；
- 机理：OAuth 刷新交换新 AT 时上游会立即吊销旧 AT。批量请求若在 watcher 提交轮换前读到旧凭据，就会拿到「本地看着有效、上游已吊销」的 token；信任租约跳过了现场校验，这个窗口被直接暴露成 401。
- 容器内实测：网关租约里约 20% token 现场 `/me` 即为 401（且本地存储的「最新 token」相同，说明轮换尚未提交）。

### 修复

- [修复] 网关租约返回后先做本地别名解析（`resolve_access_token`），把租约映射到本地已提交的最新 AT，避免继续使用上一批 token。
- [修复] 生图 attempt 遇到认证类失败（`auth_invalid / token_revoked / token_invalid*`）时，先对**同一账号**强制刷新一次 access token 并用新 token 重试一次（`image_auth_token_retry`）；失败才进入原有跨账号切换。避免客户端拿到 401，也避免把已经轮换好的账号丢掉。
- 说明：网关租约里确实已吊销、且刷新也失败的账号（refresh_token 失效那批）仍会走跨账号重试，最多 4 个账号后返回认证错误——这是账号池质量问题，不是选号风暴。

### 验证

- 全量测试 704 用例：703 通过 / 1 跳过
- 线上 8 并发压测：回填（1.9.27 基线：4 成功 / 4 个 401；本次目标 0 个 401）

## [1.9.27] 2026-11-19 04:55

修复并发批量请求下的 `503 no_available_account` 根因：不再对每个网关租约做现场 `/me` 校验（批量时形成探测风暴 → 401/刷新竞态 → 全部候选被拒）。

### 背景（线上复现）

- 1.9.26 部署后，用真实 HTTP 并发 8 笔 `/v1/images/generations` 压测：**8/8 全部 3.5–4.4 秒内返回 503**；
- 调试日志 `image_account_selection_failed` 的 `reasons`：每轮 `InvalidAccessTokenError` 2–4、`RefreshCredentialsChangedError` 0–2，`attempts=12`、`cache_hits=0`；
- 解释：并发请求时每个候选都要现场 `/backend-api/me` 校验（每请求最多 3 候选 × 4 轮），短时间内对上游/代理形成 `/me` 探测风暴，401/刷新竞态被当成「账号不可用」，12 个候选全部被拒 → 503。账号池本身 10,125 个可用。

### 修复

- [修复] 新增「信任网关租约」选号快路径（`QINGMENG_IMAGE_SELECTION_TRUST_GATEWAY`，默认开）：Go 网关已经维护 ready 索引，租约只做**本地**状态/计划/能力筛选（不联网、不探测）即返回；真正失效的凭据会在第一次生图尝试里暴露，由既有的跨账号重试处理，不再在选号阶段把整批请求判死。
- [修复] 保留原有严格校验路径：设置 `QINGMENG_IMAGE_SELECTION_TRUST_GATEWAY=0` 即回到 1.9.26 行为（内含刷新竞态恢复、deadline 夹紧）。
- [优化] 选号日志新增 `source=gateway_trust` 来源标记，便于区分「信任租约」与「联网校验」成功。

### 验证

- 新增 2 个用例（gateway_trust 不探测、跳过本地已知失效候选），`test_parallel_probe_selection.py` 夹具显式关闭信任路径以继续覆盖严格校验
- 全量测试 704 用例：703 通过 / 1 跳过
- 线上 8 并发压测：回填

## [1.9.26] 2026-11-19 04:40

继续修复「系统侧」失败（上游长尾不动）：已出图的请求不再被总预算杀在存盘，选号 30 秒上限真正生效，并为 OAuth 刷新竞态补上等待窗口。

### 修复

- [修复] 已下载/放大完成的图片不再因请求总截止时间在**存盘阶段**被杀（11/19 的 12 笔 `task_interrupted` 中 7 笔属此类：第二次尝试已 resolve+download 成功，只差写盘）；下载/生成阶段仍受预算约束，仅放开交付这一步。
- [修复] 选号 30 秒上限真正生效：`selection_deadline` 下传到并行探测、轻量 `/me` 与全量 `fetch_remote_info` 的每次调用，剩余 <0.5 秒直接按超时退出，不再出现 37/77/116 秒的选号慢失败。
- [修复] OAuth 刷新竞态恢复增加「等待并重新解析最新 token」窗口（最多 3×200ms、受选号 deadline 约束）：批量刷新提交后约 200ms 新凭据才可见，原先恢复函数看到「token 未变」就放弃，导致并发请求在竞态窗口内被误判 `no_available_account`。
- [优化] `image_account_selection_failed` 保留 `reasons` 统计，便于区分账号失效 / 刷新竞态 / 上游超时。

### 失败分类结论（11/19 00:00–04:30，独立复核）

- 34 笔失败中**纯上游仅 2 笔（6%）**：`image_poll_timeout`（SSE 断流 + 结果落盘慢）；
- 其余 32 笔（94%）是本地决策放大：选号刷新竞态 17（1.9.24/25/26 修复）、170s 预算在落盘前杀单 12（本版修复）、选号 30s 上限失效 3（本版修复）；
- 14 笔 >120s 慢请求：主因上游 poll/SSE 长尾（conversation_stream 33s + poll_wait 53s，重试放大），本机落盘/出口/锁均正常，不改。

### 验证

- 新增 `tests/test_image_result_deadline_delivery.py`、`tests/test_account_selection_deadline.py`，与 `tests/test_selection_refresh_race.py` 合计 8 个用例
- 全量测试 702 用例：701 通过 / 1 跳过

## [1.9.25] 2026-11-19 04:10

修复 1.9.24 刷新竞态分支的构造参数错误（`RefreshCredentialsChangedError` 不接受位置参数），该错误会让选号直接抛内部 TypeError，仍表现为 `no_available_account`。

### 修复

- [修复] 选号刷新竞态分支改为用捕获到的异常对象计数（原写法 `RefreshCredentialsChangedError("refresh_race")` 触发 `__init__() takes 1 positional argument but 2 were given`，被外层捕获后返回「image account selection failed internally (TypeError)」）。
- [修复] 该分支现在能真正走到 `_recover_after_refresh_race`：解析最新 token → 轻量 `/me` 校验 → 继续使用该账号。

### 验证

- 容器内连续 12 次选号压测：1.9.24 出现 8 次内部 TypeError；1.9.25 修复后 0 失败（发布后回填）。

## [1.9.24] 2026-11-19 04:00

修复并发请求下账号选择被 OAuth 刷新竞态误判为「无可用账号」而返回 503 的问题；选号失败日志补齐失败原因统计。

### 背景（11/19 凌晨批量提交时的 503）

- 03:47–03:53 批量提交图片请求时，10 笔请求在 0.1–2.7 秒内返回 `503 no_available_account`；
- 容器内复现：连续 12 次选号有 4 次失败（日志 `attempts=12, remote_checks 2–4, cache_hits=0`）；
- 定位：失败候选走完整远程校验 `fetch_remote_info` 的刷新预检时抛出
  `RefreshCredentialsChangedError('OAuth refresh credentials changed during refresh.')`
  —— 同一账号被并发请求 / 令牌刷新器同时刷新，凭据版本变化被当成「账号不可用」丢弃，
  4 轮候选全部撞上后返回 503。**属系统侧问题，并发越高越容易触发。**

### 修复

- [修复] 选号遇到 `RefreshCredentialsChangedError` 不再丢弃候选：解析最新 access token、租用其图片槽位并做一次轻量 `/me` 校验，成功即返回该账号（`_recover_after_refresh_race`）。
- [修复] 轻量探测路径同样处理刷新竞态，避免 `/me` 探测期间发生的凭据轮换被当作账号失效。
- [优化] `image_account_selection_failed` 日志新增 `reasons` 字段（按异常类型计数），后续可直接区分「账号失效 / 刷新竞态 / 上游超时」。

### 失败分类结论（11/19 00:00–04:00 实测）

- `task_interrupted` 12 笔、`image_poll_timeout` 2 笔：上游生成长尾（`raw_error=image request deadline exceeded before asset storage`），按规则只记录；
- `no_available_account` 20 笔：本次定位的系统侧刷新竞态，本版修复；
- 慢请求（>120s 共 14 笔）：全部带 `stream_error_ms` 69–121s + `poll_wait_ms` 41–55s，属上游 SSE 断流与结果落盘长尾，非本机。

### 验证

- 新增 `tests/test_selection_refresh_race.py`（3 用例：竞态恢复返回新 token、无新 token 时放弃、探测失败时释放新槽位）

## [1.9.23] 2026-11-19 03:20

修复更新中心在「宿主机 UTC / 应用容器 Asia/Shanghai」时区不一致时，把在线的宿主机更新代理误判为离线（表现为「宿主机更新代理未就绪，一键更新不可用」）。

### 修复

- [修复] 宿主机更新代理在 `state.json` 中写入 `updated_epoch` 绝对时间戳；应用侧优先用它判断心跳是否新鲜。
- [修复] 旧格式 `updated_at`（宿主机本地时间）同时按 UTC 与容器本地时间解析，任一接近当前时间即视为代理存活，不再受时区差 8 小时影响。
- [修复] 更新中心的待处理请求过期判断保持容器本地时间语义，避免误删刚提交的更新请求。

### 验证

- `tests/test_update_service.py` 增至 11 用例，覆盖 UTC 文本心跳与 epoch 心跳两种格式
- 线上按「发布 1.9.23 镜像 → 宿主机代理拉取并重启」链路验证一键更新（详见发布报告）

## [1.9.22] 2026-11-19 03:10

新增控制台「更新中心」：检测 GitHub 仓库最新版本、一键更新并自动重启容器；同时修复容器更新后更新日志页面打不开的问题。

### 新增

- [新增] `GET /api/system/update/check`：读取本地 VERSION 与 GitHub 仓库标签比对（匿名 API、5 分钟缓存、`force=1` 可强刷），返回最新版本、发布页、CHANGELOG 摘录与宿主机更新代理状态。
- [新增] `POST /api/system/update/apply` + `GET /api/system/update/status`：把更新请求写入 `<data>/update/request.json`，由宿主机代理 `/root/qm_update_agent.sh`（cron 每分钟）执行 `docker pull ghcr.io/3121871622/chatgpt2api:<ver>` → 备份旧 tag → `docker compose up -d --force-recreate`，进度写回 `state.json`；应用容器不需要挂载 docker.sock。
- [新增] 更新日志弹窗内置「更新中心」：打开即自动检测，显示当前/最新版本与发布页，支持一键更新、进度轮询，更新完成后页面自动刷新。
- [新增] 一键更新前自动备份当前镜像 tag（`*-preupdate-<时间>`），失败可在宿主机回滚。

### 修复

- [修复] 容器更新后浏览器可能缓存旧 `index.html`，它指向已被替换的哈希 bundle，表现为控制台空白或「更新日志」点不开；现在 `index.html` 统一返回 `Cache-Control: no-cache, must-revalidate`，每次加载都会取新壳。
- [修复] 更新日志弹窗读取失败时增加「重试」入口，不再只显示错误文本。

### 验证

- 新增 `tests/test_update_service.py`（9 用例：版本解析、GitHub 对比、失败降级、一键更新校验与请求落盘、代理心跳）
- 全量测试 692 用例：691 通过 / 1 跳过
- 前端 `npm run build` 通过（tsc + vite）
- 线上验证结果见发布记录

## [1.9.21] 2026-11-19 02:10

补齐 1.9.20 出口健康度补丁的两个缺口，并给出近期「报错偏高 / 慢调用变多」的量化归因。

### 归因（运营机 24 小时对比）

| 时段 | 调用 | 失败 | 失败率 | 平均耗时 |
|---|---|---|---|---|
| 11/14–11/16 20:00（图片出口直连） | 6,879 | 23 | **0.33%** | **37.4s** |
| 11/16 21:00–11/19 01:00（图片出口代理组） | 7,524 | 133 | **1.77%** | **54.0s** |

- 图片出口组 `pg-cc90e14b27` 于 11/16 21:14 生效，失败率 ×5.4、平均耗时 +44%。
- 断流不是单个坏节点：5 个出口 24h 断流率 6.9%–10.4%（出口3 最差 10.4% / p95 129s，出口4 失败率最低 0.8%）。
- 断流代价：带 `stream_error` 的 219 笔里 137 笔靠 poll 救回（平均总耗时 125.9s）、82 笔最终失败（断流 95.7s + 轮询 54.2s）。
- `account_wait` p95 22s 的主因是**全局 account 锁排队**（slow_waits 16,997、max_wait 79.5s；slow_holds 仅 17、max_hold 3.26s），与出口无关，列为 1.9.22 待办。

### 修复

1. `_recover_after_image_stream_timeout`：断流发生时立即向出口健康度上报一次失败（`image_stream_interrupted` / `image_stream_timeout`），并标记该次 attempt；请求最终成功返回时不再上报 `ok=True`，避免把连续失败清零，让真正爱断流的节点能进入冷却。
2. 断流类失败使用 **5 次连续**阈值（`EGRESS_STREAM_FAILURE_THRESHOLD`），连接类失败仍为默认 3 次：5 个节点断流率接近，3 次阈值会让它们被同一条上游抖动集体冷却。
3. 1.9.20 的 n 语义修复已在运营机验证生效：01:54:28 调试日志出现 `image_result_excess_images_dropped kept=1 duplicates=1`，对应调用记录 `requested=1 / succeeded=1`。

### 验证

- 全量测试 683 用例：682 通过 / 1 跳过（新增出口阈值与断流归因用例）
- 线上冒烟（1.9.20）：`POST /v1/images/generations` n=1 返回 `data` 长度 1；新限制事件已触发
- 待观察：图片出口是否切回直连需业务决策（直连期失败 0.33% / 37.4s，代理期 1.77% / 54.0s）

## [1.9.20] 2026-11-19 01:55

修复图片接口的 `n` 语义（单槽位被上游挂多图/重复图时会超量返回），并把 SSE
断流/超时纳入图片出口健康度，缓解近期的慢调用与报错偏高。

### 背景一：n=1 却返回 2–6 张图

- 运营机最近 24 小时 3,792 笔调用里，**385 笔（10.2%）请求 n=1 但实际返回 2–6 张**
  （2 张 345、3 张 33、4 张 5、5 张 1、6 张 1）；前一日同口径 80/867（9.2%）。
- 调试日志（11/05–11/18，36,470 个单 slot 会话）里 **4,308 个（11.8%）slot
  一次解析出 2–8 张图**，11/18 升至 21.6%（652/3,018）。
- 根因：`format_image_result` 处理并返回上游会话里附带的**全部**图片；上游经常
  给一个 slot 挂多张（常见是同一张图的不同 URL / 重复字节），于是响应
  `len(data) > n`。调用详情里「生成 N 张图片（请求 1 张）」就是这个状态，
  此前只有兜底文案，没有在响应层截断。

### 修复

1. `format_image_result(..., max_images=1)`：解码后先按内容 SHA-256 去重，再截断到
   `max_images`；被丢弃的图不再执行放大/转码/存盘。`n>1` 时每个 slot 各 1 张，
   响应总量不会超过 n。新增日志事件 `image_result_excess_images_dropped`
   （kept / duplicates / excess）。

### 背景二：近期断流与慢调用

监测窗口（最近 500 笔完成调用）：成功 462 / 失败 17，成功率 96.5%；avg 65.8s、
p95 118.6s；**断流请求 43 笔（8.6%）**、总耗时 >120s 的 25 笔、account_wait
p95 22.2s。失败以 `task_interrupted`（上游截止前未写入 asset storage）和
`image_poll_timeout` 为主，慢请求的 slow_reason 基本是 `upstream_stream_error`。
当前出图走图片出口代理组（5 个节点）；11/17 及以前的直连时期，断流型失败是每日个位数。

2. `EGRESS_FAILURE_CODES` 增加 `image_stream_interrupted` / `image_stream_timeout`：
   断流此前只触发换号、不进入出口冷却，出问题的节点会持续吸收请求并制造
   160–240 秒慢调用；现在同一出口连续 3 次断流即进入冷却（60–1800 秒），
   其余节点或回落出口继续服务。

> 本次不改上游超时/轮询预算：上游生成慢（p95 conv_stream 55 秒）与 asset storage
> 超时属于上游长尾，缩短预算只会把「慢但可用」的请求误判成失败。

### 验证

- 新增 `tests/test_image_output_limit.py`（单 slot 3 图→1、重复字节去重、
  `max_images=2`、单图不变）
- 新增 `tests/test_egress_failure_attribution.py`（断流计入 egress 健康度、
  账号类失败不计入）
- 全量测试 681 用例：680 通过 / 1 跳过（console assets 未构建）

## [1.9.19] 2026-11-17 12:20

修复图片链路的多处串行瓶颈与 8 个真实缺陷，并把放大/转码/存盘的耗时纳入监控。

> 性能部分的定位需要说明：实测后处理（放大+存盘 < 1.6 秒）不是瓶颈，真正的耗时
> 在上游生成（p50 23.8 秒）。下列并发改造的价值在于「并发时不再互相阻塞」和
> 「多图请求不再付串行之和」，而非缩短单图的关键路径。

### 背景：耗时到底花在哪

对运营机最近 50 笔成功调用做阶段拆解（单位 ms）：

| 阶段 | p50 | p90 | max |
|---|---|---|---|
| 总耗时 | 38,101 | 72,513 | 104,712 |
| 上游生成 conv_stream | 22,812 | 42,224 | 62,606 |
| ├ SSE 流 | 14,611 | 15,028 | 30,066 |
| └ 等待结果轮询 | 3,039 | 12,310 | 29,473 |
| 上传参考图 | 4,367 | **24,963** | 38,444 |
| 下载出图 | 3,355 | **19,129** | 32,793 |

**结论：耗时主要在上游生成，后处理占比很小。** 1.9.19 上线后用真实埋点复核 12 笔（ms）：

| 阶段 | p50 | max |
|---|---|---|
| `conversation_stream_ms` | 23,787 | 37,146 |
| `download_ms` | 2,583 | 5,357 |
| `upscale_ms` | 0 | 752 |
| `store_ms` | 0 | 837 |

即后处理（放大+存盘）合计不到 1.6 秒，不是瓶颈。按正确口径再算残差
`stream_ms - 外层各阶段之和`：**p50 = -3,484ms，max = +3,735ms**，基本为零 ——
说明各阶段已完整覆盖耗时，不存在未计量的黑洞。

> 更正：本条目初稿曾称「未计量部分最高 26.8 秒，实测就是放大+转码+存盘」。
> 该结论错误 —— 当时把 `poll_wait_ms` / `poll_request_ms` 也当作独立阶段扣减，
> 而这两项本就嵌套在 `conversation_stream_ms` 内部，重复扣减制造了虚假缺口。
> 新增的埋点正是用来自证这一点的，故保留更正记录。

### 串行瓶颈（性能）

1. **下载逐张串行**：`download_image_bytes` 是普通 for 循环，多图请求付各张之和。实测 `url_count` 分布为 1:789 / 2:120 / 3:24，约 13% 的调用是多图。改为有界并发（最多 4 个 worker），结果保持输入顺序，单图仍走无线程池的快路径。
2. **一张参考图 3 次串行往返**：`_upload_image` 依次 POST 建文件记录 → PUT 到签名 Blob URL → POST 标记 uploaded，且多图之间也是串行推导。新增 `_upload_images()` 并行处理多图，这正是 `upload_ms` p90 达 25s 的原因。
3. **放大用全局锁**：`_UPSCALE_LOCK = threading.Lock()` 使整个服务同时只有一张图能放大，且每次都要 spawn 一个 node 子进程。改为 `BoundedSemaphore(4)`（可用 `QINGMENG_UPSCALE_CONCURRENCY` 调整），并发有界但不再互相阻塞。
4. **无埋点**：`format_image_result` 内放大/转码/存盘三段完全没有计时。新增 `upscale_ms` / `convert_ms` / `store_ms` 三个指标，贯通 monitor_contract、realtime_monitor、monitor_view、request_detail_view。

### 缺陷修复

5. **宽高比误判（变形）**：`upscale_image_if_needed` 用 `source[0] >= target[0] and source[1] >= target[1]` 判断是否需要放大。源 1672x941 请求 1024x1024 时高度 941 < 1024，于是被强制拉伸成正方形 —— 既变形又白跑一次 node 子进程。改为按像素总量比较（`_needs_upscale`）。日志中确有此类记录。
6. **EXIF 旋转坐标系不一致**：判断尺寸用未旋转的原始尺寸，`_pillow_lanczos` 却先 `exif_transpose` 再缩放，orientation=5..8 时两个坐标系颠倒。新增 `_oriented_size()`，只读 EXIF tag（`Image.open` 惰性，不解码像素）。
7. **JPEG 透明区变黑**：放大路径对 RGBA 直接 `convert("RGB")`，而 `convert_image_output` 会先贴白底。导致同一张图是否被放大决定了背景色。统一为白底合成。
8. **`b64decode` 无保护**：上游偶发返回带 `data:` 前缀或截断的 payload 时抛 `binascii.Error`，整批失败，且此前已 `save_image_bytes` 的图片成为孤儿文件。改为单条 try/except + 剥离 data: 前缀。
9. **按内容去重吞图**：`if content not in images` 用 bytes 等值去重，同 prompt 确定性输出两张相同图时 n=2 只返回 1 张，且 8MB 图两两全量比较。改为按 URL 去重。
10. **partial 回调全表落盘**：`image_result_callback` 每次（n 张图就是 n 次）在 `self._lock` 内重写整个 `image_tasks.json` 及其 `.bak`，且 payload 含 base64。改为 `persist=False`，只有终态落盘。
11. **轮询预算被放大**：Go gateway 轮询耗尽预算返回空后重置时钟，使 `timeout_secs=120` 实际可达 240s；轮询内层 `_query_backend_tasks(5.0)` 与 `_get_conversation(60)` 使用固定超时，只管在轮次开头检查剩余，可超出预算 65s。两处都改为 `min(固定值, _remaining())`，并对 gateway 路径设总预算上限。
12. **PIL 缓冲泄漏**：`_upload_image` 中 `Image.open()` 未关闭，且 `_local_image_path` 被解析两次。改为 with 块 + `_decode_image_input()` 一次性返回数据与路径。

### 并发安全

`curl_cffi` 的 Session 内部持有共享句柄，不能跨线程驱动。并发路径为每个 worker 新建独立 session（同代理/校验设置、同 header），用后立即 `close()`，避免句柄累积。

### 验证

+ 全量测试 **674 passed / 1 skipped**（新增 12 个测试：并发下载保序、并发上传保序、session 关闭、单图不启线程池、失败传播、像素预算判定、宽高比不变形、信号量类型）
+ 版本号统一为 1.9.19：`VERSION` / `pyproject.toml` / `web-vue/package.json` / `docker-compose.yml` / `docker-compose.qingmeng.yml` / `uv.lock`

### 未采纳的排查建议

+ **MIME 兜底返回 `image/png`**（BMP/TIFF 会被当成 PNG 存储与转码）—— 改动面覆盖存储扩展名、`content_type`、`convert_image_output` 的相等性判断，需要独立设计，本轮不动。
+ **GIF 裁剪按"只要有 GIF 就丢弃全部非 GIF"** —— 现行为是为 n=1 时丢掉 2.6 的 PNG 封面，改成按数量判断可能让封面重新计费，需要与上游行为对齐后再改。
+ **部分 URL 解析成功就吞掉失败** —— 需要引入"部分成功"语义到 `ImageOutput`，属于契约变更，留待后续。

## [1.9.18] 2026-11-16 03:55

修复 GIF / 图生图请求大量报 `no_available_account` 的根因：把"未验证"误判为"不支持"。

### 背景

运营机持续出现 `The image generation tool encountered an error. Please try again.`（503 / `no_available_account`）。实测池中能力分布：

```
总账号 10186
file_upload      7790
gif               323
gif + file_upload 113   ← 仅 1.1%
```

### 根因

`image_capabilities` 只在**成功生成后**才写入（`account_scoring.record_image_result`），所以"没有 gif 记录"只代表该账号从未被要求生成过 GIF，不代表它不支持。但代码把缺失记录当成硬性不支持：

+ `conversation.py` 对 `gif` / `file_upload` 做硬性校验，缺失即释放账号并重新选号；
+ `account_service._acquire_next_candidate_token()` 同样按能力硬过滤候选；
+ `_require_hard_capability()` 在"无账号声明该能力"时直接抛错。

结果：GIF / 图生图请求被限制在 113 个账号里，其余 10073 个健康账号被永久排除，池子实际被压缩到 1.1%，表现为大量 503。

这与 `account_scoring.capability_match_score()` 的设计矛盾——那里明确注释"未知能力是偏好不是硬过滤，新池子仍应能服务请求"。

### 修复

+ 移除 `conversation.py` 中 `gif` / `file_upload` 的后置硬校验及其计数/放弃逻辑。
+ 移除 `_acquire_next_candidate_token()` 的候选能力过滤与 `capability_skipped` 机制。
+ 移除 `_require_hard_capability()` 前置硬性检查。
+ 能力继续通过 `capability_match_score()` 作为**软偏好**参与打分（有记录的账号优先），真实不支持的上游错误照常进入既有失败/重试流程。

### 验证

+ Python 全量：662 passed，1 skipped。
+ 重写 `tests/test_capability_selection.py`：锁定"能力不得排除候选"的语义（缺失 gif 记录仍可选、无能力账号仍可用、不泄漏图片槽位、有记录者打分更高）。

## [1.9.17] 2026-11-16 03:50

补齐能力过滤对 token 别名的识别。

### 修复

+ [修复] `_acquire_next_candidate_token()` 的能力检查用 `self._accounts.get(access_token)` 直接查表，但租约返回的 token 可能是 token 轮换别名，查不到时 `image_capabilities` 被判为"未知"而放行，账号仍被交给调用方，再由后置过滤逐个拒绝。改用锁内 `_resolve_access_token_locked()` 解析后再查表，并把解析后的名字一并加入已跳过集合。
+ 现象：1.9.16 上线后 `no_available_account` 仍在 02:31–02:52 集中出现 3 笔（精灵图请求），虽然失败耗时已从 84 秒降到 5.2 秒。

### 验证

+ Python 全量：663 passed，1 skipped。

## [1.9.16] 2026-11-16 02:10

让能力不足的请求快速失败，而不是空转一分多钟。

### 修复

+ [修复] `conversation.py` 的能力后置过滤在连续 100 次不匹配后才放弃，每次不匹配都要做一轮完整选号（含全池能力扫描），实测失败请求要 **84 秒**才返回 503。1.9.14 已在选号阶段过滤硬性能力，后置过滤只是兜底，因此把阈值降到 5 次（新增常量 `_CAPABILITY_REJECTION_LIMIT`），失败耗时从 ~84s 降到 ~4s。
+ 触发场景：GIF 图生图请求（prompt 含 GIF + 带参考图），需同时具备 `gif` 与 `file_upload` 能力，池中同时满足的账号不足时的兜底路径。

### 验证

+ Python 全量：663 passed，1 skipped。

## [1.9.15] 2026-11-14 23:00

修复图片放大器失效问题。

### 修复

+ [修复] `image_upscale_service._target_size()` 只认 `WIDTHxHEIGHT` 字面格式，不认 `2k`/`4k`/`8k` 别名，导致用户传入常用分辨率名称时解析失败返回 `None`，放大直接跳过。新增 `_K_ALIASES` 映射：`2k→2048×2048`、`4k→4096×4096`、`8k→8192×8192`，大小写不敏感。
+ [修复] `upscale_image_if_needed()` 在目标尺寸大于源尺寸时（即需要放大），仍被 `config.image_upscale_enabled`（默认 `False`）拦截返回原图。用户明确指定了比原图更大的分辨率，意图放大是无歧义的，全局开关只应管控自动/后台放大，不应拦截显式请求。移除该拦截；降档（target < source）路径仍受 `image_downscale_to_requested` 控制，行为不变。
+ 同步修复 `chatgpt2api-next` 中同一文件（逻辑相同，结构略有差异）。

### 验证

+ Python 全量：663 passed，1 skipped。
+ 新增/更新测试：`test_explicit_target_upscales_even_when_disabled`、`test_k_alias_parses_to_square`、`test_k_alias_uppercase_parses`、`test_disabled_returns_original_for_oversized_source`，共 8 个放大器测试全部通过。

## [1.9.14] 2026-11-14 13:20

修复 GIF / 文件上传类请求因能力过滤位置不当导致的选号失败。

### 修复

+ [修复] 图片选号对 `gif` / `file_upload` 做了硬性能力校验，但校验发生在"选完号之后"：调用方拿到账号后若不匹配就释放并重新请求，连续 100 次不匹配即放弃。池中支持 `gif` 的账号仅 252/9134（2.8%），按队列顺序随机命中概率约 3%，实测 GIF 请求失败率约 7%，且失败前空转约 100 秒才返回 503（今日 4 笔 `no_available_account`，平均 101.4 秒）。
+ [修复] `_acquire_next_candidate_token()` 新增 `required_capabilities` 参数，在租约获取处直接跳过已记录能力不满足的账号，并把该账号加入排除集合，避免调用方反复拿到同一个不可用账号。释放使用既有 `_release_image_slot_locked()`，同时归还 inflight 计数与选号索引租约，不破坏配额记账。
+ [修复] 新增 `_require_hard_capability()` 前置检查：当池中既没有任何账号声明该能力、也不存在能力未知（空能力表）的账号时，立即抛错，不再让请求阻塞到超时。这样可以避免修复后在无可用能力时进入等待循环。
+ [修复] `get_available_access_token()` 的主选号与"三选一"并行预检两条路径都透传 `required_capabilities`。

### 说明

+ 能力表为空的账号仍视为可选（从未分类，可能可用），保留新池子服务 GIF 请求的能力。
+ `ImageAccountSelectionError` 会把未登记的 kind 归一化为 `unavailable`（同样的 503 映射），本次未改变该错误映射语义。

### 验证

+ Python：660 passed，1 skipped。
+ 新增 `tests/test_capability_selection.py`：能力缺失账号被跳过、无能力账号时快速失败、空能力表仍可选、跳过过程不泄漏图片槽位。

## [1.9.13] 2026-11-14 01:10

继续降低账号快照重载时的锁持有时间。

### 修复

+ [修复] 快照重载路径 `_refresh_accounts_snapshot_if_stale()` 在持有账号锁时对全池 10,277 个账号执行 `deepcopy`，每次存储 revision 变化（账号治理删号、watcher 更新额度）都会触发，锁被占用 2–6 秒，导致 `_refresh_accounts_snapshot_if_stale`、`get_account`、`_record_token_refresh_error`、`resolve_access_token` 等调用方排队。实测运营机 `slow_waits` 半小时内从 1 增至 430、`max_wait` 从 1043ms 升至 5695ms。
+ [修复] 将该 `deepcopy` 提到获取账号锁之前执行（只读取调用方传入的私有 dict，无并发可见性风险），锁内仅保留原子赋值与运行时索引重建。`_apply_account_view_locked()` 新增可选参数 `prepared_persisted`，其余 5 个调用点行为不变。

### 说明

+ `_build_account_store()` 会写入 `_by_management_id`、`_token_order`、`_group_counts` 与 `_selection_index`，这些状态必须与 `_accounts` 的替换处于同一临界区，因此仍保留在锁内。

### 验证

+ Python：655 passed，1 skipped。

## [1.9.12] 2026-11-13 12:40

消除账号池全量扫描持锁导致的锁等待恶化。

### 修复

+ [修复] `list_expiring_access_tokens()` 原先在持有全局账号锁的情况下遍历 10,279 个账号并对每个账号解码 JWT（`_token_needs_refresh`）与解析时间戳。流量上升后该函数持锁 1–2 秒，导致账号写入路径 `_update_account_impl` 排队等待，运营机实测 `max_wait` 从 2.8 秒升至 9.1 秒、`slow_waits` 半小时增加 48 次。改为锁内只复制账号引用快照（亚毫秒），全部过滤逻辑移出锁外执行。
+ [修复] `list_limited_tokens()` 同样改为快照后锁外过滤，避免全量遍历期间阻塞账号更新。
+ [修复] `list_quota_probe_tokens()` 同样改为快照后锁外过滤。
+ [修复] `list_normal_tokens()` 同样改为快照后锁外过滤。

上述四个方法由 `account-lifecycle-watcher` 在同一轮循环中依次调用，此前累计持锁时间可达数秒。

### 验证

+ Python：655 passed，1 skipped。
+ 新增回归测试 `test_expiring_scan_does_not_hold_account_lock_while_filtering`：在 JWT 检查执行期间以非阻塞方式抢锁，断言锁已释放。

## [1.9.11] 2026-11-13 08:45

全面修复 Go 上游代理的三处缺陷（SSE 流代理 + 轮询路径均受影响）。

### 修复

+ [修复] **extractImageIDs 覆盖不完整**：原实现只扫描 `content.parts` 的结构化字段，完全遗漏了 `metadata` 里的 `asset_pointer`、深层嵌套的 `asset_pointer`、`sediment://` 格式和 `file_00000000<24hex>` 裸 ID。新实现改用对整个消息对象进行递归的字符串扫描（`walkJSON`），与 Python `_extract_image_reference_ids` 完全对齐。
+ [修复] **sediment:// ID 完全没有提取**：新增正则 `sediment://([A-Za-z0-9_\-]+)` 并填充到 `PollResponse.SedimentIDs`，对齐 Python 的 `SEDIMENT_ID_RE`。
+ [修复] **裸 file_00000000... 格式未支持**：新增正则 `\bfile_00000000[a-f0-9]{24}\b`，对齐 Python 的 `REAL_IMAGE_FILE_ID_RE`。
+ [修复] **SSE 代理透传 Content-Encoding 导致双重解压**：tls-client 已经解压响应体，但原代码将上游 `Content-Encoding: gzip/br` 头原样转发给 Python，造成 requests 再次解压产生乱码。新增 hop-by-hop header 过滤，明确删除 `Content-Encoding`、`Transfer-Encoding` 等头。
+ [修复] **上游真实 HTTP 状态码未传递**：StreamHandler 始终返回 200，Python 侧 `ensure_ok` 无法检测非 200 响应。新增 `X-Upstream-Status` 响应头携带上游真实状态码。
+ [修复] **轮询路径未支持 Impersonate 参数**：PollRequest 新增 `impersonate` 字段，PollHandler 使用该值选择 TLS 指纹，而非写死 `chrome110`。

### 验证

+ Go：14 个 upstream 测试 + 完整 gateway 测试套件全通过。
+ Python：654 passed，1 skipped。
+ 新增测试覆盖：`TestStreamHandler_ExposesUpstreamStatus`、`TestStreamHandler_DropsContentEncoding`、`TestPollHandler_SedimentIDs`、`TestExtractImageIDs_SedimentAssetPointer`、`TestExtractImageIDs_RawFileID`、`TestExtractImageIDs_InMetadata`、`TestExtractImageIDs_NoDuplicates`。

## [1.9.10] 2026-11-13 08:30

紧急修复 1.9.9 引入的图片全量失败事故（image_poll_timeout）。

### 修复

+ [修复] 1.9.9 的 Go 轮询快速路径向上游请求对话文档时只带了精简请求头，缺少上游必需的 `X-OpenAI-Target-Path` / `X-OpenAI-Target-Route` 及浏览器指纹头，上游拒绝后 Go 空转至 60 秒超时；同时该路径失败后直接抛 `ImagePollTimeoutError`，导致 Python 原有轮询路径完全没有机会执行。结果 01:00–08:15 图片调用近乎全失败（每小时失败 45–298 笔）。
+ [修复] 轮询快速路径改用 `self._headers(conv_path)` 的完整上游请求头集合（含 target path/route 与全部指纹头）。
+ [修复] Go 轮询未返回结果时不再短路，回落前重置计时起点，让 Python 轮询仍获得完整预算。

### 变更

+ [变更] Go 上游代理改为显式开关，默认全部关闭：`UPSTREAM_GATEWAY_STREAM=1` 才启用 SSE 流代理，`UPSTREAM_GATEWAY_POLL=1` 才启用轮询代理。未设置时行为与 1.9.8 完全一致。
+ [变更] 新增 `upstream_gateway_client.stream_enabled()` / `poll_enabled()`，替代原先只要配置了 URL 或 token 就启用的行为。

### 验证

+ Python：637 passed，1 skipped。
+ 运营机回滚验证：08:15 前每 5 分钟失败 19–27 笔、成功 0–2 笔；回滚后 08:15 起成功 6 笔、失败 0 笔，恢复 100%。

## [1.9.9] 2026-11-13 00:30

Go 上游代理：SSE 流转发 + 图片轮询，释放 Python 线程。

### 新增

+ [新增] gateway/internal/upstream/proxy.go：Chrome110 TLS 指纹 SSE 流代理（POST /v1/upstream/stream）和对话文档轮询（POST /v1/upstream/poll），Python 侧所有业务逻辑不变，只把网络 IO 委托给 Go。
+ [新增] services/upstream_gateway_client.py：Python HTTP 客户端，UPSTREAM_GATEWAY_TOKEN 未设时完全跳过，行为与现在一致。
+ [新增] gateway/cmd/gateway main.go 加入 /v1/upstream/stream 和 /v1/upstream/poll 路由，复用 GATEWAY_TOKEN 鉴权（X-Gateway-Token 头），读写超时扩大到 315 秒以支持长 SSE 流。
+ [新增] gateway go.mod 加入 bogdanfinn/tls-client v1.18.1 和 bogdanfinn/fhttp（Chrome TLS 指纹），与 Python curl_cffi 对齐。

### 优化

+ [优化] openai_backend_api.py stream_conversation：payload+headers 准备好后优先走 Go 网关，失败透明回退 Python 路径。
+ [优化] openai_backend_api.py _poll_image_results：无 initial_ids 时走 Go goroutine 轮询，释放 Python 线程。

### 验证

+ Python：637 passed，1 skipped；Go：vet + build + 测试通过。

## [1.9.8] 2026-11-12 16:30

Py+Go 混合架构：Go 选号网关原型，Python 客户端接入，PostgreSQL store 层。

### 新增

+ [新增] gateway/ — Go 1.26 选号租约服务：
  - internal/scheduler：账号索引、SWRR 轮转、评分（freshness + latency + health）、租约并发上限、12 个单元测试。
  - internal/store：PostgreSQL 账号持久化层（auto-schema，upsert/delete/loadAll/countByStatus）。
  - cmd/gateway：HTTP 网关（acquire / release / upsert / remove / stats），Bearer 鉴权，启动时从 PG 加载账号；设置 DATABASE_URL 启用 PG，否则纯内存运行。
  - 共 12 个 Go 测试，vet + build 通过。
+ [新增] services/gateway_client.py — Python 侧 HTTP 客户端，透明接入选号主循环；GATEWAY_TOKEN 未设置时完全跳过，不影响现有路径；10 个测试。
+ [新增] Dockerfile 加入 gateway-build 阶段（golang:1.26-alpine，静态链接），编译出的 /usr/local/bin/qingmeng-gateway 随镜像分发。

### 优化

+ [优化] _acquire_next_candidate_token：GATEWAY_TOKEN 存在时优先向 Go 网关发起 acquire（锁外 HTTP，< 1 ms），成功直接返回，失败透明回退本地索引，不改变原有行为。
+ [优化] release_image_slot：锁释放后通知网关 release（best-effort，失败不抛）。

### 验证

+ Python：637 passed，1 skipped；Go：12 passed，vet + build 通过。

## [1.9.7] 2026-11-12 15:10

限流账号同步按恢复时间跳过，减少账号锁排队。

### 背景

+ 1.9.6 的账号锁诊断显示，慢等待几乎都出在 _update_account_impl（写库发生在全局锁内），最大等待 9.1 秒。
+ 后台 account-watcher 每个周期都会对全部限流账号（约 300–490 个）重新查询并写回，不看上游给出的 restore_at。

### 新增

+ [新增] gateway/：Go 选号租约服务原型（索引、评分、HTTP 接口及测试），尚未接入主流程，运行时不受影响。

### 优化

+ [优化] list_limited_tokens 跳过 restore_at 仍在未来的限流账号：没到恢复时间不再重复远程查询和写库；恢复时间已过或缺失的照常同步，待验证账号仍然排除。

### 验证

+ 新增 5 条限流账号恢复时间过滤测试；全量 Python 测试：627 passed，1 skipped；Go：vet 与测试通过。

## [1.9.6] 2026-11-12 13:20

账号锁诊断：定位选号同一瞬间集体卡住 40–80 秒的原因（只加观测，不改选号行为）。

### 背景

+ 1.9.5 上线后，日志里多笔请求在同一毫秒拿到号，等号 47–71 秒，说明它们在等同一个东西。
+ 选号与账号写库共用全局锁 self._lock（_image_slot_condition 与它是同一把锁），
  但还没有数据证明是谁占着这把锁。本地实测 1 万账号全量对比仅 14ms，写库等待与快照重载仍待证实。

### 新增

+ [新增] services/lock_diagnostics.py：带计时的锁 InstrumentedLock，可替换 threading.Lock，
  同时可作为 Condition 的底层锁；记录等待时长、持有时长、持有者函数名与行号。
+ [新增] 等待或持有超过 1 秒写 account_lock_slow 告警日志，内容含阻塞者（blocked_by）。
+ [新增] /api/system/load 增加 account_lock：最大等待、最大持有、慢等待/慢持有次数、当前持有者、最近 20 条慢事件。

### 验证

+ 新增 5 条锁测试：慢持有、慢等待并指出阻塞者、快速使用不报告、非阻塞获取、可作为 Condition 的锁。
+ 全量 Python 测试：622 passed，1 skipped。

## [1.9.5] 2026-11-12 11:10

选号并行预检：压缩等号时间。

### 背景

+ 1.9.4 之后等号仍在 20–30 秒：主循环先 3 选 1 打分，再对选中的一个做串行轻量预检，
  每个死号约 5 秒，最多试 4 个，最坏情况接近 30 秒的选号上限。

### 优化

+ [优化] 3 个候选现在**一起验证**：先在候选里找“最近 120 秒内已验证过”的号，
  有就直接用，完全不发网络请求；没有则对全部候选并行做轻量 `/me` 预检，取最先通过的，其余释放。
  等号时间由“逐个累加”变成“取最快的健康号”。
+ [优化] 并行预检失败的号仍会记录不可用；401 / token_revoked 照旧走失效清理。
+ [保留] 有候选不能轻量预检（额度未知或类型不匹配）时，仍走原来的串行路径，行为不变。

### 验证

+ 新增 3 条测试：并行取最快通过的、有新鲜缓存时零网络请求、全部失败时释放全部槽位并抛出选号失败。
+ 全量 Python 测试：617 passed，1 skipped。

## [1.9.4] 2026-11-12 00:55

调度 3.0：号池均衡使用 + 选号提速（深度优化）。

### 根因（现场只读诊断 10,279 个账号）

+ 7,469 个用过，**2,810 个健康、有额度、在索引里却从未被选中**；
  它们和被用的账号在同一个 free/web、free/codex 桶里，不是被过滤掉的。
+ 选号队列是 FIFO，每次重启/快照重载都按数据库插入顺序重建，
  轮转回到同一批“头部”账号；频繁部署下头部 ~7k 号被反复用到额度耗尽，
  尾部 ~2.8k 号永远轮不到。这就是“1 万号一天不到 1 万张图却额度紧张”。

### 优化

+ [优化] 索引重建改为**最久未用优先（LRU）**：从未用过的账号排最前，
  其余按 `last_used_at` 从旧到新，同级随机打散，重启不再重置轮转。
+ [优化] 评分新增 `freshness` 公平项：从未用/闲置 ≥24h 的账号最多加权 35%，
  足以压过老号约 10% 的健康优势；刚用过的号不加权。
+ [优化] 候选从 2 选 1 改为 3 选 1（P3C），新号进入比较的概率更高。
+ [优化] 轻量 `/me` 预检失败后直接换号，不再追加最长 8 秒的完整远程检查；
  单个死号成本从约 13 秒降到约 5 秒，401/token_revoked 仍走失效处理。
+ [优化] 远程校验缓存从 20 秒延长到 120 秒，减少一张图 60 秒内的重复 `/me`。
+ [优化] 索引扫描预算 8 → 32，避免队头被排除/占用的号挤空一次取号。
+ [新增] `/api/system/load` 增加 `account_index`（就绪数、桶数、在途、扫描量）。

### 验证

+ 全量 Python 测试：614 passed，1 skipped。
+ 新增调度公平测试：时间格式解析、闲置加权、LRU 入队、新号胜过近用老号、
  轻量预检失败不再追加完整检查。

## [1.9.3] 2026-11-11 23:05

调度索引排除已耗尽额度账号（绘画变慢修复）。

### 修复

+ [修复] `classify_account_for_index` 的 image 就绪判断加入额度条件：
  已知 `quota=0` 的账号不再进入图片选号索引；
  `image_quota_unknown` 仍保留，避免误杀未知额度账号。
+ [修复] 此前索引仍会发放已耗尽账号，每次请求要串行远程校验
  多个 quota=0 账号（现场单笔 account_wait 20–70 秒），
  现在直接从索引层过滤，选号不再为死额度账号付出 8 秒/个的远程检查。
+ [优化] 账号额度更新时通过现有 `add` 重新分类，额度恢复后自动回到索引。

### 验证

+ 全量 Python 测试：608 passed，1 skipped。
+ 新增 quota=0 / quota>0 / 未知额度三种索引分类测试。

## [1.9.2] 2026-11-11 21:10

Free 图像额度回复识别修复（1 项 502 堆积修复）。

### 修复

+ [修复] ChatGPT 返回“你已达到 Free 套餐的**图像**生成请求上限”时，
  旧逻辑只识别“图片”，未识别“图像”，把它误判为 `image_tool_error`
  502，继续切换账号并重复消耗额度。
+ [修复] 工具消息 `system_error` 现在也会先检查额度文本；
  命中后归类为 `image_quota_exhausted`（429），账号进入额度冷却并切换，
  不再把整池 Free 额度耗尽表现成 502。
+ [修复] 对应增加“图像生成请求上限”中文措辞与 tool system_error 单元测试。

### 验证

+ 全量 Python 测试：605 passed，1 skipped。
+ 现场 20:33–20:58 的 4 笔 502 均由该文本误判造成，已按此路径修复。

## [1.9.1] 2026-11-10 03:00

记忆批量动作补 AT 刷新与逐条删除，任务列表增量刷新（3 项修复）。

### 修复

+ [修复] 记忆开启/关闭/清空执行前先 `ensure_access_token`，
  避免使用已过期 AT 导致整批 `token_revoked` 401。
+ [修复] 记忆清空改为先读取 memories，再逐条
  `DELETE /backend-api/memories/{id}`；集合 DELETE 返回 405 时不再误判
  为成功，空列表直接视为已清空。
+ [修复] 账号清空/开启/关闭结果进入统一进度抽屉，
  并保留“记忆已清空/记忆开/记忆关”状态投影。

### 优化

+ 队列轮询并发保护与 3 秒刷新、账号操作进展 `after_sequence` 增量事件
  已在 1.9.0 生效，本轮继续验证。

### 验证

+ 全量 Python 测试：603 passed，1 skipped；前端构建通过。
+ 实测开启记忆成功；清空接口 405 后改为逐条删除路径。

## [1.9.0] 2026-11-10 02:45

账号记忆批量动作、任务进度实时化与统一后台预算（3 项功能/优化）。

### 新增

+ [新增] 账号批量处理新增“批量开启记忆 / 批量关闭记忆 / 批量清空记忆”：
  - 开启/关闭走 `m3m=true/false` 并回读校验；
  - 清空调用 `/backend-api/memories` 并回读剩余数量；
  - 操作进入统一进度抽屉，显示每条账号结果。
+ [新增] `services/task_scheduler.py`：统一计算后台预算
  `总槽位 - 前台预留 - 当前绘画在途`，队列 worker 和记忆 worker
  都从该预算取线程数；绘画在途高时自动收缩后台，不再固定抢线程。

### 优化

+ [优化] 账号操作进度轮询支持 `after_sequence` 增量事件，
  避免每次拉取全部事件造成“任务列表看着卡住”。
+ [优化] 维护页队列轮询增加并发保护（上一轮未返回不再叠加请求），
  轮询间隔缩短到 3 秒，并显示最近更新时间。
+ [优化] 账号状态新增“记忆已清空”“记忆开”等投影。

### 验证

+ 全量 Python 测试：603 passed，1 skipped；前端构建通过。

## [1.8.0] 2026-11-10 02:10

调度 2.0：延迟感知与能力硬过滤（2 项算法优化）。

### 优化

+ [优化] 账号评分加入 `image_latency_ewma_ms` 延迟分：
  成功请求耗时按 EWMA 更新，选号时快号获得更高权重；默认 45 秒为中性值。
+ [优化] GIF / file_upload 能力改为**已知能力硬过滤**：
  账号已有能力记录但缺少所需能力时，本地直接排除并释放槽位，
  不再发起注定失败的上游请求；最多尝试 100 个候选后返回能力不足。
  未建立能力记录的新账号仍允许探索，避免新池被误杀。
+ [优化] 保持健康分、额度紧迫度、套餐权重、Thompson Sampling、
  出口健康和 5% 探索共同参与评分。

### 验证

+ 全量 Python 测试：599 passed，1 skipped。
+ 延迟 EWMA、硬过滤路径已加测试。

## [1.7.4] 2026-11-10 00:35

修复 multipart `/v1/images/edits` 丢失 output_format 字段（1 项修复）。

### 修复

+ [修复] `parse_image_edit_request` 的 multipart 字段白名单漏了
  `output_format` / `output_compression`，导致编辑接口传了格式仍返回 PNG；
  已补齐并实测编辑请求返回 JPEG。

### 验证

+ 全量 Python 测试：598 passed，1 skipped。

## [1.7.3] 2026-11-10 00:15

图片接口兼容 OpenAI `output_format` / `output_compression`（1 项新增）。

### 新增

+ [新增] `/v1/images/generations` 与 `/v1/images/edits` 支持：
  - `output_format`：`png` / `jpeg` / `webp`（`jpg` 自动归一为 `jpeg`）；
  - `output_compression`：0–100，用于 JPEG/WebP 质量。
+ [新增] 不传 `output_format` 时完全保持原有行为（PNG/GIF 原样返回）；
  传了才在上游返回后本地转换，响应 `mime_type` 与实际文件一致。
+ `svg` 明确返回 400，不做静默忽略。

### 验证

+ 全量 Python 测试：598 passed，1 skipped。
+ 新增 PNG→JPEG/WebP、透明通道、无参数保持原图测试。

## [1.7.2] 2026-11-09 12:40

修复上游 413 被误判为账号故障并跨号重试（1 项修复）。

### 修复

+ [修复] `/backend-api/f/conversation` 返回 413 时归类为
  `image_payload_too_large` 请求级失败：不再切换账号、不标记账号故障，
  直接向客户端返回“图片或请求体过大”的明确提示；避免一次大图请求
  连换 4 个账号、耗时 50 秒并制造多条 413 失败记录。

### 验证

+ 全量 Python 测试：594 passed，1 skipped。

## [1.7.1] 2026-11-07 11:35

账号状态加入记忆标识，额度增加分布统计（2 项优化）。

### 优化

+ [优化] 账号列表状态列显示“正常 / 记忆关”“正常 / 记忆失败”
  “正常 / 记忆开”“正常 / 记忆未检测”；失败状态标红。
+ [优化] 账号统计新增 `quota_distribution` 与 `low_quota_count`：
  按 0、1–5、6–20、21+ 分桶，便于解释“7 千账号为什么只有 7 万额度”。

### 验证

+ 全量 Python 测试：592 passed，1 skipped；前端构建通过。

## [1.7.0] 2026-11-07 10:30

队列闭环、密钥用量账本、记忆失败闭环、Thompson 调度与巡检工具（7 项）。

### 新增

+ [新增] 账号操作进度携带 `job_id`；前端停止按钮真正调用
  `/api/system/queue/{job_id}/cancel`，任务取消后由队列 on_finish 收口。
+ [新增] 密钥图片用量事件账本（最近 100 条）：
  `GET /api/auth/users/{key_id}/usage`，记录 request_id、模型、reserve/refund；
  图片、编辑、聊天生图、Responses 图片工具都计入额度。
+ [新增] 记忆关闭失败账号可重试：
  `POST /api/accounts/memory/retry-failed`；401/token_revoked 自动走失效账号处理；
  设置页“凭据体检”新增重试入口。
+ [新增] Thompson Sampling：维护 Beta 成功/失败参数，选号评分带采样；
  继续保留额度紧迫度、套餐权重和 5% 探索。
+ [新增] 队列面板显示 check / refresh / sync 三条 lane 的积压；
  低可用告警新增队列积压告警（> max(500, 账号总数)）。
+ [新增] `scripts/_load_test_1_7.py` 只读压测脚本，覆盖 version/load/queue/account-list。

### 优化

+ [优化] 图片选号在缓存额度为正时先做一次 `/backend-api/me` 轻量探活，
  避免每次都走 `/me + init + default-account` 三次上游调用。

### 验证

+ 全量 Python 测试：589 passed，1 skipped；前端构建通过。

## [1.6.1] 2026-11-07 02:30

调度“额度紧迫度/套餐权重/探索”与设置页排序（2 项优化）。

### 优化

+ [优化] 选号评分加入额度紧迫度（离重置越近、剩余额度越高，优先级越高）、
  套餐价值权重（Plus/Team/Pro 小幅加权）和 5% 探索：避免低分账号被永久
  冻结，也给新号积累健康分的机会。
+ [优化] 设置页把“用户密钥与额度”前移到第二位，并改名为
  “用户密钥与额度”，维护类功能继续留在“智能调度与维护”。
+ 全量 Python 测试：588 passed，1 skipped；前端构建通过。

## [1.6.0] 2026-11-07 02:10

应用密钥批量管理、封禁与图片额度（1 项新增、2 项优化）。

### 新增

+ [新增] 用户密钥支持每日/每月图片额度与到期时间：
  - `image_daily_limit` / `image_monthly_limit`，0 表示不限；
  - 每次 `/v1/images/generations`、`/v1/images/edits` 预留额度，失败退款；
  - 超限返回 `429 insufficient_quota`；
  - 到期后密钥直接失效。
+ [新增] 密钥批量接口 `POST /api/auth/users/batch`：批量启用/禁用/删除、
  设置日限/月限/到期时间。

### 优化

+ [优化] 密钥管理面板支持全选、批量启用/禁用/删除、批量设置日限/月限，
  并在列表直接展示今日/本月用量与到期时间。
+ 全量 Python 测试：586 passed，1 skipped；前端构建通过。

## [1.5.0] 2026-11-07 01:30

AT 刷新/配额同步接入统一任务队列（1 项架构优化）。

### 优化

+ [优化] `/api/accounts/sync`、`/api/accounts/refresh`、
  `/api/accounts/refresh-access-token` 不再各自创建临时线程池，统一提交到
  `AccountJobQueue` 的 `sync` / `refresh` lane：
  - 系统维护页的异步队列能看到真实任务、总数、进度和失败数；
  - 与账号检测共享 128 个 worker，不再额外堆线程池；
  - 进度按 token 实时更新，前端轮询能看到持续变化；
  - 任务失败会进入队列错误列表，不再静默丢失。

### 验证

+ 全量 Python 测试：583 passed，1 skipped。
+ 部署后用小批量账号实际验证 sync / refresh 进度推进。

## [1.4.1] 2026-11-07 01:20

批量任务预留线程、旧库清空与进度上限修正（3 项修复/优化）。

### 优化

+ [优化] 账号维护任务固定为前台绘画/文本预留最多 20 个处理槽位：
  `foreground_reserve(512)=20`，小池按 20% 比例保留。
+ [优化] 旧数据库上传列表新增“清空全部”，后端新增
  `DELETE /api/system/legacy-sync/imports`，并写审计日志。
+ [修复] 账号批量同步/AT 刷新进度条不再用“当前选择数”截断后端进度；
  select-all 场景会按后端权威 total 显示，避免提前 100% 或卡住。

### 验证

+ 新增 `foreground_reserve` 回归测试；前端构建通过；
+ 全量 Python 测试：583 passed，1 skipped。

## [1.4.0] 2026-11-07 00:30

账号记忆批量关闭（1 项新增、1 项自动化）。

### 新增

+ [新增] `POST /api/accounts/memory/disable` 批量关闭 ChatGPT 网页记忆：
  对每个账号 PATCH `m3m=false`，再读取 `settings/user` 校验
  `m3m/sunshine/moonshine` 均为 false；不修改 `m3m_opted_out`。
  批量任务固定 **10 个 worker**，给前台绘画请求预留处理能力；
  进度走现有 `/api/accounts/operations/{progress_id}`。

### 自动化

+ [自动化] 新导入账号（JWT 格式的 access token）保存后自动进入
  后台关闭记忆队列；已关闭的账号跳过；失败写入账号字段
  `memory_disable_result` / `memory_disable_error`，可在后续批量中重试。

### 验证

+ 新增账号记忆开关单测；全量 Python 测试：582 passed，1 skipped。

## [1.3.2] 2026-11-06 08:10

短 base64 图片上传误判路径修复（1 项修复）。

### 修复

+ [修复] 小尺寸图片（64×64 等）的 base64 字符串不足 512 字符时，被
  `_decode_image_base64` 当成"本地文件路径"执行 `Path.exists()`，触发
  `[Errno 36] File name too long`，导致 `/v1/images/edits` 连续 500。
  现在只有带图片后缀、basename ≤ 240 的短字符串才会尝试本地路径，
  纯 base64 直接解码；上传文件名也截断到 128 字符，避免超长文件名。
+ 新增 2 个回归测试：短 base64 不被当路径、本地图片路径仍可用。
+ 全量 Python 测试：580 passed，1 skipped。

## [1.3.1] 2026-11-06 03:30

调度可观测性（1 项优化）。

### 优化

+ [优化] `/metrics` 增加上游熔断状态、滚动失败率、熔断窗口样本数；
  `/api/system/load` 增加 `upstream_circuit` 与 `egress` 健康分快照，便于
  Prometheus/Grafana 或人工巡检定位“是号坏了还是出口/上游坏了”。
+ 全量 Python 测试：578 passed，1 skipped。

## [1.3.0] 2026-11-06 03:20

智能调度升级（健康分、配额/能力/出口评分、上游熔断、轻量检测）。

### 优化

+ [优化] 图片选号加入账号健康分：按成功 EWMA、429、超时、剩余额度和
  慢流/失败冷却计算分数；慢号、限流号、低额度号会自然降权。
+ [优化] 选号改为 Power of Two Choices：每次租用两个候选，保留分数更高的
  一个并立即释放另一个，不再对 8,000 个账号做全量排序。
+ [优化] 配额与能力参与评分：额度高的账号权重更高；账号成功出图后会记录
  `model:*`、`gif`、`file_upload` 等能力，后续同类请求优先选择有成功记录的
  账号，能力未知时仍可回退，不硬性拒绝。
+ [优化] 增加出口健康分：按代理出口统计成功/429 EWMA，出口异常时降低该出口
  账号的优先级；请求级错误（内容违规、参数错误）不再污染账号和出口健康分。
+ [优化] 新增全局上游熔断：30 秒窗口内图片失败率达到阈值时，选号快速失败，
  不再连切多个账号把健康号打成待验证；熔断冷却后自动半开恢复。
+ [优化] 账号检测改为轻量探测：批量检测只打 `/backend-api/me`，不再每个账号
  请求 `/me`、`conversation/init`、`accounts/check` 三个接口；额度同步仍走
  完整刷新接口。
+ [优化] 图片最大切号次数改为读取 `image_max_account_attempts` 配置，不再
  代码里固定 8 次。

### 验证

+ 新增健康分、能力评分、出口脱敏、熔断器、请求级失败降权测试。
+ 全量 Python 测试：578 passed，1 skipped。

## [1.2.10] 2026-11-06 02:20

1.2.9 图片总额统计回归修复（1 项修复）。

### 修复

+ [修复] 1.2.9 把 `AccountService._is_account_selectable` 当实例方法调用，
  但该方法按静态方法使用，导致 `/api/dashboard` 返回 500
  （`takes 1 positional argument but 2 were given`）。补上 `@staticmethod`
  并新增 `get_stats()` 只统计可调度账号额度的回归测试。
+ 全量 Python 测试：569 passed，1 skipped。

## [1.2.9] 2026-11-06 02:10

账号调度公平性与批量检测安全（3 项优化）。

### 优化

+ [优化] 账号选号从“按 `(plan, source)` 桶等权轮转”改为按桶内可用账号数
  平滑加权轮询。此前 2 个 Plus 账号会和 8,000 个免费账号的桶各拿一份流量，
  实测两个 Plus 号占 459 次图片调用的 15.9%；现在小桶不再被过度使用，
  单账号使用频率更均匀。
+ [优化] `/api/accounts/check` 批量检测改为只读：显式 `remove_invalid=False`，
  检测本身不再删除失效账号；清理继续走独立的预检/确认接口，避免“点一下检测
  就批量删号”。
+ [优化] 图片总额统计只汇总真正可调度的账号（排除 AT/RT 失效、pending、
  禁用等），不再把死号额度算进 `total_quota`；清理前虚高的 90,972 会回到
  实际可用额度。

### 验证

+ 新增桶权重回归测试：2 个 Plus + 8 个免费账号的 1,000 次选择中，Plus
  占比约 20%，不再接近 50%。
+ 全量 Python 测试：568 passed，1 skipped。

## [1.2.8] 2026-11-05 19:35

批量账号维护阻塞图片选号修正（1 项修复）。

### 修复

+ [修复] 批量账号检测/刷新使用全部账号处理并发时，首个前台图片选号拿不到
  priority 槽：`slot()` 只在已有 priority 请求时才预留 20% 余量，512 个批量
  请求可先占满全部槽位，图片请求只能等批量请求释放。19:23 全量检测期间因此
  出现 20 个 `/v1/images/*` 503 `no_available_account`，单个请求在选号阶段
  等了 141 秒才失败。现在批量路径**始终**只使用 `limit - 20%`，前台图片请求
  始终有可用余量，不再被批量维护饿死。

### 验证

+ 新增并发回归测试：5 个并发槽位下只允许 4 个批量任务同时运行，priority
  请求可在批量任务仍持有时立即获取槽位。
+ 全量 Python 测试：567 passed，1 skipped。

## [1.2.7] 2026-11-05 17:25

GIF 返回去除封面图（1 项修复）。

### 修复

+ [修复] Images 2.6 的 GIF 请求上游会额外返回一张高清 PNG 封面；此前把 GIF 和封面
  都放进 `data`，`n=1` 会返回 2 个文件，导致下游计费系统按 2 张图重复计费。
  现在只要返回中存在 GIF，就只保留 GIF 资产，封面 PNG 不再保存、不再返回；
  `n=1` 的 GIF 请求固定返回 1 个 `image/gif`。

### 验证

+ 全量 Python 测试：567 passed，1 skipped。

## [1.2.6] 2026-11-05 17:10

Images 2.6 与 GIF 动图支持（1 项新增、2 项优化）。

### 新增

+ [新增] 图片模型加入 `gpt-image-2.6`、`gpt-image-2.6-flare`、`gpt-image-2.6-sunburst`，
  与现有 2.5 系列并存，客户端可直接按模型名请求。

### 优化

+ [优化] GIF 请求会在提示词末尾自动追加“直接生成可循环 GIF、不要向用户提问、不要返回
  `ImagegenAskUserInput` 表单”的指令；实测同样的 GIF 提示词此前会被上游要求补充主题/风格，
  追加后可直接出图。
+ [优化] GIF 返回值按真实格式保存为 `.gif` 并使用 `image/gif`，不再套用 `.png`/`image/png`；
  返回体新增 `mime_type` 字段，GIF 不再经过缩放（避免被压成单帧静态图）。

### 验证

+ 实测 GIF 请求返回 `GIF89a` 字节，保存 URL 为 `.gif`；静态图仍为 PNG，不受影响。
+ 全量 Python 测试：566 passed，1 skipped。

## [1.2.5] 2026-11-05 12:40

图片账号额度耗尽识别修正（1 项修复）。

### 修复

+ [修复] 上游把“每日图片生成额度已用完”作为普通助手文本返回时（如
  `已达到每日图片生成上限，预计 4 小时后恢复`），过去会归类为
  `upstream_text_reply`：不切号、不标记账号，同一个额度耗尽的账号会继续被
  选中并反复失败。现在会识别中英文额度耗尽文案并归类为
  `image_quota_exhausted`，立即切换到下一个账号；候选账号耗尽时按 429
  `insufficient_quota` 返回，不再把额度问题伪装成提示词违规。

## [1.2.4] 2026-11-01 02:05

图片选号远程校验超时修正（1 项修复）。

### 修复

+ [修复] 图片选号调用账号 `/me` 等远程校验时沿用 20 秒单请求超时；当第一个候选账号
  上游响应慢，30 秒选号窗口会被一个账号占满，账号池明明有 9,000+ 可用账号仍返回
  `503 no_available_account`。图片选号现在使用 8 秒单请求校验超时，慢账号会尽快跳过并
  尝试下一个候选，不再让单账号阻塞整个选号。普通账号巡检仍保持 20 秒超时。

## [1.2.3] 2026-10-30 18:27

图片编辑输入校验与调用数量统计修正（2 项修复）。

### 修复

+ [修复] 图生图的图片或蒙版无法被 Pillow 解码时，过去会进入上游上传阶段，
  连续切换账号后返回 `500 internal_error`。现在在选号前校验输入，直接返回
  `400 invalid_image_input`，不再消耗账号、不再伪装成服务端异常。
+ [修复] 调用日志的“请求数量”会被上游额外返回的图片抬高。例如请求 `n=4`，
  上游某个槽返回 2 张，日志会显示 5 个请求。现在请求数量保持用户请求的 4，
  成功数量按实际交付的 5 记录，结果文案显示“生成 5 张图片（请求 4 张）”。
+ [运维] 图片流超时 300 → 180 秒、URL 轮询超时 300 → 120 秒，缩短超慢请求的
  最坏等待时间；正常出图耗时不变。

## [1.2.2] 2026-10-26 23:21

空图片账号冷却（1 项优化）。

### 优化

+ [优化] 图片上游返回 `no_image_generated` 后，该账号进入 10 分钟图片冷却，
  后续图片请求优先避开刚失败的账号，降低连续踩到同一批空结果账号的概率。
+ [说明] 实测同样的“小狗”提示词在运营机可以正常返回图片（200，1.5MB），
  说明并非所有请求都被上游拦截；新增的失败账号冷却用于减少账号级偶发空结果。

## [1.2.1] 2026-10-25 23:25

后台路径改为可隐藏的入口（1 项安全优化）。

### 优化

+ [优化] 后台入口从固定 `/admin` 改为可配置路径，登录页也在该路径的 `#/login` 下；
  `/login` 不再是一个可猜的入口，未命中当前后台路径的页面统一 404。
+ [新增] 系统设置可修改后台路径；修改后旧路径立即失效，页面会跳到新路径。
+ [新增] 固定恢复入口 `/admin-recover`：忘记自定义路径时，用恢复密钥重新设置后台路径。
  该入口只接受恢复密钥，不会暴露后台页面。

## [1.2.0] 2026-10-25 23:04

后台登录与自定义首页（结构性更新）。

### 新增

+ [新增] 根路径 `/` 改为后台可配置的 HTML 首页：在“系统设置 → 自定义首页”编辑并开启后
  直接返回该 HTML；未开启或内容为空时根路径返回 404。后台固定为 `/admin`，登录页固定为
  `/login`，不会因为首页配置而改变。
+ [新增] 自定义首页支持任意 HTML（单文件，最大 512 KB），并提供“打开首页预览”。

### 优化

+ [优化] 更新日志时间精确到分钟；本轮可追溯的版本按镜像构建时间回填，旧版本无构建记录时
  明确标记为 00:00。

## [1.1.9.19] 2026-10-25 22:48

后台登录路径与登录方式（1 项新增）。

### 新增

+ [新增] 后台默认入口改为 `/admin`，访问根路径自动进入后台；登录页保持 `/login`，前端切换为 history 路由。
+ [新增] 支持“密钥登录 / 账号密码登录”两种后台登录方式，默认仅密钥登录；开启账号密码后，
  登录页只显示账号密码，密钥仍保留为恢复凭据。
+ [新增] 系统设置新增“后台登录方式”：可设置管理员用户名、密码，切换登录方式。
+ [新增] 忘记密码时可在登录页用恢复密钥重置密码；重置后使用新密码登录。
+ [说明] 密码使用 PBKDF2-HMAC-SHA256 存储，登录成功后签发 7 天 HMAC 会话令牌，不把密码下发给前端。

## [1.1.9.18] 2026-10-25 22:31

上游 message.error 文本透传（1 项修复）。

### 修复

+ [修复] 上游把失败原因放在 `message.metadata.error` / `message.error` 而不是正文时，
  现在会提取其中的 `message`/`detail`/`reason` 文本，作为 `no_image_generated` 的原始
  详情返回；只有上游确实没有提供任何文本时才使用兜底文案。

## [1.1.9.17] 2026-10-25 22:16

上游文本直接透传（1 项修复）。

### 修复

+ [修复] 上游明确返回文本时（含内容政策说明、无法生成的原因），图片错误响应直接使用
  该文本，不再替换成通用错误；有文本时不再切换账号，无文本的 `no_image_generated`
  才按 1.1.9.16 的规则切号重试。

## [1.1.9.16] 2026-10-25 22:04

图片未出图时切号重试（1 项修复）。

### 修复

+ [修复] `no_image_generated`（上游只返回文字/没有图片结果）不再立即返回 400，
  改为按 `image_account_retry_enabled` 与 `image_max_account_attempts` 切换账号继续生成；
  只有全部账号尝试失败才返回错误。覆盖“返回文字消息”和“完成但没有图片结果”两条路径，
  避免单账号偶发空结果直接暴露给客户端。

## [1.1.9.15] 2026-10-25 20:03

慢图片流账号冷却（小更新，1 项优化）。

### 优化

+ [优化] 单次图片生成 `stream_ms >= 60s` 时记录 `image_stream_slow`，并把该账号
  放入 30 分钟图片冷却（`image_slow_until_ts`）。后续图片选号优先避开刚产生过
  60–97 秒慢流的账号，降低长尾请求概率；冷却到期自动恢复，账号不会被删除或停用。
+ [说明] 超 1 分钟的请求本身多为上游图片流慢（实测选号仅 1–4 秒，流式生成 84–90 秒），
  冷却只能降低再次踩到同类账号的概率，不能改变上游生成速度；大图/多图建议走
  异步图片任务接口 `/api/image-tasks/...`。

## [1.1.9.14] 2026-10-25 18:14

修复 no_image_generated 在调用日志里显示成“文本”而不是失败（1 项）。

### 修复

+ [修复] 图片上游未返回图片（`no_image_generated`）虽然 HTTP 是 400，但调用记录
  之前按 400 归类为 `text_review`，`is_failure=false`，在“失败日志”里看不到。
  现在按图片失败记录为 `failed`，并显示具体原因“上游没有返回图片（可能触发内容政策
  或生成失败）”；仍不切换账号、不重试 4 个号，避免浪费额度。

## [1.1.9.13] 2026-10-25 17:53

图片选号超时放宽到 30 秒（小更新，1 项）。

### 优化

+ [优化] 图片选号硬上限从 20 秒放宽到 30 秒。17:44 出现一次
  `no_available_account`（`image account selection timed out during remote validation`），
  当时号池健康但上游 `/me` 校验变慢；30 秒仍远低于早期几分钟的卡顿，同时减少健康池
  上的偶发超时失败。

## [1.1.9.12] 2026-10-25 12:29

修复 Responses 字符串 input 丢失（1 项）。

### 修复

+ [修复] `/v1/responses` 在 `input` 为纯字符串且带 `tools` 时，`tool_messages_from_input`
  把字符串包成列表后只处理 dict，导致用户原始请求被丢弃，只剩工具契约，模型回
  “What would you like me to work on?”。现在字符串 input 直接进入消息构造，用户请求
  与契约一并保留；auto/required 工具选择都能正常触发 `function_call`。

## [1.1.9.11] 2026-10-25 00:00

修复 Responses/Codex 工具调用不触发（1 项）。

### 修复

+ [修复] `/v1/responses` 的工具轮没有像 chat-completions 那样把
  `AVAILABLE_TOOLS` 契约注入上游消息，模型只看到用户文本，于是回 prose，
  客户端永远收不到 `function_call`。现在复用同一套 `to_upstream_messages`
  + 系统提示注入逻辑；Codex/Cline 等走 Responses 的编程工具可正常发起工具调用。

## [1.1.9.10] 2026-10-25 09:55

后台额度探测（小更新，1 项优化）。

### 优化

+ [优化] 账号守护每轮额外探测 10 个“配额 0 且 12 小时未远程校验/从未校验”的账号，
  刷新实际图片额度。图片选号会跳过已知 quota=0 的账号，没有这个探测，免费号每日
  额度重置后可能永远不再被使用。探测使用 `remove_invalid=False`，不会直接删号。

## [1.1.9.9] 2026-10-25 09:43

图片与缩略图浏览器缓存（小更新，1 项优化）。

### 优化

+ [优化] `/images/...` 与 `/image-thumbnails/...` 增加
  `Cache-Control: public, max-age=31536000, immutable`。图片文件名带哈希，
  可长期缓存，减少重复下载与后端/网关压力。

## [1.1.9.8] 2026-10-25 09:34

账号测活接口防误触（小更新，1 项）。

### 修复

+ [修复] `POST /api/accounts/check` 在 `selection`、`account_ids`、`access_tokens` 全为空时
  以前默认“全选所有账号”，一个格式错误的请求就可能排队 8,000+ 个远程测活。现在返回
  `400 empty_selection`，必须显式传选择范围；网页端不受影响。

## [1.1.9.7] 2026-10-25 09:22

容器优雅停机（小更新，1 项优化）。

### 优化

+ [优化] uvicorn 增加 `--timeout-graceful-shutdown 10`：容器重启时给在途请求最多 10 秒
  收尾时间，配合 Nginx 对 GET 的 502 重试，减少部署瞬间的 502/连接重置。

## [1.1.9.6] 2026-10-25 08:11

修复历史图片 URL 404（小更新，1 项）。

### 修复

+ [修复] `/images/...` 以前只认图库索引里的 `local` 记录；从旧数据目录复制回来的历史图片
  虽然文件存在，仍会 404。现在磁盘上存在且路径合法时直接返回文件，旧分享链接恢复可访问。

## [1.1.9.5] 2026-10-25 07:56

旧库日志批量写入（小更新，1 项优化）。

### 优化

+ [优化] 旧库日志导入改为 **500 条一批、单事务提交**（`CallRecordService.append_items` /
  `CallRecordRepository.append_many`），替代逐条 commit；重复 id 回落为逐条跳过。
  61,751 条日志的导入从“每 5,000 条约 3–7 分钟”降到秒级/批，避免长时间占用数据库写锁。

## [1.1.9.4] 2026-10-25 07:41

图片选号不再卡几分钟（2 项优化）。

### 优化

+ [优化] 本地 `quota <= 0` 的账号不再进入图片候选：此前“正常但额度为 0”的账号会被逐个
  远程预检，20 个账号串行可耗 9 分钟。现在候选池直接跳过已知耗尽账号，没有可用额度时
  快速返回额度耗尽，而不是挂着。
+ [优化] 单次图片选号增加 **20 秒硬上限**、最多 8 个候选：远程网络慢时也不会无限串行，
  超时返回可重试的 503，客户端能及时收到结果。

## [1.1.9.3] 2026-10-25 07:28

修复旧库日志导入在遇到重复行后卡住（小更新，1 项）。

### 修复

+ [修复] 旧库日志同步遇到目标库已存在的 record id（`UNIQUE constraint`）时，原逻辑停在水印处，
  表现为后续每轮 `imported_call_records=0`、`pending_call_records` 不再下降。现在把重复行视为
  “已导入”并继续推进水印，同时记录 `legacy_sync_record_failed` 供排查真正的写入错误。

## [1.1.9.2] 2026-10-25 07:21

图片失败不再报 502、旧库账号测活会刷新 AT（2 项）。

### 修复

+ [修复] 图片生成最终“没有产出图片”（no_image_generated，常见于提示词触发上游内容政策）
  由 502 改为 **400 invalid_request_error**，客户端能看到明确失败而不是反复重试/网关错误。
+ [修复] 旧库同步的自动测活使用 `preflight_refresh=True`：AT 过期但 RT 可用的导入账号
  会先刷新再校验，不再把 1,277 次可恢复账号记成检查失败。

## [1.1.9.1] 2026-10-25 01:53

修复旧库导入丢失 refresh_token（小更新，1 项）。

### 修复

+ [修复] 旧库同步/导入只复制 `access_token`，没有写入 `refresh_token` 与邮箱/身份字段，
  导致导入后的 7,248 个账号全是“AT-only”，AT 到期即失效。现在按完整账号 payload 导入，
  并对已存在但缺 refresh_token 的账号做一次回填（不覆盖已有 RT）。
+ [说明] 回填只补空字段：已有 refresh_token 的账号保持不变。

## [1.1.9] 2026-10-25 01:39

> 发布草稿：本版条目按各工作流汇总；`VERSION`、`pyproject.toml`、`package.json` 与
> compose 镜像 tag 由父级统一更新。前端 P0 / 图库 P1 按
> [`docs/frontend-performance-1.1.8.md`](docs/frontend-performance-1.1.8.md) 的改造
> 清单汇总，以合并后的前端提交为准。

稳定性收口版：账号组与图片选号 500 修复、文本切号重试、视觉识图路由、安全
H-01/H-02/H-03、代理策略/健康、旧库导入加固，以及账号页/图库性能治理。

### 修复

+ [修复] 账号组相关接口全部 500：`_account_group_payload()` 的函数签名在一次编辑中
  丢失，函数体被粘到 `_credential_summary()` 的 `return` 之后成为不可达代码，6 处
  调用直接 `NameError`。恢复签名后 `GET/POST/DELETE /api/account-groups`、
  `POST /api/accounts/group` 以及“创建账号时指定账号组”恢复；随函数体一起失效的
  2 秒组缓存与 `group_counts()` 重新生效，账号页不再每次全池重算。新增账号组
  列表/创建/删除冒烟测试。
+ [修复] 图片选号 500（根因）：池中 free 账号图片额度为 0 时，选号器抛
  `ImageAccountSelectionError`；协议层只映射已知的结构化错误，其余异常落到通用
  请求处理器，被包装为 `internal_error` / HTTP 500。现在选号器在边界把未预期异常
  归一为 `ImageAccountSelectionError("unavailable")`；`quota_exhausted` → 429
  `insufficient_quota`，`unavailable` → 503 `no_available_account`，
  `deadline_exceeded` → 503 `task_interrupted`，并记录
  `image_account_selection_internal_error`。缓存命中前继续校验套餐/来源，池子没号
  不再伪装成服务端 bug。
+ [修复] 文本对话切号重试：首个 delta 之前遇到 401、429、上游 5xx 或连接失败时自动
  换下一个账号（最多 3 个账号）；429 标记“限流”，401 投递 AT 校验；一旦已向客户端
  输出 delta 就停止重试，避免重复内容；全部账号失败时抛原始异常并附带
  `account_email`，保持既有 502 映射。日志只记录邮箱、错误码和尝试序号，不落 token。
+ [修复] 视觉识图被误判为生图：部分 OpenAI 兼容客户端在带图请求里也发送
  `modalities: ["text", "image"]`，旧逻辑据此走 image tool，报
  “The image generation tool encountered an error”。现在先检测 `image_url` /
  `input_image` / `image`，带图请求按视觉对话路由；只有无图且显式要求 image 时才
  生图；图像模型带图仍走编辑。
+ [修复] 调度策略表单：空值、NaN、越界值不再提交到后端；失焦自动把小数收敛为整数；
  保存前校验“恢复阈值必须小于过载阈值”；有未保存修改时切换模式/刷新不覆盖草稿，
  并新增“重新载入”；过期轮询/保存响应不回写，保存/切换期间不拉取策略，避免竞态
  把刚提交的值抹回去。

### 安全

> 对应审计报告：[`docs/security-review-1.1.8.md`](docs/security-review-1.1.8.md)。

+ [安全] H-01 管理员密钥强度：启动时拒绝 `change-me-please`、`changeme`、
  `your_secret_key_here`、`dev-key` 等示例/占位值，并要求至少 12 位（建议 32 位
  随机串）；不满足直接终止启动并给出生成命令。临时测试环境可显式设置
  `QINGMENG_ALLOW_WEAK_AUTH_KEY=1` 放行，`.env.qingmeng.example` 注释同步更新。
+ [安全] H-02 调试包脱敏：`system-info.json` 不再原样导出 `config.data`，改为
  `version / pool / scheduler / settings / account_groups` 白名单投影；`ai_review`
  只保留 `has_api_key`，Cloudflare 只保留 `has_cf_cookies`，备份只保留
  `has_secret_access_key`，账号组只保留 `id/name/enabled/node_count`，不导出代理
  连接串。导出前再跑一次递归脱敏（JWT、Bearer、sk- 密钥、token/password/api_key
  字段、URL userinfo），并保留邮箱便于排障。新增“带真实密钥配置导出后断言不包含
  原值”的回归测试。
+ [安全] H-03 旧库上传鉴权前置：新增请求中间件，在 FastAPI 解析 multipart 之前先
  校验管理员 Bearer，未认证直接 401；`Content-Length` 超过 2GB 直接 413，不再先把
  匿名大文件写入临时目录。endpoint 内仍保留流式读取上限和临时文件清理。

### 优化

+ [优化] 图片轮询提速：SSE 已带 `file_ids` 时初始 settle 收紧到 1 秒、命中确认
  0.8 秒；无初始 ID 的首等待硬上限 3 秒；连续未命中按 1.5 倍退避、上限 12 秒；
  轮询中的瞬时 429 允许 2 次原地重试并遵守 `Retry-After`，不再直接触发换号；
  所有 sleep 都受总超时约束，超时仍返回 `image_poll_timeout`。
+ [优化] 旧库上传进度：改用 XHR `upload.onprogress`，显示真实百分比、已传/总量、
  速率和剩余时间；区分发送/解析/完成/取消/失败阶段；支持取消上传；401 触发重新
  登录；解析阶段单独提示，200–300MB 文件不再“卡住没反应”。
+ [优化] 代理策略与健康：账号级代理优先于账号组，账号组优先于全局默认组；空值/
  `global` 统一为继承；账号组不可用或节点全部熔断时回退全局默认，最终回退直连。
  组策略支持 `request_random` / `round_robin` / `time_window`；健康节点被剔除后跳过，
  冷却后恢复；主动探测与运行时使用同一健康键；图片出口按组节点配额限流，全部节点
  不可用时走直连；代理 URL 仅接受 http/https/socks5(h)，socks 自动升级 `socks5h`，
  拒绝内网/元数据地址与非法 scheme。
+ [优化] 旧库导入加固：上传前校验 SQLite 头、完整性、`accounts` 表与
  `access_token` 列，非 SQLite/损坏/空文件直接 400；流式读取超限中止并清理
  半成品临时文件；账号预览改为 SQL `LIMIT/OFFSET` 分页，关键字只解码候选行；
  自选导入按 `account_id` / `email` 精确匹配（大小写、空值、ID 回退），token 去重，
  已存在计为跳过；设置导入保护内部键与代理键，批写失败回退逐键写；账号组/设置/
  日志分开事务；调用日志 watermark 失败不推进、按导入文件隔离；`import_id` 拒绝
  路径穿越；大库元数据缓存，列表不再重复 `stat`。
+ [优化] 账号页性能 P0：表格视图接入窗口化渲染，只挂载视口附近行；`page_size`
  上限从 10000 收紧到 200；勾选改为按 key 追踪，单行切换 O(1)，不再重建全量选择集
  和整表 vnode；行组件按签名 `v-memo`，快照刷新时内容未变的行保留旧对象引用。
+ [优化] 图库 P1：卡片改为一次性视图模型 + 签名 `v-memo`，破图事件按微任务合批，
  避免单张 404 触发全部卡片重算；存储统计加 30 秒 TTL 与单飞，翻页/加载复用最近
  结果，不再每次追加全盘 `stat`。

### 测试

+ 新增 15 组回归测试，覆盖：文本切号重试、图片选号 500 映射、图片轮询时序、
  视觉/生图路由、账号组接口、安全 H-01/H-02/H-03、旧库导入（上传校验/预览分页/
  自选匹配/设置保护/日志 watermark/路径穿越）、代理策略与健康、调试日志保留与
  脱敏、账号治理确认与死号保护、协议兼容（Responses/Messages/工具调用）。
+ 新增用例同时锁住失败路径：空池/额度耗尽/未知选号错误、已输出 delta 后不重试、
  429 有界重试、代理健康键对齐、导入失败不推进 watermark。

### 说明

+ [说明] 本文件先于 `VERSION` 写入 1.1.9；父级更新 `VERSION` 前，
  `/api/system/changelog` 的 `current_version` 仍为 1.1.8，`test_changelog_endpoint`
  会报版本不一致，属预期过渡状态。
+ [说明] H-01 的最小长度按 12 位执行（生产建议 32 位随机串）；临时测试环境可用
  `QINGMENG_ALLOW_WEAK_AUTH_KEY=1` 显式放行，正式环境不要设置。
+ [说明] H-03 目前按 `Content-Length` 在解析前拒绝超过 2GB 的上传；无长度
  （chunked）请求仍依赖服务端流式上限，建议在反向代理层再配
  `client_max_body_size`。
+ [说明] 图片轮询参数仍可通过设置页调整；本版默认值只影响未显式配置的实例。

## [1.1.8] 2026-10-25 00:00

图片“挑选账号”提速（3 项优化）。

### 优化

+ [优化] 选号不再对每个候选都打一次 `/backend-api/me`：20 秒内刚校验成功、
  且状态/额度/机型都匹配的账号直接复用结果。以前一次请求最多串行 20 次远程校验
  （约 60 秒），现在常见情况 0 次。
+ [优化] 新增「前台优先槽」：图片选号的远程校验走优先通道，批量检测/刷新最多占用
  80% 的 `account_processing_concurrency`，给前台保留 20%，批量跑满时图片请求不再
  排在 512 个批量任务后面。
+ [优化] 图片轮询参数收紧：初始等待 5s → 3s，轮询间隔 5s → 3s，文件就绪后的 settle
  5s → 2s；单张图通常少等 4–6 秒。
+ [新增] 选号诊断日志：等待 ≥2s 时记录 `image_account_selected`
  （wait_ms、attempts、remote_checks、cache_hits），失败记录
  `image_account_selection_failed`，下次可直接定位是缓存未命中、远程校验慢还是池子没号。

### 测试

+ 新增：优先槽预留、批量不抢占、远程校验缓存命中/过期/失败、过期后走远程校验，
  共 **309 项全通过**。

## [1.1.7.3] 2026-10-24 00:00

容器启动自动修正挂载目录权限（小更新，1 项）。

### 修复

+ [修复] 宿主机上的 `data/` 由 root 创建时（宝塔/手动 mkdir 常见），容器内 UID 10001
  无法写库，表现为 `数据目录 /data 不可写` + `unable to open database file` 反复重启。
  现在入口脚本先以 root 检查并自动 `chown 10001:10001` + 补读写位，再用 `gosu`
  降权到 10001 运行应用；已有正确属主时跳过，不做无谓的全量 chown。
+ [修复] 自动迁移脚本也改为以 10001 身份执行，避免把旧库复制成 root 属主。
+ [变更] 容器不再以 `USER qingmeng` 直接启动，改为入口 root 修正权限后降权；
  应用进程仍然是 10001，安全边界不变。

### 部署

+ 全新机器直接 `docker compose up -d --build` 即可，不需要再手工 chown；
+ 已有 root 属主数据目录的机器，第一次启动会自动修正并打印
  `修正数据目录权限：/data -> 10001:10001`。

## [1.1.7.2] 2026-10-24 00:00

旧数据库“本地上传 + 自选导入”界面（小更新，1 项）。

### 新增

+ [新增] 设置页「旧项目目录同步」卡片内新增 **从数据库文件导入**：
  - 本地选择 `chatgpt2api.db` 上传并解析，显示账号 / 设置 / 账号组 / 日志数量；
  - 上传文件列表，可预览、删除（删除需二次点击确认）；
  - 账号预览表：邮箱/ID、状态、Token 摘要，支持搜索、分页、本页全选、清空；
  - 导入项可勾选：账号（全部 / 仅已选）、设置（只补缺 / 覆盖）、账号组、调用日志；
  - 先「预检（不写入）」看结果，再「确认导入」两次点击才写库；
  - 导入完成显示新增/跳过数量，并自动刷新文件列表与凭据统计。

### 说明

+ [说明] 设置默认「只补缺」，避免覆盖当前实例已经调好的配置；
+ [说明] 单文件上限 2GB，仅接受 SQLite 数据库，缺少 `accounts` 表会被拒绝。

## [1.1.7.1] 2026-10-24 00:00

调度保存与过载判定修复（小更新，2 项）。

### 修复

+ [修复] 调度策略保存时，未填写的字段不再被默认值覆盖：
  - `AdaptiveSchedulerPatch` 改为真正的部分更新，只提交的字段才生效；
  - 保存前校验「恢复阈值必须小于过载阈值」，不合法直接返回明确错误。
+ [修复] 设置页在切换「手动锁定 / 智能自动」或点「刷新」时会用服务端值覆盖正在编辑的
  阈值，导致刚填的 CPU 过载值跳回 85。现在：
  - 切换模式只同步模式，不再重置阈值；
  - 有未保存修改时刷新会保留输入，并提示「有未保存的修改」；
  - 新增「重新载入」按钮，明确放弃修改时才覆盖。
+ [修复] 过载判定不再被系统负载均值触发：`load1/cores` 只作诊断展示，
  降档只依据你设置的 CPU / 内存阈值，避免 CPU 60% 却显示过载。
+ [修复] Windows 下硬件采样与其他模块的 ctypes 定义冲突导致偶发 500（`GlobalMemoryStatusEx`），
  改为私有 kernel32 句柄。

### 测试

+ 新增：高负载均值不降档、策略部分更新保留其他字段、恢复阈值校验，共 **302 项全通过**。

## [1.1.7] 2026-10-24 00:00

> 版本号更正：此前误用了 1.2.0。按「1–2 项小更新记 1.1.6.N，3 项及以上记 1.1.7」的规则，
> 本次为多项功能更新，正确版本号为 **1.1.7**。后续小更新从 1.1.7.1 起。

试运营就绪版本：8K 图片、500+ 并发准入控制、调度算法增强。

试运营就绪版本：8K 图片、500+ 并发准入控制、调度算法增强。

### 新增

+ [新增] 图片尺寸新增 **8K 预设**：`7680x4320`、`4320x7680`、`8192x8192`（后端放大上限 8192）。
+ [新增] 全局请求准入闸门 `services/admission.py`：
  - 上限按硬件推导（32 核 ≈ 512，64 核 ≈ 1024，128 核 ≈ 2048，环境变量
    `QINGMENG_MAX_REQUEST_CONCURRENCY` 可覆盖）；
  - 超限请求**排队等待**，等待超时（对话 60s / 图片 180s）返回 **503 + Retry-After**，
    不会把线程池和内存撑爆；
  - 在途 / 排队 / 拒绝 / 等待分位统计可观测。
+ [新增] `GET /api/system/load`：准入统计 + 线程池令牌 + 调度器快照 + 队列状态。
+ [新增] `/metrics` 新增 `qingmeng_inflight_requests`、`qingmeng_queued_requests`、
  `qingmeng_request_limit`、`qingmeng_requests_rejected_total`。
+ [新增] 测试：准入闸门 6 组（并发上限、排队唤醒、超时拒绝、环境变量、单例绑定）、
  8K 相关接口（共 298 项）。

### 优化

+ [优化] 线程池令牌改为跟随准入预算（32 核 512），不再受旧的 128 限制；
  准入与线程池由同一个调度器缩放，避免「请求进来了但没有线程」。
+ [优化] 调度器新增**每核负载**信号：`load1/cores ≥ 1.5` 视为过载、
  `≥ 1.0` 不判定健康，CPU 采样窗口内的瞬时排队也能被提前识别。
+ [优化] `THREAD_TOKEN_FLOOR` 32 → 64，低负载时也不至于过窄。

### 说明

+ [说明] 500 并发是「准入 + 排队 + 超时」的工程上限：是否全部立刻处理取决于账户/上游
  吞吐，但服务端会稳定接收、有序调度，不会因突发流量卡死容器。

## [1.1.6] 2026-10-24 00:00

可开关的调试日志：按时间或体积保留，支持一键导出脱敏调试包。

### 新增

+ [新增] `services/debug_log_service.py`：默认关闭；开启后把完整应用日志写入
  `data/debug-logs/debug-*.log`（JSON Lines，单文件 64MB 滚动）。
+ [新增] 两种保留方式：
  - **按时间**：保留最近 N 天（默认 30 天），更早文件自动删除；
  - **按体积**：总量目标 `max_size_mb`（默认 1024MB），允许上浮 `slack_mb`（默认 100MB），
    超过「目标 + 上浮」时从最旧文件开始删，稳定在「目标 ~ 目标+上浮」区间。
+ [新增] 导出调试包：`POST /api/system/debug-logs/export` 返回 zip（最近日志 + `system-info.json`
  + 说明），单包最多 300MB；日志与系统信息自动脱敏（JWT、Bearer、sk- 密钥、token/password 字段）。
+ [新增] 接口：`GET/POST /api/system/debug-logs`、`/export`、`/clear`。
+ [新增] 设置页「调试日志」卡片：启用开关、保留方式、天数/体积/上浮、采集级别、
  下载调试包、清空、当前文件数与占用。
+ [新增] 测试：时间/体积保留、上浮区间、脱敏、开关生效、导出结构、接口（共 276 项）。

### 说明

+ [说明] 调试日志开启时会临时忽略 `log_levels` 的过滤，保证 debug 级别也能落盘；
  关闭后立即恢复原行为。
+ [说明] 运行日志（`call_records`）与调试文件日志相互独立，互不影响。

## [1.1.5] 2026-10-24 00:00

修复 Codex 等客户端带 `reasoning.effort` 时上游 422。

### 修复

+ [修复] 上游部分账号/模型组合不接受 `thinking_effort` 字段（返回 422），
  导致 Codex CLI 的 `/v1/responses` 请求一律 502。现在检测到 422 且请求体带
  `thinking_effort` 时，去掉该字段自动重试一次，其余行为不变。

### 说明

+ [说明] 不影响已支持推理档位的账号；只在被上游拒绝时降级，不改变默认请求。

### 实测（线上 1.1.5，free 网页号 + 美国代理组）

+ `/v1/models` → `["gpt-6","auto","gpt-image-2","gpt-image-2.5","gpt-image-2.5-flare","gpt-image-2.5-sunburst"]`。
+ 连续对话（gpt-6）：两轮，第二轮准确答出第一轮数字 `7391`。
+ Codex 风格 `/v1/responses`（带 `instructions`/`tools`/`reasoning`/`store`/`include`/`prompt_cache_key` 等）：
  200，输出 `function_call`（`shell`，`call_id` 正常）。
+ Codex 风格流式：`response.created` → `response.output_item.added` →
  `response.function_call_arguments.delta` → `response.output_item.done` → `response.completed`。



## [1.1.4] 2026-10-24 00:00

对外模型名统一为 `gpt-6`。

### 变更

+ [变更] 对外模型名（`/v1/models`、响应体 `model` 字段、控制台模型下拉）统一为 **`gpt-6`**；
  默认对话模型改为 `gpt-6`；`auto` 保留。
+ [变更] 上游仍使用其认识的 slug：`gpt-6` → `gpt-5.6`（`gpt-6-latest` / `gpt-6-mini` 同映射）；
  旧的 `gpt-5.6` 仍可使用，对外展示统一折叠为 `gpt-6`。
+ [新增] 模型别名模块 `services/protocol/model_aliases.py`（public ↔ upstream 双向映射）。
+ [优化] 绘画模型提示文案同步改为「对话请使用 gpt-6 / auto」。

### 说明

+ 绘图模型名不变（`gpt-image-2`、`gpt-image-2.5` 等），端点与模型校验规则不变。

## [1.1.3] 2026-10-24 00:00

`/v1/responses` 工具调用桥接：Responses 协议的 Agent 也能用 free 网页号调本地工具。

### 新增

+ [新增] Responses 端点工具桥接：`tools`（扁平 function 格式）自动转成桥接层结构，
  复用同一套 JSON 信封、纠正重试与安全约束。
+ [新增] 历史折叠：`function_call` / `function_call_output` 项自动转成 assistant tool_calls
  与 `role:"tool"` 消息，再折成上游可读文本。
+ [新增] 响应输出：`function_call` 项（`call_id` / `name` / `arguments` / `status`），
  非流式补 `output_text` 便捷字段；流式输出
  `response.output_item.added` → `response.function_call_arguments.delta` → `response.output_item.done` → `response.completed`。
+ [新增] 测试：Responses 桥接 5 组（共 264 项）。

### 说明

+ [说明] 同时带 function 与 web_search 工具时优先走工具桥接；图片生成工具仍走原图片链路。

### 实测（线上 1.1.3，free 网页号 + 美国代理组）

+ 普通 responses：200，`output_text="OK"`。
+ 工具调用：200、`status=completed`，输出项
  `{"type":"function_call","call_id":"call_...","name":"shell","arguments":"{\"command\": \"pwd\"}"}`。
+ 回传 `function_call_output`：200、`status=completed`，`output_text="`pwd` returned: /opt/qingmeng"`。
+ 流式：事件顺序 `response.created` → `response.output_item.added` →
  `response.function_call_arguments.delta` → `response.output_item.done` → `response.completed`。


+ [说明] 工具契约同样注入最后一条用户消息（网页后端不执行 system 指令）。

## [1.1.2] 2026-10-24 00:00

Anthropic `/v1/messages` 工具桥接：Claude Code 等 Anthropic 协议客户端也能用 free 网页号调工具。

### 优化

+ [优化] 用桥接仓库原版 `anthropic_v1_messages.py` 替换本仓库旧实现：JSON 信封（与 chat 端点同一套
  `tool_system_prompt` / `parse_pairs`），不再使用自造的 XML 规则。
+ [优化] Claude Code 的 system prompt 自动压缩（保留关键契约，避免撑爆上下文）；
  `tool_use` / `tool_result` 历史折叠成上游可读文本。
+ [优化] 响应转换为 Anthropic 内容块：`tool_use` + `stop_reason=tool_use`；流式按内容块增量下发，
  遇到 JSON 信封起点即停止文本流（`streamable_prefix`），避免半截信封泄漏。
+ [优化] 空回复/坏信封与非工具轮重试复用 chat 端点同一套逻辑。

### 实测

+ 单测：**259 passed**（含原版 129 组桥接测试，Anthropic 用例已全部启用）。
+

### 实测（线上 1.1.2，free 网页号 + 美国代理组）

+ 普通 messages：200，`content=[{"type":"text","text":"OK"}]`。
+ 工具调用：200、`stop_reason=tool_use`，内容块
  `{"type":"tool_use","id":"toolu_...","name":"shell","input":{"command":"pwd"}}`。
+ 工具结果回传：`tool_result` → 200、`stop_reason=end_turn`，回答「`pwd` returned: /opt/qingmeng」。


## [1.1.1] 2026-10-24 00:00

工具调用桥接升级为 chatgpt-web-tool-bridge 原版协议实现，替换 1.1.0 的简化版。

### 优化

+ [优化] 引入上游作者的 `openai_tool_bridge.py`（42KB）与 `tool_markup.py`：
  `AVAILABLE_TOOLS` 提示词、工具 schema 自动压缩（>8 个或 >4000 字符）、
  XML 历史序列化、多级解析兜底（JSON 信封 / `<tool_calls>` / 沙箱回声）。
+ [优化] 三条安全约束：未知工具名丢弃、schema 外参数剥离、破坏性整文件重写调用拒绝。
+ [优化] 工具轮「缓冲整轮 + 带原因纠正重试（最多 3 次）」；有可用调用时正文恒为空；
  全部失败返回 503 + `Retry-After`（空回复/坏信封/不可达分类）。
+ [优化] 中文拒答识别、截断 XML 标记尾巴剥离、计划式回答/未验证检索识别的纠正话术。
+ [优化] 传输层失败识别（curl 28/7/35/52/56/60、TLS、连接重置）与换号重试。
+ [优化] 非工具轮也带空回复重试，避免客户端拿到 `finish_reason=stop` 但内容为空。
+ [优化] 保留本仓库适配：工具契约注入**最后一条用户消息**（网页后端不执行 system 指令），
  并对长对话做条数/字符双预算压缩。
+ [新增] 移植上游测试集 `tests/test_openai_tool_bridge.py`（129 组），全量 **253 passed**；
  Anthropic 端点桥接未移植，6 组用例跳过。

### 说明

+ [说明] `tool_turn` 等实现直接使用模块级 `stream_text_deltas`，与上游测试的 monkeypatch 兼容。

### 实测（线上 1.1.1，free 网页号 + 美国代理组）

+ 非工具对话：200，返回 “OK”。
+ 工具调用：`tools=[shell]` + “run pwd” → `finish_reason=tool_calls`、`shell({"command":"pwd"})`、正文为空。
+ 工具结果回传：`role:"tool"` → 200、`stop`、回答「client's current working directory is `/opt/qingmeng`」。
+ 写文件：`tool_choice=required` → 模型选择 `shell({"command":"printf 'hello bridge' > report.txt"})`（README 已记录的已知倾向，仍为可用调用）。
+ 流式工具轮：SSE 依次给出 `tool_calls[0].function.name=shell` → 参数分片 `{"command":"whoami"}` → `finish_reason=tool_calls`。

+ [说明] 原 `services/protocol/tool_bridge.py` 已删除，统一由 `openai_tool_bridge.py` 承担。

## [1.1.0] 2026-10-24 00:00

协议层大版本：端点-模型强校验、连续对话历史治理、网页 free 账号的工具调用桥接。

### 新增

+ [新增] **工具调用桥接**（`services/protocol/tool_bridge.py`）：把 OpenAI `tools` 渲染成
  严格 JSON 信封提示词，解析模型输出为标​​准 `tool_calls`；`role:"tool"` 与历史 `tool_calls`
  改写成模型可读的纯文本，解决网页后端收到 tool 角色直接 500 的问题。
  - 信封：`{"tool_calls":[{"name":"..." ,"arguments":{...}}]}`
  - 容忍代码块、前后寒暄、参数为字符串、单条 `{"name","arguments"}`、`{"tool_call":{...}}`
  - `tool_choice=required` / 指定函数会强化提示
  - 流式请求先缓冲整轮再判定（信封可能跨多个 chunk），命中则推送 `tool_calls` 增量
+ [新增] 端点-模型强校验：绘画模型调用 `/v1/chat/completions`、`/v1/responses`、`/v1/messages`
  返回 400 `model_endpoint_mismatch`；文本模型调用 `/v1/images/*` 返回 400 并列出受支持的绘画模型。
+ [新增] 连续对话历史治理（`services/protocol/history.py`）：统一把 tool/function 角色归一为文本，
  并按「条数 + 字符」双预算压缩历史（保留全部 system 与最近轮次），避免长对话请求体无限膨胀。
+ [新增] 测试：工具桥接 9 组、历史压缩 3 组、模型路由 2 组（共 139 项）。

### 优化

+ [优化] 连续对话：此前 tool 角色历史会被原样发给上游（直接 500），现在任何请求都会先归一化角色。

### 实测（线上 1.1.0，free 网页账号 + 美国代理组）

+ 端点校验：`chat + gpt-image-2` → 400 `model_endpoint_mismatch`；`images + gpt-5.6` → 400 并列出受支持绘画模型。
+ 连续对话：system + 2 轮，第二轮准确回忆第一轮数字（4682）；流式第三轮计算正确。
+ 工具调用：`tools=[shell]` 请求 → `finish_reason=tool_calls`、`shell({"cmd":"pwd"})`；
  回传 `role:"tool"` 结果后 → `finish_reason=stop`、回答「当前目录 /opt/qingmeng」，上游未 500。
+ 说明：网页后端不执行 `role:"system"` 里的工具指令，工具契约改为注入**最后一条用户消息**后生效。


### 说明

+ [说明] 工具桥接只作用于 `/v1/chat/completions`（含流式）；`/v1/responses`、`/v1/messages`
  仍走文本路径，后续版本再扩展。
+ [说明] 桥接不执行任何工具，只做协议翻译；真正的工具执行仍由本地 Agent 完成。

## [1.0.11] 2026-10-24 00:00

对话/绘画链路优化与排障：上游连通性自检、超时错误提示、单行保存。

### 新增

+ [新增] `GET /api/system/upstream-diagnostics`：检测 `chatgpt.com` / `auth.openai.com`
  的 DNS（IPv4/IPv6 分布）、直连 TCP+TLS 耗时、当前默认代理，并给出可执行建议。
+ [新增] 设置页「凭据体检」卡片增加「上游连通性」按钮，直接显示结论。
+ [新增] 测试：单行保存、连通性自检结构（共 124 项）。

### 优化

+ [优化] 对话请求的 `mark_text_used` 从「全表 diff + 单行写」改为**只写当前账号这一行**
  （O(1)），高并发对话时不再每次请求都扫描整个号池。
+ [优化] 上游连接超时（curl 28 / connection timed out）的错误信息追加中文提示：
  优先检查该账号是否走可用代理、容器内 `chatgpt.com` 是否被解析到不可用 IPv6。

### 实测

+ 配置代理默认出口后：`/v1/chat/completions` 200（约 9s，返回 “OK”）；
  `/v1/images/generations` 200（约 53s，返回 b64 图片）。
+ 未配置代理时两者均超时——根因是容器内 `chatgpt.com` 只解析到 IPv6 且直连被 Cloudflare 拦截。

## [1.0.10] 2026-10-24 00:00

路线图 P1：本地自动备份 + 管理员操作审计。

### 新增

+ [新增] `services/local_backup_service.py`：每日用 SQLite backup API 生成一致快照到
  `data/backups`，按保留份数自动轮换；PostgreSQL 部署自动跳过并提示改用 R2/pg_dump。
+ [新增] 接口 `GET/POST /api/system/local-backup`、`POST /api/system/local-backup/run`。
+ [新增] `services/audit_service.py`：管理员关键操作写 `data/audit.jsonl`（JSONL，2MB 轮转），
  只记录动作、对象数量与摘要，不记录 token/密钥。
+ [新增] 已接入审计：账号批量更新、账号删除、死号清理、治理执行、备份配置/执行。
+ [新增] 接口 `GET /api/system/audit?limit=&action=`。
+ [新增] 设置页新增两张卡片：「本地自动备份」（启用/间隔/保留份数/立即备份/最近备份列表）、
  「操作审计」（最近 30 条，含时间、动作、对象）。
+ [新增] 测试：备份快照与轮换、PostgreSQL 跳过、审计写入/过滤、接口 4 组（共 121 项）。

## [1.0.9] 2026-10-24 00:00

路线图 P0 收尾 + P2 观测：死号自动治理、账号日志独立保留、Prometheus 指标。

### 新增

+ [新增] `services/account_governance_service.py`：按间隔处理「AT 失效且 RT 失效」的死号，
  三档策略 `report / disable / purge`；默认只报告、默认关闭；单次上限 `max_per_run` 保护，
  超限自动降级为只报告。
+ [新增] **账号日志独立保留期**：`account` 类型日志单独按 `account_log_retention_hours`
  （默认 168h）清理，不再和业务调用日志共用 720h；清理走 `cleanup_before(record_type=...)`，
  只删指定类型。
+ [新增] `GET/POST /api/system/account-governance`、`POST /api/system/account-governance/run`。
+ [新增] `GET /metrics`（Prometheus 文本格式，管理员凭证鉴权）：账号分桶、可续期数/占比、
  队列任务与令牌数、数据库体积。
+ [新增] 设置页「凭据体检」卡片增加「自动治理与日志瘦身」：模式、间隔、日志保留期、保存与预检。
+ [新增] 测试：治理服务 6 组、接口 2 组（共 116 项）。

### 说明

+ [说明] 账号治理只针对 `unavailable`（AT 失效且 RT 失效/缺失）；`usable`（AT 仍有效）
  与 `recoverable`（AT 失效但 RT 可用）不会被处理。

## [1.0.8] 2026-10-24 00:00

按优化路线图落地 P0 前两项：账号页凭据筛选、号池健康告警。

### 新增

+ [新增] 账号列表支持按**凭据状态**筛选：可用 / 可恢复 / 死号 / RT 缺失 / RT 失效；
  筛选条件会带入全选作用域（`AccountSelectionScope.credential`），筛选后全选只会命中筛选结果。
+ [新增] `services/pool_alert_service.py`：定时统计可用账号数与可续期占比，低于阈值时写日志并推送 Webhook，
  同一问题在冷却期内只报一次；配置与状态落在 `data/pool_alerts.json` 与 `.pool-alerts-state.json`。
+ [新增] 接口 `GET/POST /api/system/pool-alerts`、`POST /api/system/pool-alerts/run`（支持 dry-run）。
+ [新增] 设置页「凭据体检」卡片增加「低可用告警」配置：启用开关、Webhook URL、最低可用账号、最低可续期占比、立即体检。
+ [新增] 测试：凭据筛选 4 组、告警服务 6 组、接口 3 组（共 108 项）。

### 说明

+ [说明] 告警默认关闭；未填 Webhook 时只在界面与日志中提示，不会外发任何请求。

## [1.0.7] 2026-10-24 00:00

把「RT 失效的账号还能不能用」变成可查、可清理：新增凭据体检与死号清理。

### 新增

+ [新增] `GET /api/accounts/credential-summary`：按 AT×RT 六种组合分桶统计——
  `usable`（AT 有效，还能请求）、`recoverable`（AT 失效但 RT 可用，下轮刷新恢复）、
  `unavailable`（AT 失效且 RT 失效/缺失，彻底不可用），并返回各桶数量与死号数量。
+ [新增] `POST /api/accounts/credential-cleanup`：预检（`dry_run=true`，默认）与实际删除
  `unavailable` 账号，删除走既有批量删除通道（会写账号日志）。
+ [新增] 设置页「凭据体检（AT / RT）」卡片：三桶数字、AT/RT 明细、两步确认清理死号。
+ [新增] API 冒烟测试覆盖体检与预检接口（共 97 项）。

### 说明

+ [说明] RT 失效不等于 AT 失效：AT 是独立 JWT，未过期且未撤销就仍可请求；
  只有「AT 过期 + RT 失效」才是彻底不可用。选号层已按此判定，不会把可请求的账号排除。

## [1.0.6] 2026-10-24 00:00

新增「旧项目目录同步」：给一个旧项目的持久化目录路径，按间隔增量同步账号、功能设置、
账号组与日志，并把新账号自动送进测活队列。

### 新增

+ [新增] `services/legacy_sync_service.py`：只读扫描旧库，按 `storage_revisions` 判断
  账号是否变化，未变化直接跳过；账号只增不改不删，设置默认只补缺（可切覆盖）。
+ [新增] 新账号自动测活：同步到的账号按每轮上限投递到既有检测队列，不额外起线程池。
+ [新增] 接口 `GET/POST /api/system/legacy-sync`、`POST /api/system/legacy-sync/run`：
  查看/保存配置、探测路径可用性、立即同步或试运行（dry-run 不写库）。
+ [新增] 设置页「旧项目目录同步」卡片：目录多行输入、同步间隔、设置同步方式、
  账号/账号组/日志/自动测活开关、每轮上限、路径探测结果与最近同步摘要。
+ [新增] 测试：同步服务 5 组用例 + 接口 2 组用例（共 96 项）。

### 说明

+ [说明] 旧库全程只读打开；同步状态写入 `data/legacy_sync.json` 与
  `data/.legacy-sync-state.json`，不新增数据库表，旧库版本差异不影响使用。
+ [说明] 代理节点不自动覆盖（避免打断线上代理），需要时在代理页导入。

## [1.0.5] 2026-10-24 00:00

账号刷新日志风暴修复：失效 refresh_token 被无限重试，导致数据库每天多出约百万条账号日志。

### 修复

+ [修复] `refresh_token_reused` / `refresh_token_expired` / `refresh_token_revoked` /
  `invalid_token` / `token_expired` 未被判定为**终态**刷新失败，账号永远停留在「待刷新」，
  生命周期巡检每 5 分钟重试一次并写一条日志。迁移后实测 2 小时产生 **72,960 条**账号日志
  （约 100 万条/天），数据库快速膨胀。现归入终态并写入 `refresh_token_invalid_at`，
  同一个账号只失败一次即退出重试。
+ [修复] 非终态刷新失败（网络抖动、429、5xx）没有冷却，同一账号每个巡检周期都会重试。
  新增 5 分钟退避（读取 `last_token_refresh_error_at`），过期扫描跳过冷却中的账号。
+ [新增] `tests/test_refresh_backoff.py`：终态错误判定、退避跳过、已失效 RT 跳过共 3 组用例。

### 说明

+ [说明] 本版本只改业务判定与重试策略，**数据库表结构没有任何变化**，旧库可直接使用。

## [1.0.4] 2026-10-24 00:00

控制台补上「更新日志」能力：版本信息与变更记录在界面内可查，且完全本地读取、不联网校验。

### 新增

+ [新增] 侧边栏底部显示当前版本号，点击打开「更新日志」弹窗。
+ [新增] 更新日志查看器：按版本展示日期与分组（新增 / 优化 / 修复 / 移除 / 重构），
  当前版本高亮，可切换「只看当前版本线 / 查看历史版本」。
+ [新增] `GET /api/system/changelog`：解析项目自带 `CHANGELOG.md`，按内容哈希缓存，
  只读本地文件、无任何外部请求。
+ [新增] `tests/test_changelog_service.py`：版本解析、归档分隔、条数上限、文件缺失、
  内容变更后缓存失效共 5 组用例。

### 优化

+ [优化] 更新日志版本规则明确为：小功能/优化/修复递增小版本号，大更新递增大版本号。

### 说明

+ [说明] 本版本替代了旧版被删除的「版本更新弹窗」：只展示本地更新日志，不再检查远端版本。

## [1.0.3] 2026-10-24 00:00

账号规模上来后「打开账号页慢、全选操作卡死」的性能专项。测试机 7,330 账号实测：
进度轮询单次响应 16.3 MB、全选批量操作耗时 178 秒，本版本分别降到 KB 级与数秒级。

### 修复

+ [修复] 批量操作进度轮询会重新投影**全部**账号行（`items` 未关闭）并回传全部 ID：
  7,330 账号时单次轮询 **16.3 MB**，浏览器与事件循环同时被拖死。现固定 `include_items=False`，
  ID 只回传前 500 个并附带 `updated_total / removed_total / ids_truncated`。
+ [修复] 大批量操作逐账号写进度事件（每个账号一次加锁 + 事件脱敏）：改为前 200 条抽样事件 +
  一次计数推进（`advance_refresh_progress`），其余合并为一条汇总事件。
+ [修复] 批量更新结束后重建**全表**管理 ID 集合：改为按令牌 O(1) 判断存活。
+ [修复] `access_token` JWT 载荷在每次行投影、就绪判定、选号、事件里重复解码：
  改为进程内 LRU 缓存（8,192 条），同一令牌一次请求只解码一次。
+ [修复] 账号候选索引分类对每个账号做两次凭据可用性判定（两次解码）：合并为一次。
+ [修复] 账号组统计每次请求遍历全池：改为账号存储增量维护 + 脏标记缓存，并对 `/api/account-groups` 的投影做 2 秒缓存（分组变更即时失效）。
+ [修复] 大号池每隔 5 秒整表重载造成周期性卡顿（7k 账号单次 0.5s）：
  快照 TTL 按规模分档（>2k 15s、>1万 30s、>5万 60s、>25万 120s）。

### 优化

+ [优化] 账号列表 20 条 / 500 条的投影耗时随 JWT 缓存与分组缓存下降。
+ [优化] 大批量操作的进度抽屉最多渲染 200 条事件 + 1 条汇总，避免上千 DOM 节点。

### 实测（测试机 16C/31G，7,330 账号，同一份生产库快照）

| 场景 | 1.0.2 | 1.0.3 | 变化 |
| --- | --- | --- | --- |
| 账号列表 page_size=20 | p50 83ms / max 559ms | **p50 18.9ms / max 98ms** | 4.4× |
| 账号列表 page_size=100 | p50 157ms | **p50 84.9ms** | 1.8× |
| 账号列表 page_size=500 | p50 571ms | **p50 301ms** | 1.9× |
| 账号组统计 | p50 171ms / max 70s | **p50 90ms / max 3.7s** | 大幅收敛 |
| 全选预览 | p50 121ms / max 79s | **p50 27.7ms / max 50ms** | 4.4× |
| 全选批量操作提交 | 79.4s | **0.65s** | 122× |
| 全选批量操作总耗时 | 178s | **2.8s** | 63× |
| 进度轮询单次响应 | 16.3 MB | **128 KB** | 127× |

补充修复：

+ [修复] 周期性全量快照重载改造为「先查 revision，变了才重载」（`StorageBackend.load_accounts_revision`）：
  单进程部署下 7,330 账号每 15 秒一次的全表加载+规范化+回写被彻底消除。
+ [修复] 每次账号保存后对整个号池做 `deepcopy`：改为只同步实际写入的行，
  单账号保存从 O(pool) 降到 O(1)，后台刷新不再长时间持有账号锁。
+ [修复] 全选/预览用 `list_accounts()`（复制全部账号字典）构造目标：改为直接读实时记录，
  7,330 账号的全选预览从 1.8s 降到 28ms。
+ [新增] `tests/test_snapshot_refresh.py`：revision 未变不重载、revision 变化触发重载。

## [1.0.2] 2026-10-24 00:00

启动即自动接管旧数据：容器第一次启动时会自己发现旧库并完成迁移，不再需要手工执行脚本。

### 新增

+ [新增] `scripts/auto_migrate_legacy.py`：容器入口在 uvicorn 启动前自动执行。
  自动探测 `/legacy`、`/legacy-data`、`/old-data`、`/app/data`、`/data/legacy` 与
  `QINGMENG_LEGACY_DIRS` 指定的目录，发现含账号的旧库即开始迁移。
+ [新增] 多源合并：以账号最多的旧库为基线快照，其余旧库的账号 / 授权密钥 / 调用日志按唯一键
  `INSERT OR IGNORE` 合并（同一 AT 不会重复入库），设置、代理组、账号组只在目标为空时继承。
+ [新增] 迁移安全阀：目标库已有账号时直接跳过并打印原因，绝不覆盖；旧库全程只读打开；
  成功后写 `.auto-migrate.json` 标记（来源、账号数、耗时、保留期、最近 10 次运行），后续启动自动跳过。
+ [新增] `--merge` 增量合并模式：目标库已有账号时也能把其它旧库并入（只 INSERT OR IGNORE，
  不覆盖现有账号与设置），用于把多套旧部署的账号汇到一个新实例。
+ [新增] `QINGMENG_AUTO_MIGRATE`（1/0）与 `QINGMENG_LEGACY_DIRS`（多个用 `:` 分隔）两个开关，
  compose 已内置示例挂载 `- /旧数据目录:/legacy:ro`。
+ [新增] `tests/test_auto_migrate_legacy.py`：多源合并去重、二次启动幂等、开关关闭、无源目录共 4 组用例。

### 优化

+ [优化] 迁移完成自动冻结日志保留期（旧库未显式设置时写入 8760 小时），避免首次启动清理历史。
+ [优化] 数据文件（图片/缩略图/任务/可编辑文件）按内容与大小跳过已存在文件，重复迁移不重复复制。

## [1.0.1] 2026-10-24 00:00

真机（测试服务器 16C/31G）部署验收时发现的问题修复，并新增旧版数据迁移能力。

### 新增

+ [新增] `scripts/migrate_legacy_data.py`：旧版 chatgpt2api → 倾梦GPT 数据迁移工具。
  支持 SQLite 直接快照迁移、PostgreSQL 走新版 StorageBackend 写入、`--dry-run` 预演、
  `--verify` 启动级校验（账号是否能全部加载、调度索引覆盖多少）、图片与任务文件一并复制。
+ [新增] 迁移默认把日志保留期冻结为 8760 小时：首次启动的保留清理不会删除旧库历史日志
  （实测旧库 28,929 条调用日志，若按默认 24h 保留会在启动瞬间被清空，已在 1.0.1 中规避）。
+ [新增] `tests/test_migrate_legacy_data.py`：迁移工具的预演、正式迁移、文件复制、强制覆盖备份、
  历史保留策略共 3 组用例。

### 修复

+ [修复] 批量导入复杂度 O(n²)：每导入一个账号都会重建一次全池管理 ID 集合，20 万账号十分钟
  跑不完。改为批次内共享集合后，测试机实测 **20 万账号 73.5s 完成（约 2,720 账号/秒）**。
+ [修复] 深度翻页 O(offset)：20 万账号第 1900 页需 102ms。无墓碑时直接切片后 **0.10ms**。
+ [修复] 前端 history 路由硬刷新返回 404（`/accounts`、`/settings` 等）。非 API 路径回退
  index.html，未知 API 路径仍返回 404。
+ [修复] 账号列表投影阻塞事件循环，改入线程池执行。

### 优化

+ [优化] 迁移工具输出源库账号/日志/代理/设置清单，目标已存在时强制备份并禁止静默覆盖。

## [1.0.0] 2026-10-23 00:00

首个企业级重构版本。底层调度、队列、数据库、并发与前端主题全部按 100 万账号标准重做，
旧版 7000+ 账号下出现的「选号 2 分钟、检测不准、AT 刷新失效、代理不切换、高并发崩机、配置死板」
逐项定位并修复。

### 重构

+ [重构] 新增 `services/account_index.py`：选号改为增量维护的候选索引。按「模式 / 套餐 / 来源」分桶，
  每桶用环形队列保存仍有余量的令牌，选号从「每次请求全表扫描」变为常数时间出队；
  账号重新分类只换 epoch 惰性失效，不产生 O(n) 删除；忙号到达并发上限即退出队列，释放后自动回队。
+ [重构] `services/account_service.py` 接入调度索引：账号表改为带写入钩子的映射，新增 / 更新 / 删除 /
  令牌轮换同步维护索引，图片选号、文本取号、在途计数全部走索引路径。
+ [重构] 账号表新增管理 ID 反向索引与插入顺序表：按 ID 查账号、ID 批量解析不再全表遍历；
  分页改为「无筛选直接切插入序窗口，有筛选流式扫描并只投影当前页」。
+ [重构] 快照刷新 TTL 随号池规模自适应（1 万 / 5 万 / 25 万以上分别放宽），
  百万号池不会再出现「整表重载一直在跑」。
+ [重构] 新增 `services/account_check_queue.py`：批量检测、AT 刷新、号池同步统一进入异步队列。
  单一有界线程池 + 检测/刷新/同步三条通道轮转取任务 + 一次只领一个令牌，
  百万账号任务只占「一个指针/账号」，不再为每个账号创建一个 future。
+ [重构] 新增 `services/hardware_profile.py`：启动即识别 CPU 核心数、CPU 型号、内存、磁盘容量与 IO，
  自动判定低配 / 中配 / 高配 / 旗舰并给出推荐基础参数（仅作默认值，不覆盖用户保存值）。
+ [重构] 新增 `services/adaptive_governor.py`：智能自适应负载调度。CPU > 85% 或内存 > 90% 判定过载并
  立即逐级降配；CPU < 70% 且内存 < 80% 连续 300 秒后一次性精准回弹到用户原始设置。
  支持「智能自动 / 手动锁定」双模式，全程不回写用户配置。
+ [重构] 全局账号处理并发上限 100 彻底解除：`account_processing_concurrency` 改为无上限（最小 1），
  实际生效值 = 用户保存值 × 当前调度比例（下限 1）。
+ [重构] 异步线程池大小改为网页配置，并由调度器联动伸缩（过载降、恢复升），不再依赖环境变量。
+ [重构] 新增 `services/proxy_health.py`：出口健康注册表。被动记录请求成败 + 主动探测代理组节点，
  连续失败熔断、冷却后自动恢复、失败越多冷却越久；整组不可用时自动回退直连。
+ [重构] 新增 `services/database_maintenance.py`：数据库健康检查、统计信息优化、索引重建、空间压缩、
  WAL 截断与一键修复，SQLite 与 PostgreSQL 分别适配。
+ [重构] 数据库概览新增碎片率、空闲页、WAL 体积等指标，维护步骤逐条返回耗时与结果。
+ [重构] 设置页新增「智能调度与维护」分组：硬件识别、实时负载、生效比例、阈值策略、维护按钮、
  队列状态、代理健康、主题切换集中在一页完成，全部配置网页可视化，无需改 yml。
+ [重构] 概览中心新增「1 小时」统计周期，与 24 小时 / 7 天 / 30 天并列；前后端契约同步。
+ [重构] 前端主题系统重做：默认 / 倾梦·青瓷 / 星夜·霓虹 / 樱语·柔光 / 曜石·极简五套独立皮肤，
  配色、圆角尺度、字体搭配、密度、描边与投影各自独立，右上角一键切换。
+ [重构] 品牌私有化：控制台名称、登录页、页面标题、侧边栏、浏览器存储键、搜索技能、WebDAV 默认目录、
  Python 包名与镜像名统一为倾梦 / qingmeng 体系；环境变量新增 `QINGMENG_*` 并保留旧名兼容。

### 新增

+ [新增] `POST /api/accounts/check`：批量账号检测，走异步队列并复用统一进度投影。
+ [新增] `GET /api/system/scheduler`、`POST /api/system/scheduler/mode`、`POST /api/system/scheduler/policy`：
  硬件与负载状态、双模式切换、阈值策略保存。
+ [新增] `GET /api/system/database`、`POST /api/system/database/maintenance`：
  数据库状态与一键修复 / 优化 / 重建索引 / 压缩。
+ [新增] `GET /api/system/queue`、`POST /api/system/queue/{job_id}/cancel`：任务队列观测与取消。
+ [新增] `GET /api/system/proxy-health`、`POST /api/system/proxy-health/probe`：出口健康与立即探测。
+ [新增] 账号列表分页快速选择 500 / 1000 / 5000 条，并提供「自定义每页数量」输入（上限 10000）。
+ [新增] `tests/` 测试套件：调度索引、异步队列、自适应调度器、数据库维护、账号选择集成共 66 项通过。
+ [新增] `scripts/bench_account_selection.py`：百万账号调度基准脚本，可复现选号延迟数据。
+ [新增] Docker 部署：`Dockerfile`、`docker-compose.qingmeng.yml`、`deploy/docker-entrypoint.sh`，
  处理 DNS 解析异常与容器网络兼容，镜像名自带 `qingmeng`。
+ [新增] 文档：架构现状分析、百万级目标架构、自适应调度说明、Docker 部署运行手册。

### 优化

+ [优化] 账号分组统计与操作进度投影不再复制全量账号，改为流式读取，内存占用与单次请求耗时同步下降。
+ [优化] 无筛选翻页只读取当前页窗口，不再为整池账号创建字典副本；无墓碑时直接切片，
  20 万账号深度翻页从 102ms 降到 0.10ms。
+ [优化] 进度错误脱敏只使用当前操作自带的令牌提示，去掉全池扫描。
+ [优化] 调度索引仅在状态、额度、凭据、套餐、来源变化时重新分类，普通计数与时间戳更新不触发。
+ [优化] 前端图标集按实际使用重新生成，移除已删除功能的残留图标。
+ [优化] 账号列表投影移入线程池，整池规模的分页计算不再阻塞事件循环。

### 修复

+ [修复] 选号耗时随账号数线性增长（7000 账号已需数十秒到 2 分钟）。改为索引出队后 p50 ≈ 0.003ms，
  百万账号实测 24.7 万次选号/秒。
+ [修复] 批量导入复杂度为 O(n²)：每导入一个账号都会重建一次全池管理 ID 集合，
  20 万账号导入十分钟仍未完成。改为批次内共享集合后，20 万账号 73.5s 完成（约 2720 账号/秒）。
+ [修复] 浏览器直接刷新 /accounts、/settings 等前端路由返回 404（history 模式缺少 SPA 回退）；
  现在非 API 路径回退到 index.html，未知 API 路径仍返回 404。
+ [修复] 批量任务一次性提交 N 个 future 造成的队列堵塞、线程堆积与炸机风险。
+ [修复] 批量任务并发被硬编码上限 100 截断，用户设置更大的值也不生效。
+ [修复] 代理节点失效后仍被反复选中、不会切换备用出口：新增失败记录与可用性判定，
  支持熔断、恢复与整组回退直连。
+ [修复] 过载时没有任何自我保护，线程池与并发固定不变导致整机卡死。
+ [修复] 账号列表与导出在大量数据下的全量拷贝与卡顿。
+ [修复] 概览中心缺少小时级精度的统计口径。
+ [修复] 远程更新检测会联网校验版本：本版本彻底移除更新检查、更新任务及其接口、页面与代码。
+ [修复] 顶部「服务」按钮及其弹窗、导航项、外链与文案全部删除，界面不再包含任何原作者入口。
+ [修复] 账号检测与 AT 刷新此前只依赖单次请求内的同步返回，现改为队列化执行并写回同一进度投影，
  坏号不再显示为正常。

### 移除

+ [移除] `/api/system/update-status`、`/api/system/update-task`、`/api/system/update` 及
  `services/update_service.py`、`services/update_status_service.py`、`contracts/updates.py`。
+ [移除] 前端版本更新弹窗、更新检查轮询、版本红点、`api/version.ts`、`lib/release.ts`。
+ [移除] 顶部「服务」按钮、交流与服务弹窗与 `headerServiceItems` 外链配置。
+ [移除] 侧边栏 GitHub 外链、登录页 GitHub 与 Powered by 标识。
+ [移除] `deploy/install.sh`（从原仓库 raw 地址拉取的一键安装脚本）与 `docker-compose.local.yml`、
  `docker-compose.postgres.yml` 两套旧编排；统一为 `docker-compose.yml` 与 `docker-compose.qingmeng.yml`。
+ [移除] 发布流水线中的「在线更新发布包 / checksums」步骤，CI 改为「测试 + 构建 + 多架构推镜像」。

### 文档

+ [新增] `docs/architecture/01-current-architecture.md`：重构前架构剖析与瓶颈归因。
+ [新增] `docs/architecture/02-million-pool-architecture.md`：百万账号分层、选号索引、队列、
+   分页、出口状态机与容量模型。
+ [新增] `docs/architecture/03-adaptive-scheduling.md`：自适应调度器状态机、阈值与可观测字段。
+ [新增] `docs/architecture/04-router-and-contracts.md`：新增/变更/移除的控制面接口对照表。
+ [新增] 重写 `docs/deployment.md`：Docker 部署、DNS 异常处理、离线部署、首次检查清单、
+   压测口径、升级、备份恢复与常见问题。
+ [新增] 重写 `README.md`：问题-方案对照表、能力清单、快速开始、接口表、容量建议与许可说明。


---

## 历史版本（重构前）

以下条目来自重构前的版本线，保留作为行为变更的历史参考。

## 3.2.4 - 2026-10-21

+ [新增] 图片存储支持多个 Cloudflare R2 目标，可在设置中管理目标、测试连接、启用/停用并按图库已管理字节数分配上传；R2 失败时保留本地待同步副本。
+ [优化] 图片资产记录 R2 目标与对象 key，读取、删除、压缩同步和全量同步复用原目标；图片 R2 目标与备份使用的单一 R2 配置保持独立。

## 3.2.3 - 2026-09-09

+ [新增] Python 图片接口和共享模型列表支持 `gpt-image-2.5`、`gpt-image-2.5-flare`、`gpt-image-2.5-sunburst`，通过 ChatGPT Web 的 `auto` 路由兼容，不包含 `exact` 别名。
+ [优化] 默认聊天模型精简为 `gpt-5.6` 和 `auto`，保留现有图片模型；`/v1/models` 与控制台共用模型目录，不再追加上游实时发现的其他模型。
+ [优化] 图片调用日志补齐实际出图分辨率与数量，覆盖普通响应、SSE 和 Studio 异步任务；列表直接展示实际分辨率，请求尺寸、质量和返回格式放在详情中，终端完成日志增加实际宽高，复用已解析的图片信息。
+ [优化] 控制台页面切换增加延迟显示的加载进度与淡入效果，保留侧边栏原有样式。
+ [修复] 手机端侧边栏展开时不再沿用桌面端折叠状态。

## 3.2.2 - 2026-08-11

+ [新增] 设置页新增控制台请求超时、图片首次轮询等待和图片轮询间隔，默认分别为 600 秒、5 秒和 5 秒。
+ [优化] 日志、图片、账号和设置等控制台请求共用可配置的等待上限，登录状态检查保留 8 秒；联网搜索固定使用 10 分钟总时限并额外预留 30 秒返回最终响应，可编辑文件任务固定使用 20 分钟总时限。
+ [优化] 管理员登录或刷新控制台时检查一次新版本；发现更新后 Header 与版本弹窗统一以黄色提示，打开版本弹窗不再重复检查。
+ [优化] 对话画图的参考来源在宽屏中停靠并挤压对话区，窄屏复用统一抽屉；来源列表独立滚动并保留引用高亮。
+ [优化] 概览中心统一使用 12px 卡片圆角，并将模型请求分布的统计口径说明贴近标题展示。
+ [修复] 概览中心调用活跃度在当前统计周期没有请求时展示空态提示。

## 3.2.1 - 2026-08-10

+ [优化] 模型请求分布补充统计口径说明，仅统计成功及部分成功请求。
+ [修复] Dashboard 只在小时聚合表结构不兼容时重建完整投影；仅状态表变化时保留兼容的 30 天历史并重新建立 Call Record 检查点。
+ [修复] 用户删除调用日志后不再触发 Dashboard 全量重建，避免较短的日志保留周期使 7 天和 30 天统计随之收缩。

## 3.2.0 - 2026-08-10

+ [新增] 概览中心新增运行环境面板，展示运行方式、应用版本、实例与系统信息、CPU 与内存占用、数据盘、服务运行时间及网络速率。
+ [新增] 设置页新增概览中心偏好，可设置默认统计周期和 5–300 秒自动刷新间隔；默认使用 24 小时和 10 秒，并保存在当前浏览器。
+ [优化] 概览中心重新组织账号、调用与运行环境信息，保留模型请求分布，并提供调用结果、调用活跃度、成功耗时和模型耗时视图，各图表可独立切换 24 小时、7 天和 30 天。
+ [优化] 概览数据统一由后端生成单次快照；进入页面立即请求一次，页面可见时按设置间隔串行刷新，页面隐藏后停止，后台刷新保留最近一次可用数据。
+ [优化] 统一代码许可证、中英文文档标识和项目元数据为 AGPL-3.0，并保留上游 MIT 版权与许可声明。
+ [修复] 修改概览中心默认周期后，返回已缓存的概览页面会立即应用新设置，不影响页面内各图表的独立切换。
+ [修复] 调用活跃度恢复格子悬浮详情，并在首次进入和切换统计周期时播放进入动画。

## 3.1.1 - 2026-08-08

+ [优化] 概览指标改用增量持久化投影，成功率、成功耗时、模型成功请求分布和当前并发使用统一的数据契约。
+ [修复] GenBox 推送仅接受已登记在 Gallery 索引中的有效图片，推送时携带生成元数据并保留源图片；未登记、外部来源或无效内容不会进入推送队列。
+ [修复] Studio 自动推送在 `CHATGPT2API_BASE_URL` 为空、按当前请求生成图片地址时仍可正常识别来源，同时继续执行来源校验与 Gallery 读取门控。
+ [修复] 可滚动弹层在桌面和窄屏视口保持统一高度，最小化的任务与请求详情面板支持拖拽定位。

## 3.1.0 - 2026-08-07

+ [新增] 管理控制台支持检查 GitHub Release，并在受管 Docker 运行时中执行持久化在线更新；后端统一拥有下载、校验、安装、回滚与重启任务，页面刷新后可继续查看进度。
+ [新增] 手动添加与编辑账号支持填写 AT 和 RT；编辑凭据时使用稳定管理 ID，留空不会覆盖已有凭据。
+ [新增] 账号导入支持选择目标账号组；CPA 与 Sub2API 远程导入全局只运行一个任务，Sub2API 测试连接后直接展示远程分组。
+ [新增] 账号管理支持导入本地 Sub2API JSON 文件，兼容常见导出结构与嵌套凭据字段。
+ [新增] 账号批量处理支持跨分页全选当前筛选结果。
+ [新增] 图片管理支持按配置手动推送到 GenBox，Studio 可在生成成功后通过有界队列自动推送。
+ [优化] 设置页的远程 CPA 与 Sub2API 导入统一使用账号批量操作抽屉展示进度，并支持离开页面后恢复进行中的任务。
+ [优化] 图片与调用日志自动清理统一使用小时保留周期，默认保留 24 小时；日志按精确时间滚动清理。

## 3.0.0 - 2026-08-05

+ [新增] 账号、用户密钥、设置、调用日志和指标统一使用 Application Database，支持 SQLite 与 PostgreSQL 18。
+ [新增] 一键安装支持 SQLite、本地 PostgreSQL 18 容器和已有 PostgreSQL URL，并提供可叠加的 PostgreSQL Compose 配置。
+ [新增] 提供 Chat Completions、Responses、Messages、搜索、图片生成、图片编辑和 PPT / PSD 可编辑文件任务接口。
+ [新增] Vue 3 管理控制台覆盖概览、账号、代理、日志、实时监控、图片管理、对话画图和系统设置。
+ [新增] 账号管理支持 OAuth、Access Token、Session JSON、CPA、远程 CPA 和 Sub2API 导入，以及指定账号的文本与图片测试。
+ [新增] 对话画图支持文本、搜索、文生图、图生图、多图参考、局部编辑、Markdown、任务恢复和本地提示词库。
+ [新增] 图片管理支持本地与 WebDAV 存储、标签、下载、压缩、清理和存储状态查看。
+ [新增] 代理管理支持账号代理、账号组代理、多出口代理组、节点图片并发、默认出口和备用出口。
+ [优化] 账号状态、代理关系、失败分类、日志详情和监控详情统一由后端输出业务投影，前端负责交互与展示。
+ [优化] 批量刷新、同步、导入和账号核验共用账号处理并发设置，批量进度按账号或资源实时展示。
+ [优化] 图片请求统一记录账号、出口、上游错误和各阶段耗时，实时监控与持久化日志复用同一条诊断链路。
+ [优化] 桌面端与移动端统一表格、列表、分页、加载、空状态、菜单、抽屉和滚动规则，列表支持固定视口与随页面展开。
+ [优化] 概览指标采用缓冲写入并保留最近 30 天；调用卡片直接使用汇总与切号统计，调用结果、成功率、成功耗时和切号明细统一按时间展示。
+ [优化] R2 备份覆盖 Application Database，并可按设置包含图片、图片任务与生成文件。
+ [修复] AT 失效时使用有效 RT 刷新；AT 失效且没有可用 RT 的账号不会继续显示为正常或参与调度。
+ [修复] 图片失败统一决定公开错误、重试、账号处置和诊断信息，减少不同接口之间的行为漂移。
+ [修复] Studio 可恢复的图片任务继续轮询原任务，避免重复创建任务或裁剪对话历史。
+ [修复] 文件任务按 API Key 隔离创建、查询和删除，成功产物可通过随机公开链接下载。
+ [修复] 提示词更新请求允许较慢的远端下载，提示词弹窗滚动到底部后可继续加载后续内容。
+ [修复] 一键安装脚本支持通过 `curl | bash` 从标准输入执行，不再因缺少 `BASH_SOURCE[0]` 提前退出。
