# 创意工坊（Prompt 展示 → 一键创作）开源选型调研

> 调研日期：2026-12-26 凌晨（北京时间）；GitHub 数据快照：2026-12-25 UTC  
> 状态：调研笔记，不是现行行为契约；本次只新增本文件，未改代码。  
> 参考站：<https://yunzhiapi.cn/?page=workshop>（2026-12-25 抓取）

**证据口径。** 下表的 `★`、`最近 push`、`许可`、`archived` 均取自对应仓库的 GitHub REST API
`https://api.github.com/repos/{owner}/{repo}`；`最新发布` 取自
`https://api.github.com/repos/{owner}/{repo}/releases/latest`（返回 404 即该仓库没有 GitHub
Release）。这是快照，数字会变，引用时请保留日期。仓库链接在“项目”列，发布链接在“活跃”列。
功能描述优先引用官方文档，许可结论优先引用仓库 `LICENSE` 原文；本文是工程/许可文本研读，不构成法律意见。

---

## 1. 一页结论

1. **不自研“通用工作流引擎”，也不 fork 任何大应用。** 在现有 Vue 3 用户门户 + FastAPI +
   OpenAI 兼容网关上做一个薄的“创意工坊”：作品展示、提示词详情、复制、开始创作、轻量助手。
   深层工作流留到有真实需求后，再以独立服务方式接 ComfyUI 或自建“配方”。
2. **“工坊”不是第二个提示词库。** 参考站展示的是“提示词 + 样图/样片 + 复制 + 开始创作”，
   现有 `PromptLibraryService` 继续管提示词正文；工坊只新增 `workshop_item`（展示条目、
   样图、参数、发布状态）并引用提示词库条目 revision。不要另建数据源，也不要在浏览器直拉第三方。
3. **现有基础已覆盖大部分底层能力（以下为工程判断，不是测量）。** 图像生成/编辑已有异步 `Image Task` 端点；
   `PromptLibraryItem` 已带 `image_model`/`image_size`/`image_count`/`preview`；模型目录已区分
   `image`/`video`，模型 profile 已写 `/v1/video/generations`。缺的是**工坊展示层、用户门户里的
   一键创建入口、把提示词/模型/参数带过去的路由，以及“创意助手”的受限工具层**。
4. **Prompt 内容可借 `prompts.chat`：代码 MIT、提示词数据 CC0，且本身可自托管。**
   没找到成熟的开源“prompt + 样图/样片 + 开始生成”一体应用。本轮发现两个同类小项目
   （`sunchuxi/open-prompts` Apache-2.0、`Joycai/open-prompt-gallery` MIT），但都是 0 星的新仓库，
   只能当参考。展示层的现成开源范本是 Civitai 这类重社区，不适合直接搬。
5. **高级画布先做“配方”，后评估 ComfyUI。** Phase 2 先做服务端 workflow recipe（模板 + 少量
   受控步骤）；如果确实有重度用户和 GPU 预算，再把 ComfyUI 作为**独立 worker** 接进来。
   SwarmUI 的 “Generate 简单页 / Comfy Workflow 原始图” 双轨是最佳产品参照。
   InvokeAI 是功能最全的 Apache-2.0 标杆，但它自带模型后端，不适合嵌进我们的网关。
6. **许可证是比“能不能跑”更硬的约束。** Open WebUI 的品牌限制、LobeHub 的衍生作品商用限制、
   Dify 的多租户/Logo/外观专利限制、Flowise 的归档 + 商业目录，决定了它们只能参考或独立部署，
   不能 fork 进我们的产品。我们仓库本身是 AGPL-3.0-only；GPL-3.0 的 ComfyUI 在方向上是兼容的，
   但链接/分发时要完整履行 AGPL 义务，而且**自定义节点和模型权重各有许可，需要单独审**。

---

## 2. 参考站拆解（先对齐“工坊”是什么）

2026-12-25 抓取 `https://yunzhiapi.cn/?page=workshop` 的页面（当时**没有已发布作品**）：

- 页面导航把“提示词库”和“创意工坊”分列，说明这是两个产品面：前者是文本提示词，后者是**带样片的作品**。
- 工坊有“工坊搜索”“热门作品”“匹配结果”；作品卡片只有 `name`、`typeLabel`（图片/视频）、`author`
  等字段（页面是前端模板，观测到 `{{ item.name }}`、`{{ item.typeLabel }}` 等占位符）。
- 作品详情有“完整提示词”“复制内容”“开始创作”，视频还显示“下载视频”，图片显示“下载图片”。
- 空状态原文：“创意工坊暂无作品 / 管理员尚未收录任何图片或视频提示词，敬请期待。”——说明**作品由管理员收录**，
  不是用户 UGC 自动进入。
- 右侧有“创意工坊超级助手 / 云智超级助手”，自述“支持模糊提问，可调用接口、模型、词库、公告、统计与友情链接数据”。

**未能验证的部分（明确说明）：** 因为当前没有已发布作品，页面只剩前端模板；“开始创作”打开什么
（新对话？生成弹窗？哪个模型？是否扣额度？）、详情是否带模型/尺寸/种子、助手工具的真实调用与权限边界，
都无法从该页面确认。参考站也没有给出开源许可或代码仓库，因此只能借鉴交互思路，**不复制其提示词、
样图或代码**。对“开始创作→生成→结果→再发布”的闭环，本文按我方产品目标补足。

**对需求的 5 个拆解：**

| 需求 | 本质 | 现成开源里有没有“开箱即用”的 |
| --- | --- | --- |
| 提示词库 + 结果（创意工坊） | 管理员策展的“提示词 + 样图/样片 + 参数”卡片，可复制、可一键复刻 | 没有整套；prompt 语料/管理很多，带样片+一键复刻的成熟应用没找到 |
| 简单创作 | 从作品点击后 1–2 步就出图/出视频 | 各家聊天/生成页都可以，但没有和“作品”打通 |
| Agent 对话 | 聊天气泡 + 工具调用 + 站内数据检索 | 非常多（Open WebUI/LobeHub/LibreChat…），但都另起一套用户体系 |
| 高级画布/工作流 | 节点、连线、多步生成、复用模板 | ComfyUI/InvokeAI/SwarmUI/Dify/Langflow；没有为我们网关准备的 |
| 一键流程 | 降低选择成本：默认模型、默认尺寸、少参数、失败可解释 | Fooocus/SwarmUI 已是很好的 UX 参照 |

---

## 3. 我方现有基础（决定了“薄 UI”是正确路线）

- 仓库定位：Vue 3 + Python 3.13 + PostgreSQL 的 OpenAI 兼容文字/搜索/图像接口；许可 **AGPL-3.0-only**
  （保留上游 MIT 部分）。见 [`README.md`](../README.md)。
- 管理端已有 **Studio**（`/studio`，capability `studio`）与 **Gallery**；用户门户是**独立构建入口**
  （`web-vue/user`，与 admin 分开），现有路由是 overview、wallet、monitor、plans、pricing、keys、
  usage、invite、audit、profile，**尚无创意工坊/用户侧工作室**。见
  [`web-vue/src/user/router.ts`](../web-vue/src/user/router.ts) 与
  [`web-vue/vite.config.ts`](../web-vue/vite.config.ts)。
- 已有 **Prompt Library** 统一视图：`GET /api/prompts` 返回 `PromptLibraryView`，条目字段含
  `id/source_id/source_name/title/prompt/description/preview/link/author/category/image_model/image_size/image_count`；
  架构文档明确“Studio 只把选中的提示词写入本地草稿或任务请求，不在前端拉第三方源”。见
  [`docs/prompt-library-architecture.md`](./prompt-library-architecture.md)、
  [`api/prompts.py`](../api/prompts.py)、[`contracts/prompts.py`](../contracts/prompts.py)。
- 图像生成/编辑走**异步 Image Task**：`POST /api/image-tasks/generations`、
  `POST /api/image-tasks/edits`、`GET /api/image-tasks`、`POST /api/image-tasks/{task_id}/resume-poll`；
  所有权、队列、终态、资产与可恢复轮询由后端负责，Studio 只轮询未终态任务。见
  [`api/image_tasks.py`](../api/image_tasks.py)、
  [`docs/adr/0002-studio-uses-asynchronous-image-tasks.md`](./adr/0002-studio-uses-asynchronous-image-tasks.md)。
- **视频在模型层已有位置**：`model_profile_service` 支持 `kind` 的 `video`，并映射到
  `/v1/video/generations`；计费单位有 `video`/`video_second`。见
  [`services/model_profile_service.py`](../services/model_profile_service.py)、
  [`services/user_billing_service.py`](../services/user_billing_service.py)。
  **但“视频生成现在能端到端跑通”本轮没有实测**，落地前要单独验收（模型表、网关路由、任务状态、存储）。

结论：工坊应当是在这些现有语义之上的一层**展示 + 入口**，而不是新一套生成后端。

---

## 4. 12 个必评候选（快照 2026-12-25 UTC）

类别：**(a)** 可部署的完整应用；**(b)** 组件/工作流引擎；**(c)** 值得抄 UI 思路的项目。
`★` 为 GitHub star 数（约数，保留原文精度），`push` 为默认分支最近 push 日期（UTC）。

| 项目 | 许可 / 活跃 | 类别 | 实际做什么 / 优势 | 对工坊的缺口 | 建议 |
| --- | --- | --- | --- | --- | --- |
| **[ComfyUI](https://github.com/Comfy-Org/ComfyUI)**（原 comfyanonymous） | GPL-3.0；★153.0k；[v0.50.0 · 12-23](https://github.com/Comfy-Org/ComfyUI/releases/latest)；push 12-25 | (b) 引擎 + 节点 UI | 节点图画布跑扩散模型工作流，带 API/后端；[workflow template API](https://docs.comfy.org/custom-nodes/workflow_templates)；自定义节点生态与模板多；迭代极快 | 不是工坊/一键流；多租户、计费、审核、素材管理全要自建；节点学习成本高；自定义节点与模型许可混杂；吃 GPU | **不 fork。** Phase 2 作为独立高级引擎（内部 HTTP API）；UI 只借鉴 |
| **[Fooocus](https://github.com/lllyasviel/Fooocus)** | GPL-3.0；★54.2k；v2.5.5 · 2024-08-12；push 2025-12-01 | (a) 极简出图 App | 以 prompt 为中心的极简 SDXL 文生图；“让用户只写一句话”的经典 UX 参照 | Release 停在 2024-08，仓库近乎停更；无编辑、视频、工作流、多用户与展示 | 只做简单流 UX 参考；**不作底座** |
| **[InvokeAI](https://github.com/invoke-ai/InvokeAI)** | Apache-2.0；★29.5k；[v7.0.1 · 12-19](https://github.com/invoke-ai/InvokeAI/releases/latest)；push 12-25 | (a)+(b) 本地创作工作台 | Generate、Canvas（图层）、Workflows 编辑器、Gallery、Prompt templates、<br>视频生成（[文档导航列 Wan 2.2 / LTX-2 / MiniMax H3](https://invoke.ai/users-guide/image-generation/prompting-guide/)）；最接近“完整创作工作室” | 自带本地模型后端，不接我们的 OpenAI 兼容网关；整套前后端；无展示/计费/多租户运营；通用接入成本高 | **Phase 2 标杆参考**；可单独评估“专业版”，不嵌主栈 |
| **[Krita AI Diffusion](https://github.com/Acly/krita-ai-diffusion)** | GPL-3.0；★11.1k；[v2.0.1 · 12-13](https://github.com/Acly/krita-ai-diffusion/releases/latest)；push 12-22 | (a) Krita 桌面插件 | 选区 Inpainting/Outpainting、Live Painting、ControlNet、IP-Adapter；[功能文档](https://github.com/Acly/krita-ai-diffusion/blob/1a7591f2ebf4ada6bce6556bd7a075b4b9805c27/docs/src/content/docs/basics.mdx) | 必须装 Krita 桌面端；无 Web、无展示/对话、无多用户/计费；GPL | **不可嵌入**；借鉴“选区→重绘”“实时绘画”交互 |
| **[Open WebUI](https://github.com/open-webui/open-webui)** | **Open WebUI License**（NOASSERTION，BSD 风格 + 品牌条款）；★162.1k；[v0.14.3 · 12-18](https://github.com/open-webui/open-webui/releases/latest)；push 12-25 | (a) 全栈 AI 聊天 | 多模型聊天/RAG/工具/Channels；[Images](https://docs.openwebui.com/features/images/)：聊天内生成、上传图片后编辑/组合、**mask + markup**；可接 OpenAI 兼容网关、Gemini、ComfyUI；Canvas、Artifacts | 没有“样图 + 完整 prompt + 开始创作”的工坊；许可带品牌限制（>50 用户/30 天不得改删品牌，除书面/企业许可）；用户、配额、计费、审核、内容运营需自成体系；重 | 可**独立部署**（不改品牌）作内部工具；**不 fork**；借鉴聊天内生成/改图与连接器设计 |
| **[LobeChat / LobeHub](https://github.com/lobehub/lobehub)**（原 lobehub/lobe-chat） | **LobeHub Community License**（NOASSERTION；Apache 2.0 + 附加条款）；★86.9k；[v2.3.11 · 12-20](https://github.com/lobehub/lobehub/releases/latest)；push 12-25 | (a) Agent 聊天平台 | agents、memory、MCP 等；官方文档有 [Image & Video Generation](https://lobehub.com/docs/usage/getting-started/generation)；UI 精致、助手生态成熟 | 无作品展示；许可：原样商用允许，**开发并分发衍生作品需向厂商买商业许可**；另一套用户/数据模型；重 | **仅借鉴 UI/助手市场**；不嵌入、不 fork |
| **[LibreChat](https://github.com/LibreChat-AI/LibreChat)**（原 danny-avila） | MIT；★48.6k；**无 GitHub Release（latest 404）**；push 12-25 | (a) 自托管 AI 平台 | 多模型；Agents/Subagents、MCP、Skills、Artifacts、Code Interpreter、Web Search、Memory、Projects、[图像生成与编辑](https://www.librechat.ai/docs/features/image_gen)、[Prompt Library](https://www.librechat.ai/docs/features/prompts)、多用户认证 | 无“样图展示→开始创作”的工坊；需自接 SSO/余额/模型目录；独立系统；没有正式 Release（rolling main），升级要自己锁 SHA | **若坚持要完整 Agent 聊天，这是首选 sidecar（MIT）**；不 fork；MVP 不引入 |
| **[Open Canvas](https://github.com/langchain-ai/open-canvas)**（LangChain） | MIT；★5.5k；**已归档**；push 2026-02-25；无 Release | (c) 对话 + 文档画布 | 面向 chat/写作/代码的画布式 UX（“a better UX for chat, writing content, and coding”） | 已归档、无发布、无图像/视频工作流、无展示；不能作为依赖 | **不用**；只借鉴“对话与产物并排” |
| **[Dify](https://github.com/langgenius/dify)** | **Dify Open Source License**（NOASSERTION；改版 Apache 2.0）；★163.7k；[1.21.1 · 12-25](https://github.com/langgenius/dify/releases/latest)；push 12-25 | (b) Agentic 工作流 / RAG 平台 | 可视化 Workflow/Chatflow、Agent、知识库、工具，发布 Web App / API / MCP；成熟、活跃、文档全（[docs](https://docs.dify.ai/en/home)） | 许可：**多租户服务需书面授权**；前端不得删改 LOGO/版权；声明外观设计专利；无图像/视频画布与展示；一套大栈 | **不入栈**；只借鉴工作流/发布层（或先买商业授权） |
| **[Langflow](https://github.com/langflow-ai/langflow)** | MIT；★157.5k；[v1.14.1 · 12-15](https://github.com/langflow-ai/langflow/releases/latest)；push 12-25 | (b) 低代码 Agent/流程构建器 | 可视化搭 agents/workflows；可把 flow 暴露成 [MCP server](https://www.langflow.org/blog/build-mcp-server-langflow/)；Python，活跃 | 不产素材、无 Gallery；认证、多租户、计费、审核、内容运营都要另建；重 | 可选引擎（如果高级 agent 流程真有需求）；**非 MVP，不 fork** |
| **[Flowise](https://github.com/FlowiseAI/Flowise)** | Apache-2.0，**但 enterprise/ 目录与显式标注文件为商业许可**；★55.6k；flowise@3.1.4 · 2026-07-29；**已归档**；push 2026-08-13 | (b) 可视化 AI Agent | 拖拽构建 Agent/flow | 官方 [Sunset 公告](https://flowiseai.com/sunset)：2026-08-10 归档，npm 包/Docker 镜像标记弃用；不再维护 | **不采用**（新项目） |
| **[SillyTavern](https://github.com/SillyTavern/SillyTavern)** | AGPL-3.0；★37.1k；[1.20.1 · 12-20](https://github.com/SillyTavern/SillyTavern/releases/latest)；push 12-23 | (a) 深度用户 LLM 前端 | 角色卡、预设、扩展、多后端；面向角色扮演/重度用户（prompt/preset 管理成熟） | 与创作工坊不是同一场景；无作品展示、无图像工作流、无多租户/计费 | **不采用**；只参考 prompt 预设管理 |

**必要的许可证原文（都来自仓库 LICENSE，不是二手总结）：**

- Open WebUI：`LICENSE` 第 4 条禁止改动/删除/遮蔽 “Open WebUI” 品牌；例外是“任意滚动 30 天内终端用户 ≤50”、
  书面许可或企业许可。许可正文：<https://github.com/open-webui/open-webui/blob/main/LICENSE>。
  50 人门槛不是“禁止使用”，是“改品牌”的豁免条件。
- LobeHub：**LobeHub Community License**：允许原样商用（包括作为前后端服务）；
  **开发并分发衍生作品需向厂商取得商业许可**；厂商可调整开源协议。正文：
  <https://github.com/lobehub/lobehub/blob/canary/LICENSE>。
- Dify：**modified Apache 2.0**；多租户服务需 Dify 书面授权（一个 tenant = 一个 workspace）；前端不得删改
  LOGO/版权；文末声明交互设计受外观设计专利保护。正文：
  <https://github.com/langgenius/dify/blob/main/LICENSE>。
- Flowise：**分目录许可**（`packages/server/src/enterprise` 与带显式版权声明的文件 → 商业许可；其余 → Apache 2.0）。
  正文：<https://github.com/FlowiseAI/Flowise/blob/main/LICENSE.md>。
- Langfuse：核心 **MIT Expat**，`ee/`、`web/src/ee/`、`worker/src/ee/`、`packages/shared/src/server/ee/` 单列。
  正文：<https://github.com/langfuse/langfuse/blob/main/LICENSE>。
- prompts.chat：**双许可**：`src/`、`prisma/`、`scripts/` 与构建配置是 **MIT**；`prompts.csv`、`PROMPTS.md`
  与用户提交的 prompt 文本是 **CC0 1.0**。正文：<https://github.com/f/prompts.chat/blob/main/LICENSE>。
- 我们仓库：**AGPL-3.0-only**（保留上游 MIT），见 [`README.md`](../README.md)。
  FSF 说明 GPLv3 与 AGPLv3 的代码可以混合组成一个作品（不等于可以互相换许可证，见
  <https://www.fsf.org/news/agplv3-pr>）；但这与“链接进我们的代码”和“两个独立服务走 HTTP”是两种
  不同义务边界；若分发修改版或通过网络提供修改版，必须按 AGPL 提供对应源码并保留声明。**正式决策请法务确认。**

---

## 5. 更好的/补充候选（同一快照）

| 项目 | 许可 / 活跃 | 结论 |
| --- | --- | --- |
| **[SwarmUI](https://github.com/mcmonkeyprojects/SwarmUI)** | MIT；★4.9k；0.9.8-Beta · 2026-02-06；push 12-24 | **最重要的产品参照。** README 明确：“新手会喜欢主 Generate 页……高级用户可用 Comfy Workflow 页拿到不受限的原始图”，且支持图像与视频模型；[README](https://github.com/mcmonkeyprojects/SwarmUI)。底层是 ComfyUI（GPL），不是我们的网关。可作为“简单→高级”双轨设计的模板；如果未来跑 ComfyUI，可把它当独立重度用户 UI。不 fork 进主产品 |
| **[AUTOMATIC1111 WebUI](https://github.com/AUTOMATIC1111/stable-diffusion-webui)** | AGPL-3.0；★165.5k；v1.10.1 · 2025-02-09；push 2026-03-02 | 曾经的图像 WebUI 事实标准，现发布节奏很慢；Open WebUI 里仍只支持生成（不能改图）。**不用于新底座** |
| **[SD WebUI Forge](https://github.com/lllyasviel/stable-diffusion-webui-forge)** | AGPL-3.0；★13.2k；tag `latest` · 2024-02-05；push 2025-07-31 | 优化分支，长期没有正式 release；不用于新底座 |
| **[Cherry Studio](https://github.com/CherryHQ/cherry-studio)** | AGPL-3.0；★54.8k；v2.2.12 · 12-25；push 12-25 | 多模型 AI 工作台/桌面客户端，GitHub 描述包含多模型聊天与工作流；可看 prompt/agent UX，但 AGPL 桌面端不嵌入 Web 门户 |
| **[Hugging Face Chat UI](https://github.com/huggingface/chat-ui)** | Apache-2.0；★11.1k；v0.10.0 · 2026-05-11；push 12-24 | 只做聊天 UI；功能面比 LibreChat 窄，无必要引入 |
| **[Coze Studio](https://github.com/coze-dev/coze-studio)** | Apache-2.0；★21.9k；v0.5.1 · 2026-02-05；push 2026-07-29 | 字节的 Agent 开发平台；2026-07 后无 push，活跃度下滑；不采用 |
| **[prompts.chat](https://github.com/f/prompts.chat)**（原 awesome-chatgpt-prompts） | **MIT 代码 + CC0 prompt 数据**；★181.5k；push 12-24；无 GitHub Release | 本轮最值得用的 prompt 来源：自托管说明写明可“按类别/标签/AI 语义搜索”“一键复制、行内改变量”（[SELF-HOSTING](https://github.com/f/prompts.chat/blob/main/SELF-HOSTING.md)）；**无样图、无生成**。可导入少量 CC0 prompt 做种子，或借它的搜索/变量交互 |
| **[ChatGPT-Shortcut](https://github.com/rockbenben/ChatGPT-Shortcut)** | MIT；★9.1k；push 12-24 | 中文 prompt 库（“别再从头写提示词”）；可以作中文种子来源；其 FAQ 称来自 Awesome ChatGPT Prompts 的内容是 CC0，其他条目的内容许可需要逐条核对 |
| **[Langfuse](https://github.com/langfuse/langfuse)** | MIT Expat + `ee/` 另许；★39.1k；v4.105.0 · 12-24；push 12-25 | prompt 版本管理/评测/观测；不是展示。可借鉴“版本、标签、发布”的语义，但我们的 prompt library 已有 revision，暂时无需引入 |
| **[promptfoo](https://github.com/promptfoo/promptfoo)** | MIT；★28.9k；push 12-25 | prompt 评测/对比；不是 Gallery，本轮不需要 |
| **[Civitai](https://github.com/civitai/civitai)** | Apache-2.0；★7.3k；push 12-24 | 开源的大型图片/模型/prompt 社区（卡片、模型页、样图关联的成熟范本）；但整站技术栈重、UGC 内容授权复杂（各作者/模型单独许可），**只借鉴卡片与模型关联**，不采用 |
| **[open-prompts](https://github.com/sunchuxi/open-prompts)** | Apache-2.0；★0；push 2026-05-22 | 方向最像的微型项目：gallery → 详情 → 预填 Create → 多 provider 生成；0 星、极新、未审计。只作 PoC/交互参考 |
| **[open-prompt-gallery](https://github.com/Joycai/open-prompt-gallery)** | MIT；★0；push 2026-10-05 | 自托管 prompt + 参考图库；0 星、很新。只参考字段和交互，不作依赖 |

---

## 6. Prompt Gallery / 展示层的开源选项

**本轮没有找到成熟的、可直接接入我们网关的“prompt 展示 + 样图/样片 + 复制 + 开始生成”开源应用。**
最接近的分成三类：

1. **Prompt 语料 / 提示词库**：`prompts.chat`（181.5k★，MIT/CC0，可自托管，含分类/标签/语义搜索、
   一键复制与变量）、`ChatGPT-Shortcut`（9.1k★，中文，MIT）。它们只解决“文本 prompt”，没有“样图 + 参数 + 开始创作”。
2. **完整社区**：Civitai（7.3k★，Apache-2.0）是“图片 + 模型 + prompt”的成熟社区，但很重、内容授权不一致，
   不适合嵌进这个项目；可以参考它的卡片结构（作者/模型/参数/转载/下载）。
3. **微型同类**：`open-prompts`、`open-prompt-gallery` 都是 0 星的新仓库，功能方向对，但无社区验证、
   无安全审计、无明显维护信号；只看代码/字段，不作依赖。
4. **Prompt 管理/评测工具**：Langfuse（版本管理）、promptfoo（评测）解决的是“维护与测试 prompt”，
   不是作品展示。

**建议：** 用 `prompts.chat` 的 CC0 prompt + 我们自己的生成结果做种子；工坊表结构、详情页、卡片、
“开始创作”由我们自己的 Vue 3 用户门户实现。参考站的提示词/样图不得直接抓取复制（未发现其许可说明）。
导入任何外部 prompt 时，在 PromptLibraryItem 里保留 `source_id`/`source_name`/`link`/`author` 与 revision；
若外部内容许可不明，宁可不导入。

---

## 7. 推荐的架构（Build thin UI on existing engine）

**决策一览：**

| 方式 | 对象 | 决策 |
| --- | --- | --- |
| Fork | 无 | **不 fork 任何候选**（许可证、重复用户/计费体系、升级成本都不划算） |
| Embed（独立服务/数据，不改上游源码） | ComfyUI（P3 可选，内部 HTTP API）；LibreChat（可选 sidecar，MIT）；prompts.chat（CC0 prompt 数据） | 按需、隔离、可移除；主产品不依赖任何一个 |
| Build thin（我们自己写） | 工坊展示与详情、`/create` 简单流、创意助手抽屉、recipe 工作流 | **主线**；复用现有 prompt library、image tasks、余额与鉴权 |
| Reference only | InvokeAI、SwarmUI、Krita AI Diffusion、Open WebUI、Fooocus、LobeHub、Civitai | 抄交互与信息结构，不复制代码/素材 |
| Reject（至少当前） | Dify、Langflow、Flowise、Open Canvas、SillyTavern、A1111/Forge | 许可/归档/不相关/过重；未来有证据再回头评估 |

### 7.1 分层与组件

```text
用户门户（Vue 3；新增）
  /workshop              工坊卡片墙：搜索 / 图片·视频筛选 / 热门 / 作者
  /workshop/:id          详情：样图轮播 + 完整 prompt + 复制 + 开始创作 + 下载
  /create?from=<item>   极简三步：提示词（已预填）→ 参考图/尺寸（可选）→ 结果
  创意助手抽屉            复用现有 chat 网关 + 只读工具（见 7.4）
            │
            ▼  /api/workshop/*   /api/creative/*（FastAPI，新增，很薄）
  WorkshopService（新）
      ├─ PromptLibraryService（现有；只读引用条目 + revision 快照）
      ├─ Image Tasks（现有；generations / edits / 轮询 / 失败原因）
      ├─ 模型目录 / 模型 profile（现有；image→image、video→/v1/video/generations 待实测）
      ├─ Image Assets / imagebed（现有；存封面与成片，不复制文件进代码库）
      └─ 用户门户鉴权、余额、配额（现有）
            │
            ▼
  gateway（OpenAI 兼容；图像已工作；视频另行验收）

可选、独立部署（不进主代码库）：
  ComfyUI worker（Phase 3，内部 HTTP API）  ← 参考 SwarmUI / InvokeAI
  LibreChat sidecar（仅当需要完整 Agent 能力；MIT）
```

### 7.2 数据模型（最小集）

`workshop_item`（建议放在现有 Application Database 的新仓库中，遵循存储架构）：

- `id`、`title`、`slug?`、`type`（`image` / `video`）、`prompt`、`negative_prompt?`
- `prompt_item_id`、`prompt_source_id`、`prompt_revision`（引用现有 `PromptLibraryItem`；**保存 prompt 文本快照**，
  防止源站删条目后展示失效）
- `model_id`、`params_json`（尺寸、seed、steps、参考图/mask 等；**允许标“参数不全，复现不保证”**）
- `cover_asset_id`、`asset_ids[]`（复用 Image Assets / imagebed；不另建一套对象存储）
- `author_display`、`author_user_id?`、`tags[]`、`license_note`/`credit_url`
- `status`（`draft`/`published`/`hidden`）、`sort_weight`、`created_by`、`created_at`、`published_at`

`workshop_event`（可选）：`item_id`、`event`（copy/start/download）、`user_id`、`ts`——用来算
“复制→开始创作→出图成功”的漏斗；不记录不必要的隐私信息。

接口（建议由后端严格控制，不让用户门户直接访问第三方 prompt 源）：

- 公共读：`GET /api/workshop/items`（分页/搜索/type/tag）、`GET /api/workshop/items/{id}`。
- 管理写：`POST/PUT /api/admin/workshop/items`、发布/下架/排序；从现有 Prompt Library 或上传资产填充。
- 开始创作：沿用现有 `POST /api/image-tasks/generations|edits`，请求里带 `workshop_item_id`（可选）用于归因；
  **不另造生成 API，不另记一份余额**。
- 结果→作品：用户对结果点“发布到工坊”（可选、需审核）；或管理员用后台把结果关联到条目。先管理员策展，
  后开 UGC。

**关键设计点：** 工坊是“展示 + 入口”，不是新的任务执行器。`params_json` 不能省：只给 prompt 无法复现样图，
复现失败会伤害信任；详情页应展示所用模型/参数（至少可展开），并标注“由谁生成、用了什么”。

### 7.3 极简创作（dead-simple）

1. 从作品点 **“开始创作”** → 进入 `/create?from=<id>`（或弹出层），**自动预填 prompt、模型、尺寸、参考图**；
   用户的第一屏只有一个主按钮“生成”。高级参数折叠在“更多设置”。
2. 生成统一走现有异步 Image Task 与轮询（不要改回长连接挂起请求，遵守 ADR 0002）。
3. **图像编辑**：复用 `/api/image-tasks/edits`；上传原图 → 可选 mask/画笔 → prompt。Open WebUI 的
   “mask + markup、多图组合”与 Krita 的“选区→重绘”是 UI 参考；第一版不必做全，先把“选区/蒙版 + 一句指令”跑通。
4. **视频**：只有视频模型端到端实测通过、且工坊条目确实有可播放样片时才显示“开始创作/下载视频”；
   否则先只展示（`type=video` 的条目先隐藏或标“即将开放”）。视频的 `video_second` 计费与轮询时长要单独验。
5. 失败必须可解释（复用现有 image failure 处理），额度不足/模型不可用/内容审核各自有明确文案；
   成功后可直接“再生成一张”“以此图继续编辑”“发布到工坊”。
6. 埋点：`copy_prompt`、`start_create`、`create_task`、`create_success`、`publish`；用于验证一键流是否真的降低门槛。

### 7.4 创意助手（Agent chat）

- **MVP 不引入独立聊天应用。** 复用现有 chat 网关与模型目录，在工坊/详情/创作页做一个抽屉式助手；
  后端是新增的 `CreativeAssistantService`。
- 系统提示：只做创意引导、prompt 改写、检索站内作品/提示词、解释参数；回答引用站内条目链接。
- **工具白名单（服务端）**：`search_prompt_library(query)`（只读）、`get_workshop_item(id)`、
  `get_model_choices()`（只读模型目录）、`get_site_faq()`；v1 不把“自动扣费生图”暴露成模型可自主决策的工具，
  生成由用户点按钮确认。若要 `generate_image`，必须走和普通用户相同的额度/审核与 owner-scope。
- 所有工具调用有 owner 范围、日志、超时与频率限制；提示词注入视作数据。
- 只有当出现“需要完整 agent 平台（MCP、子代理、代码解释器、技能）”的真实需求，才部署 **LibreChat**（MIT）
  作为 sidecar：接 SSO、把余额/模型目录代理进网关；**不要 fork**，其上游升级仍可控。
  Open WebUI（品牌限制）、LobeHub（衍生商用限制）只建议参考，不建议在我们多用户付费产品里改品牌部署。

### 7.5 高级画布 / 工作流（建议分两段）

**Phase 2：先做“配方（recipe）”，不做通用节点画布。**

- recipe = 服务端 JSON DAG：少量受控步骤（prompt → 图像生成 → 图像编辑/局部重绘 → 放大（若上游支持）→ 视频），
  每步绑定 `model_id` 与参数；校验引用、限额、超时、失败回退。
- UI：模板列表 + 表单模式（简单）+ JSON 查看/编辑（重度用户）；先不做自由连线。复用现有任务 API。
- 解决的是“可重复的多步创作 + 分享模板”，而不是让用户去理解节点。

**Phase 3：仅在证据充分时评估 ComfyUI 作为独立引擎。**

- 触发条件（建议）：≥30% 的重度用户明确要求节点级控制（ControlNet/IP-Adapter/自定义采样等），
  且已有 GPU 预算与运维人；否则不做。
- 接入方式：独立容器/GPU worker，内部 HTTP API；用户门户只存 workflow id/参数/资产映射；
  不让公网直接访问 ComfyUI；模板从内部白名单发布；服务端校验 workflow JSON。
- 许可：ComfyUI 核心 GPL-3.0，按 FSF 说明可与 AGPLv3 代码组成结合作品（<https://www.fsf.org/news/agplv3-pr>）；
  如果拷贝/修改其代码或分发修改版，需保留许可证与版权声明并按 AGPL/GPL 提供对应源码；若只作为独立服务调用，
  仍建议法务确认边界。
  **自定义节点**是第三方 Python 包，许可与代码质量都不统一；**模型权重**（各模型卡）另有自己的许可；
  需建立“节点/模型准入清单”，不安装来源不明的节点。
- 可参考 **SwarmUI** 的“Generate 页 + Comfy Workflow 页”双轨（MIT；但 UI 驱动 ComfyUI，不是我们的网关）；
  也可研究 **InvokeAI** 的 Canvas/Workflows/视频（Apache-2.0，自带后端）；不要直接搬代码。

**不建议**把 Dify/Langflow 当作“媒体工作流引擎”：它们擅长文本/RAG/Agent 编排，不管理图像素材与画布，
许可（Dify 多租户限制）与体量都不划算。

---

## 8. 许可、维护与运营风险清单

| 风险 | 事实（证据见上） | 缓解 |
| --- | --- | --- |
| 非 OSI / 附加条款许可 | Open WebUI 品牌条款；LobeHub 衍生作品商用需商业许可；Dify 多租户需授权 + LOGO + 外观专利；Flowise enterprise 目录为商业许可 | 列“禁止 fork/改名”清单；只做独立未修改部署或参考；若真要嵌入，先取得书面商业许可并让法务确认 |
| 归档/停更 | Open Canvas 归档（2026-02-25）；Flowise 归档（2026-08）+ npm/Docker 弃用；Fooocus 最后 release 2024-08；A1111 2025-02；Forge 2024-02；Coze 2026-07 后停更 | 不选为底座；每季度复核 `archived`/`releases/latest`/`pushed_at`；锁定版本，不跟 `latest` |
| 快速迭代/升级风险 | ComfyUI v0.50.0、Dify 1.21.1、Open WebUI 0.14.3 等仍在高频发布 | 只接自己验收过的版本；以 API/模板契约隔离；记录兼容矩阵 |
| Copyleft | 我们 AGPL-3.0-only；ComfyUI/Krita GPL-3.0；SillyTavern/Cherry AGPL | 不把 GPL 代码粘进非 AGPL 部分；分发/网络提供时按 AGPL 履行源码与声明；独立服务更清晰，仍需法务确认 |
| 自定义节点与模型权重 | ComfyUI 自定义节点是第三方代码；模型权重有独立许可；Flowise enterprise、Langfuse `ee/` 都单独许可 | 不审不放行；记录节点/模型来源、版本、许可；默认禁用外部节点 |
| Prompt/内容许可 | prompts.chat 数据 CC0、代码 MIT；ChatGPT-Shortcut 自述部分内容 CC0；Civitai 用户内容逐作者/模型；参考站未给许可 | 只导入 CC0/已确认许可的 prompt；保留 `source_id`/`author`/`link`；不抓取参考站内容；UGC 发布需同意条款 |
| UGC 审核与合规 | 工坊含用户生成图片/视频；参考站目前由管理员收录 | 先“管理员策展”；后续 UGC 走“提交→审核→发布”，敏感内容/版权/投诉通道与审计日志；遵守当地生成式 AI/内容法规（未在本调研验证） |
| 安全 | ComfyUI 自定义节点可执行任意代码；Langflow/Dify 等公网暴露面大；工坊“开始创作”可能被刷额度 | 引擎只在内网；工具/模型白名单；复用既有用户鉴权/配额/限流；AI 工具受 owner 约束；审核日志 |
| 重复造轮子 | Open WebUI/LibreChat 等已有大量聊天/Agent 功能 | 不 fork；MVP 只做薄 UI；若“完整 Agent 平台”需求成立，再用 MIT 的 LibreChat 做 sidecar 并对接 SSO |

---

## 9. 分阶段执行计划（工期为工程师人日预估，不是承诺）

| 阶段 | 目标 | 主要交付 | 验收（可测） | 依赖 |
| --- | --- | --- | --- | --- |
| **P0 · 工坊 MVP**（3–5 人日） | 把“展示→点击→复制/开始”跑通 | `workshop_item` 表 + 公共读 API + 管理端收录/发布；用户门户 `/workshop` 卡片墙、详情、搜索/图片·视频筛选；复制；`开始创作` 预填（路由带 `from`）；埋点；空状态 | 管理员可收录 10 条并发布；未登录不可见；复制成功；点开始带对 prompt/model/尺寸；手机可用；不新建 prompt 数据源 | 现有 Prompt Library/Image Assets；管理端入口 |
| **P1 · 简单创作闭环 + 助手 v1**（5–10 人日） | “开始创作”真的出结果，且可回到工坊 | 用户门户 `/create` 三步流；复用 `image-tasks/generations` 与 `edits`；编辑上传/蒙版；任务轮询与错误提示；结果“再生成/继续编辑/发布到工坊（待审）”；创意助手抽屉（只读工具 + prompt 改写）；漏斗 | 从任一作品卡片到首张结果 ≤3 次点击；成功/失败/欠费/审核拒绝都有明确状态；`copy→start→success` 可统计；助手只读、不能自动扣费；视频仅在实测通过后开放 CTA | P0；用户门户鉴权/余额；**视频验收**（`/v1/video/generations`、时长、计费） |
| **P2 · 高级配方/工作流**（10–15 人日） | 给重度用户可复用的多步创作 | 服务端 recipe 校验/执行器 + 模板库 + 表单/JSON 两种界面；模板分享；步骤限额/超时/失败策略；管理端模板审核；审计 | 一条“文生图→局部重绘→放大”的配方可保存、换模型、二次运行；失败可定位；额度与权限不漏；模板不可执行任意代码 | P1；网关模型能力清单 |
| **P3 · 可选能力门（按证据启动）**（每项 1–3 周） | 只有真实需求才做 | A) ComfyUI 独立 worker（接口/鉴权/模板白名单）；B) LibreChat sidecar（SSO + 余额代理）；C) 评估 InvokeAI 独立专业版 / SwarmUI 作为 ComfyUI 前端 | 通过各自 PoC：性能、许可审查、安全、运维成本；无需求则不做 | 用户调研；GPU 预算；法务确认 |

**建议决策门（gate）：**

- P0→P1：工坊卡片点击→开始创作的转化有数据；先看用户是否真的从“借鉴样图”进入创作。
- P1→P2：出现重复的“多步”操作，或重度用户要求批量/模板/局部替换；不要因为“别人有画布”而做画布。
- P2→P3：≥30% 的重度用户要求节点级控制，且 ComfyUI 的模型生态超过我们网关；否则停在 recipe。
- 是否引入 LibreChat：只有“完整 Agent 平台”成为明确卖点、且有专门人力维护 SSO/升级/安全时。

**明确不做（本轮）：** 不 fork Open WebUI / LobeHub / Dify / Langflow / Flowise / InvokeAI / ComfyUI；
不新建第二个 prompt 数据源；不做“通用节点画布”MVP；不在未验证视频链路时把视频作为主 CTA；
不自动发布用户 UGC；不抓取参考站的 prompt/样图。

---

## 10. 未验证事项（明确边界）

1. **参考站的可执行细节**：当前工坊为空，页面只是模板；“开始创作”的行为、模型、是否扣费、助手工具与权限
   均无法确认。参考站未提供开源许可/仓库；我们只看交互。
2. **视频链路**：仓库已有 `video` 模型类型与 `/v1/video/generations`，计费也有 `video_second`，但本轮未实际
   发起视频任务；是否可用、支持的模型、时长、轮询、费用、存储全部待跑通。图像生成/编辑已有代码路径，也
   建议用真实账号再回归一次。
3. **模板与参数**：未确认现有 Image Task 是否接受 seed/steps/negative prompt 等全量参数；
   `params_json` 里哪些字段可复现要按实际接口核对。复现不保证时，工坊必须明确标注参数不全。
4. **许可证**：本文是工程师阅读 LICENSE 文本的摘要，不是法律意见；是否把“独立部署/HTTP 调用/链接”归为
   衍生作品边界，请法务确认。未逐个审计 ComfyUI 自定义节点、模型权重、prompt 语料的许可。
5. **小型 prompt gallery 项目**：`open-prompts`、`open-prompt-gallery` 只看 GitHub 元数据，未读代码/安全审计；
   星数 0，不能当成熟依赖。
6. **GitHub 数据**：星数、push 时间、release 均为 2026-12-25 UTC 快照；此页面发布后可能已变。本文不是
   安装验证报告，未在本机部署/试用任何候选。

---

## 11. 主要来源（核验 2026-12-25 UTC）

**参考站与本地代码**
- 参考站：<https://yunzhiapi.cn/?page=workshop>
- 仓库 README（Vue 3、AGPL-3.0-only、OpenAI 兼容图像接口）：[`README.md`](../README.md)
- 提示词库架构：[`docs/prompt-library-architecture.md`](./prompt-library-architecture.md)；
  [`api/prompts.py`](../api/prompts.py)；[`contracts/prompts.py`](../contracts/prompts.py)
- 异步 Image Task：[`docs/adr/0002-studio-uses-asynchronous-image-tasks.md`](./adr/0002-studio-uses-asynchronous-image-tasks.md)；
  [`api/image_tasks.py`](../api/image_tasks.py)
- 视频模型/计费字段：[`services/model_profile_service.py`](../services/model_profile_service.py)；
  [`services/user_billing_service.py`](../services/user_billing_service.py)
- 用户门户路由：[`web-vue/src/user/router.ts`](../web-vue/src/user/router.ts)；
  双入口构建：[`web-vue/vite.config.ts`](../web-vue/vite.config.ts)

**候选的事实/许可/发布**
- ComfyUI：<https://api.github.com/repos/Comfy-Org/ComfyUI> · <https://api.github.com/repos/Comfy-Org/ComfyUI/releases/latest> ·
  workflow templates 文档 <https://docs.comfy.org/custom-nodes/workflow_templates>
- Fooocus：<https://api.github.com/repos/lllyasviel/Fooocus> · <https://api.github.com/repos/lllyasviel/Fooocus/releases/latest>
- InvokeAI：<https://api.github.com/repos/invoke-ai/InvokeAI> · <https://api.github.com/repos/invoke-ai/InvokeAI/releases/latest> ·
  <https://invoke.ai/users-guide/image-generation/prompting-guide/>
- Krita AI Diffusion：<https://api.github.com/repos/Acly/krita-ai-diffusion> ·
  <https://api.github.com/repos/Acly/krita-ai-diffusion/releases/latest> ·
  <https://github.com/Acly/krita-ai-diffusion/blob/1a7591f2ebf4ada6bce6556bd7a075b4b9805c27/docs/src/content/docs/basics.mdx>
- Open WebUI：<https://api.github.com/repos/open-webui/open-webui> ·
  <https://api.github.com/repos/open-webui/open-webui/releases/latest> ·
  <https://docs.openwebui.com/features/images/> · <https://github.com/open-webui/open-webui/blob/main/LICENSE>
- LobeHub：<https://api.github.com/repos/lobehub/lobehub> · <https://api.github.com/repos/lobehub/lobehub/releases/latest> ·
  <https://lobehub.com/docs/usage/getting-started/generation> · <https://github.com/lobehub/lobehub/blob/canary/LICENSE>
- LibreChat：<https://api.github.com/repos/LibreChat-AI/LibreChat> ·
  <https://www.librechat.ai/docs/features/image_gen> · <https://www.librechat.ai/docs/features/prompts> ·
  <https://www.librechat.ai/docs/features/agents>
- Open Canvas：<https://api.github.com/repos/langchain-ai/open-canvas>
- Dify：<https://api.github.com/repos/langgenius/dify> · <https://api.github.com/repos/langgenius/dify/releases/latest> ·
  <https://docs.dify.ai/en/home> · <https://github.com/langgenius/dify/blob/main/LICENSE>
- Langflow：<https://api.github.com/repos/langflow-ai/langflow> · <https://api.github.com/repos/langflow-ai/langflow/releases/latest> ·
  <https://www.langflow.org/blog/build-mcp-server-langflow/>
- Flowise：<https://api.github.com/repos/FlowiseAI/Flowise> · <https://api.github.com/repos/FlowiseAI/Flowise/releases/latest> ·
  <https://github.com/FlowiseAI/Flowise/blob/main/LICENSE.md> · <https://flowiseai.com/sunset>
- SillyTavern：<https://api.github.com/repos/SillyTavern/SillyTavern> ·
  <https://api.github.com/repos/SillyTavern/SillyTavern/releases/latest>

**补充候选 / Prompt 来源**
- SwarmUI：<https://api.github.com/repos/mcmonkeyprojects/SwarmUI> · <https://github.com/mcmonkeyprojects/SwarmUI>
- A1111 / Forge / Cherry Studio / HF Chat UI / Coze Studio / Langfuse / promptfoo / Civitai 的 repos 与 release 同前表链接
- prompts.chat：<https://api.github.com/repos/f/prompts.chat> · <https://github.com/f/prompts.chat/blob/main/LICENSE> ·
  <https://github.com/f/prompts.chat/blob/main/SELF-HOSTING.md>
- ChatGPT-Shortcut：<https://api.github.com/repos/rockbenben/ChatGPT-Shortcut>
- open-prompts：<https://api.github.com/repos/sunchuxi/open-prompts>
- open-prompt-gallery：<https://api.github.com/repos/Joycai/open-prompt-gallery>
- Prompt Engineering Guide（MIT，教程非应用）：<https://api.github.com/repos/dair-ai/Prompt-Engineering-Guide>

*（所有 GitHub 数字均为快速变化的快照；要作为决策证据时，请重新运行表中 API 链接并记录日期。）*
