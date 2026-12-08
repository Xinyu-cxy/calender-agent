# 开发计划与阶段记录

> 本文件是项目进度的唯一事实来源：每个阶段完成后更新状态、补充实际交付内容与偏差说明。

## 决策记录

| 日期 | 决策 | 说明 |
|---|---|---|
| 2026-12-05 | 技术栈定为 FastAPI + React/Vite + SQLite + Docker | 用户确认：Python 后端、Docker 部署 |
| 2026-12-05 | LLM 选用通义千问（DashScope OpenAI 兼容接口） | 用户提议 Qwen；qwen-plus 主力 + qwen-vl 视觉，供应商通过 env 可换 |
| 2026-12-05 | 企业微信集成暂缓 | 用户确认跳过；列入 architecture.md「未来扩展」，Agent 设计保持渠道无关 |
| 2026-12-05 | 日历组件手写，不用 FullCalendar | 虚线预览块/Diff 高亮/内嵌确认按钮等 AI 交互高度定制 |
| 2026-12-05 | 不引入 LangChain，手写 Agent 循环 | 逻辑透明可控，利于学习 Agent 机制 |
| 2026-12-05 | 用户首轮反馈调整（迁移 9107e8f54179） | Todo 去掉优先级/分类；Category 去掉 icon、不预置；事件弹窗内联新建分类（名称+颜色）；工具栏移除分类筛选；日程块/月视图 chip 去掉左侧色条 |
| 2026-12-05 | 增加自动模式（用户要求，阶段 4 增量） | ChatRequest.auto_mode=true 时 AI 变更无需手动确认、由系统立即接受；**仍走 PendingChange 通道**（审计+撤销保留）；开关在 Copilot 面板、localStorage 持久化、默认关闭 |
| 2026-12-06 | 阶段 6 范围扩展（用户要求） | 不限于课表：任意日程截图（会议通知/活动海报/聊天截图）都走 analyze_image 通用识别；周课表额外走 propose_series_events 批量导入（后端确定性展开） |

## 每阶段协作方式（固定约定）

1. AI 完成阶段代码 + 测试，本地验证通过；
2. **讲解**：本阶段写了什么、为什么这样设计；
3. **知识补充**：涉及的概念与原理（用户是 Agent 新手，Agent 相关内容重点展开；后端常规内容从简）；
4. **用户本人 commit**（AI 提供建议的提交命令与信息）；
5. **更新 docs**：本文件状态 + architecture.md（如有架构变化）+ README 进度列表。

## 阶段计划

### ✅ 阶段 0：项目骨架（2026-12-05 完成）

- **目标**：可运行的前后端空壳 + 完整架构文档 + 协作规范，为后续阶段打好地基。
- **交付物**：
  - git 仓库初始化（main 分支）、根 .gitignore
  - `backend/`：FastAPI 应用骨架（分层目录 api/schemas/services/models/db/agent 占位）、pydantic-settings 全局配置（含 Qwen 配置项）、`/api/health` 健康检查、pytest 冒烟测试、ruff 配置、Dockerfile、.env.example
  - `frontend/`：Vite + React 19 + TS 脚手架定制（标题/中文化）、`/api` 开发代理、状态页（含后端连通性自检）
  - `docker-compose.yml`（backend 服务 + 数据卷）
  - 文档：README、CLAUDE.md（AI 协作规范）、docs/architecture.md、docs/development-plan.md
- **验收标准**：
  - [x] `pytest` 通过（后端可启动、健康检查可访问）
  - [x] `npm run build` 通过（前端类型检查 + 构建）
  - [x] 浏览器打开 5173 显示「后端连通性自检 ✅」（经 Vite 代理打通前后端）
  - [x] `docker build` 成功（镜像可构建）
- **知识点**：monorepo 分层、ASGI/FastAPI 基础、Vite dev proxy、Docker 层缓存、Agent 全景预览（architecture.md 第 6 节）

### ✅ 阶段 1：数据层与基础 CRUD API（2026-12-05 完成）

- **目标**：完成 Category / Event / Todo 数据建模与 REST API，日历应用的数据地基。
- **交付物**：
  - `db/session.py`：Engine、SessionLocal、Base、get_db 依赖注入、SQLite 外键 PRAGMA、local_now 时间约定
  - `core/exceptions.py`：业务异常（NotFound/BadRequest/Conflict）→ main.py 统一映射 404/400/409
  - `models/`：Category、Event、EventSeries、Todo（含 series_id、user_id 预留、source 来源标记）
  - Alembic 迁移基线（初始迁移 c7a4e346cf9f，render_as_batch 适配 SQLite 改表）
  - `schemas/`：Create/Update/Read 三套契约 + LocalDatetime（自动剥离时区后缀）
  - `services/` + `api/routes/`：三组资源完整 CRUD、时间范围交集查询、分类/状态筛选
  - `scripts/seed.py`：种子数据（5 分类 + 本周 6 日程 + 3 待办），幂等可重跑
  - pytest 22 个用例（含重叠允许、范围交集、外键置空、PATCH 跨字段校验等边界）
- **验收标准**：
  - [x] `/docs` 里能完成日程/待办/分类的增删改查
  - [x] 时间重叠的日程可以正常创建（不拒绝、不报错）
  - [x] 按时间范围查询接口返回正确（交集语义，供日历视图使用）
  - [x] 测试全绿（22 passed），ruff 全绿
- **知识点**：ORM 与迁移的意义、Pydantic 契约模式、REST 资源设计、依赖注入、SQLite 外键陷阱

### ✅ 阶段 2：前端日历核心视图 + Todo 面板（2026-12-05 完成）

- **目标**：可用的手动日程管理界面（AI 功能之前的完整底座）。
- **交付物**：
  - `api/`：types.ts（与后端契约对齐）、client.ts（fetch 封装 + ApiError）、datetime.ts（naive 本地时间统一转换）
  - 日/周视图 TimeGridView（24h 时间轴网格、当前时间红线、点击空白预填新建、自动滚到早 8 点）；月视图 MonthView（chip 摘要 + 跳转日视图）；年视图延后（见偏差记录）
  - ⭐ `layout.ts` 重叠日程并排布局算法（区间分簇 + 贪心分列，纯函数）+ 7 个 vitest 单测
  - EventDialog 新建/编辑弹窗（useState 初值 + key 重挂载初始化，Esc/遮罩关闭，本地+后端双层校验）
  - CalendarToolbar：视图切换、翻页、今天、新建、分类颜色筛选（客户端过滤）
  - TodoPanel：状态过滤（待办/已完成/全部）、回车快速添加、勾选完成、过期 DDL 标红、拖拽源
  - Todo 拖入时间轴 → 预填新建弹窗（标题/分类/预估时长）→ 用户确认写入（不静默创建）
  - Zustand uiStore（视图/日期/弹窗/筛选）+ TanStack Query（服务器状态）+ CSS 变量设计系统
  - 前端 Dockerfile（node 构建 → nginx 多阶段）+ nginx.conf（SPA 回退 + /api 反代 + SSE 预留）+ compose frontend 服务
  - 后端容器启动自动执行 `alembic upgrade head`；前后端 .dockerignore；BASE_REGISTRY 镜像源参数化
- **验收标准**：
  - [x] 三种视图切换流畅，数据来自后端 API（dev 模式联调通过：页面 + 代理 + 种子数据）
  - [x] 创建两个重叠日程，UI 并排分栏不遮挡（布局算法 7 个单测覆盖：部分重叠/链式/包含/相接/跨天）
  - [x] Todo 拖到日历某时段生成日程（drop → 预填弹窗 → 确认写入）
  - [x] `docker compose up -d --build` 一键起全栈（8080 端口验证：前端页面 + /api 反代 + 容器内迁移与种子数据）
  - [x] `npm run build` / `npm run test`(7 passed) / `npm run lint`(0 问题) 全绿
- **知识点**：React 组件拆分、TanStack Query 缓存模型（queryKey 设计/失效）、时间轴布局算法、HTML5 拖拽（dataTransfer）、React 表单初始化范式（初值 vs effect 回填）、Docker 多阶段构建与 .dockerignore

### ✅ 阶段 3：Agent 核心 —— 工具调用循环 + 流式对话 ⭐（2026-12-05 完成）

- **目标**：跑通第一个真正的 Agent：自然语言查询/理解日历，全链路流式。
- **交付物**：
  - `agent/llm.py`：Qwen 客户端封装（openai SDK + DashScope base_url，未配置 Key 时给可操作指引）
  - `agent/tools.py`：只读工具 `query_events` / `query_todos`（JSON Schema 定义 + 注册表分发 + 错误永不抛出、喂回模型自纠错）
  - `agent/loop.py`：Agent 循环（流式解析 tool_calls 碎片 → 执行 → 结果回填 → 直到无工具调用；MAX_TOOL_ROUNDS=8 防失控；同步生成器 + StreamingResponse 线程池）
  - `agent/prompts.py`：系统提示词（静态准则在前 + 动态时间在后，为 prompt 缓存留余地）
  - `models/conversation.py`：Conversation、Message（完整转录含 tool_calls/tool 结果，迁移 b242e0c4c12c）
  - `services/chat.py`：会话/消息持久化 + `to_llm_messages` 转录回放（LLM 的"记忆"=重发历史）
  - `api/routes/chat.py`：`POST /api/chat` SSE 流式接口 + 会话/历史查询接口
  - 前端 Copilot：`sse.ts` 流解析器（纯函数+5 单测）、`history.ts` 转录转渲染（+2 单测）、`CopilotPanel`（逐字渲染、工具状态 chip、localStorage 会话恢复、新对话）
  - 测试：假 LLM 客户端（monkeypatch）驱动完整循环——工具往返/历史回放/未配 Key/LLM 异常 4 条路径，后端 33 个测试全绿
- **验收标准**：
  - [x] 问「明天有什么安排」，Agent 真实调用工具查库并准确回答（**真实 Qwen 联调通过**：query_events→0 条、query_todos→1 条，回答与库中数据一致且正确推算星期）
  - [x] 回复流式逐字出现，工具调用过程有状态提示（SSE 事件：conversation/message_delta/tool_call/done/error）
  - [x] 刷新页面后对话历史还在（localStorage conversation_id + GET messages 转录还原）
  - [x] LLM 挂掉时前端收到友好错误提示（error 事件），日历手动功能不受影响（REST 与 LLM 完全解耦）
- **知识点**：⭐ Function Calling 报文结构、Agent 循环的本质、流式 tool_calls 碎片拼接、系统提示词工程、SSE 协议、上下文=重发历史、假 LLM 测试法

### ✅ 阶段 4：人机协同确认（Human-in-the-loop）⭐（2026-12-05 完成）

- **目标**：AI 写操作全链路：提议 → 预览 → 确认 → 落库 → 撤销。
- **交付物**：
  - `models/pending_change.py`：PendingChange（状态机 pending/accepted/rejected/undone；payload + before_snapshot + applied_entity_id 构成撤销的数据基础；迁移 b1893a72d501）
  - `services/changes.py`：提议（逐条校验、坏条目不连坐）、接受（before_snapshot 落档）、拒绝、撤销（三种 operation 的逆向恢复）、批量接受（**同一事务**，一条失败整批回滚）
  - 写入类工具 `propose_event_changes` / `propose_todo_changes`（只生成预览，校验与手动 API 同源 EventCreate/TodoCreate；execute_tool 增加 context 传会话 id）
  - 系统提示词升级：写入必走 propose、改删必先查 id、绝不声称"已完成"
  - SSE 新增 `changes_proposed` 事件：提议生成后前端立即刷新预览
  - `api/routes/changes.py`：list / accept / reject / accept-all / undo
  - 前端：侧边栏变更卡片（Diff 行 `16:00–17:00 → 16:30–17:30` + 全部接受 + 最近已应用[撤销]）、日历虚线预览块（内嵌 ✓/✗，不参与重叠布局）、待删除日程红虚线标记、format.ts 纯函数（11 个单测）
  - **自动模式**（用户追加）：`ChatRequest.auto_mode`；循环在 propose 后立即接受本批变更（复用 accept_all 同一事务），SSE 发 `changes_applied`，工具结果加 `auto_applied` 标记喂回模型（措辞从"请确认"变"已完成"）；系统提示词注入两种工作模式；前端 Copilot「自动」开关（localStorage 持久化，默认关闭）
- **验收标准**：
  - [x] 「明天下午4点加个1小时的会」→ **真实 Qwen 实测**：propose → changes_proposed → pending 预览 → accept → 事件落库（source=agent）→ undo → 无痕；模型回复明确说"这只是预览，需确认"
  - [x] update 类变更 Diff（entity_snapshot=before / payload=after，卡片与预览块展示；测试覆盖 16:00→16:30 时间平移与撤销恢复）
  - [x] 批量：accept-all 同一事务（混入坏变更整批回滚，有专门测试）；卡片支持逐条接受/拒绝
  - [x] 自动模式：auto_mode=true 时提议直接生效（真实 Qwen 实测：changes_applied、回复"已为你创建日程…可撤销"）、undo 可回滚；不传字段默认确认模式（向后兼容）
  - [x] 后端 47 测试 / 前端 25 测试 / lint 全绿
- **知识点**：⭐ HITL 设计模式（提议与执行分离）、状态机建模、事务边界与原子批量、撤销的快照法、提示词约束+工具能力双保险

### ✅ 阶段 5：澄清追问 + Todo 智能拆解 + 冲突预警（2026-12-05 完成）

- **目标**：让 Agent「不瞎猜」：信息不足会追问，输入杂乱会拆解，时间冲突会提醒。
- **交付物**：
  - `services/conflicts.py`：冲突检测（严格重叠口径，首尾相接不算）+ 替代时段建议（当天 7:00-23:00 窗口内占用区间合并→扫空隙→按距期望时间最近排序，纯算法不靠 LLM 编）
  - `check_time_conflicts` 工具（修改场景可 exclude 自己）；`ask_user` 工具（结构化问题+选项，调用后本轮结束，用户回答走下一条消息）
  - SSE 新增 `ask_user` 事件；前端澄清卡片（选项可点选=直接发送该文本），历史回放可还原问题卡片
  - propose_event_changes 结果自动附带冲突信息 + conflict_hint（模型跳过预检时的兜底，逼它如实转告）
  - 系统提示词 3 条新准则：信息不足必 ask_user（严禁自问自答/猜关键信息）、写入前必查冲突（有冲突给用户选：替代时段/保持重叠/另定）、杂乱文本拆解为动词开头单事待办
  - 测试：冲突算法 7 个单测（相接不算/包含/排除自身/时长放不下/区间合并）+ 工具层 4 个 + SSE ask_user 集成 + 前端历史映射 2 个
- **验收标准**（全部真实 Qwen 实测）：
  - [x] 「帮我安排个会」缺时间 → ask_user 弹出 4 个可点选项（明天上午/下午/下周一/看空闲），没有瞎猜
  - [x] 「下周得把高数第三章复习了，顺便把作业写了，还要去拿个快递」→ 拆成 3 条动词开头待办（含预估耗时 90/60/15 分钟、推断 DDL 并**诚实标注是推断的**）批量预览
  - [x] 在已占用时段加日程 → check_time_conflicts 报 1 冲突 3 替代时段 → ask_user 给出「改到 10:00–11:00 / 12:00–13:00 / 07:00–08:00 / 保持重叠」选项
  - [x] 后端 65 测试 / 前端 27 测试 / lint 全绿
- **知识点**：结构化澄清（工具化提问 vs 纯文本提问）、确定性算法与 LLM 的分工（建议时段靠算法算，不靠模型编）、行为约束的提示词工程

### ✅ 阶段 6：多模态截图导入（课表 + 通用日程截图）（2026-12-06 完成）

- **目标**：任意日程截图 → 结构化日程；课表截图 → 整学期批量导入。
- **交付物**：
  - 图片上传：`Upload` 模型 + `POST/GET /api/uploads`（MIME 白名单、8MB 限制、uuid 重命名防路径穿越；文件存 data/uploads/，Docker 中在数据卷内；迁移 3a3f03b71944 含 messages.image_ids_json）
  - `agent/vision.py`：qwen-vl 结构化提取（image_type=timetable/notice/chat/poster/other + events + term_hint + uncertain），Pydantic 校验输出、容忍 markdown 围栏/前后缀文字；SDK 调用收敛在 llm.call_vision（铁律 4）
  - `analyze_image` 工具：按 image_id 读上传文件 → 视觉提取 → 结构化结果回给主模型
  - `propose_series_events` 工具 + `services/series.py` 展开算法：每周模式 + 学期起止 → **后端确定性展开**（单双周口径：term_start 起第 1 周为单周），整组存为**一条** PendingChange（entity_type='series'）；接受时创建 EventSeries + 全部 Event（同一事务），撤销整组删除；上限 500 节防误填
  - 列表接口对 series 变更实时展开 `preview_events`，前端直接渲染虚线块（**算法只在后端一份**，前端不重算日期）
  - 聊天带图：ChatRequest.image_ids → 用户消息持久化 image_ids_json → 回放时自动附「调用 analyze_image」注记；前端 📎 附件（选图即传、缩略图、随消息发送、气泡内回显）
  - 提示词新增图片处理分支（timetable 需确认学期起止、notice 走冲突检查+提议、uncertain 必须转告）
  - `scripts/make_sample_images.py`：Pillow 生成演示用会议通知/周课表图片（data/samples/）
  - 测试 +18：展开算法（单双周/非法模式/边界）、视觉解析（围栏/散文/垃圾输入）、上传（白名单/空文件/回显）、analyze_image（mock VL）、series 提议→接受→撤销、带图对话全链路（假 LLM 三轮：识图→提议→收尾）
- **验收标准**（真实 qwen-vl + qwen-plus 实测）：
  - [x] 会议通知截图 → 模型自主链 analyze_image → check_time_conflicts → propose，提取「Q4 项目评审会 12-10 14:00-16:00 办公楼301」分毫不差，接受/撤销正常
  - [x] 周课表截图 → 识别 4 门课（含**双周**线性代数）→ propose_series_events 生成 66 节预览（2026-09-07 ~ 2027-01-15）→ 整组接受 66 条全部落库（source=agent、series 归组）→ 整组撤销无痕
  - [x] 后端 80 测试 / 前端 30 测试 / lint 全绿
- **知识点**：视觉 LLM 的结构化提取（图 → 受约束 JSON）、双模型分工（VL 提取 + 文本模型编排）、确定性展开 vs LLM 生成、「一条变更 = 一个批次」的批量确认 UX

### ✅ 阶段 7：DDL 智能学习规划（PDF + 偏好模型）（2026-12-07 完成）

- **目标**：上传作业 PDF + 截止日期 → 自动估算工作量并拆分排期；用户偏好（睡眠/午休/每日上限）对话式设置并被排期遵守。
- **交付物**：
  - `UserPreference` 模型（迁移 2c7f504f3a11）：睡眠窗口、每日/周末学习上限、学习块时长范围、每日固定占用窗口（午休等）、自然语言备注；读时惰性建默认行
  - `services/documents.py`：pypdf 确定性事实提取（页数/字符数/题号启发式计数/头尾摘录，30 页与字符上限防上下文爆炸）；上传白名单扩展 application/pdf
  - `services/planning.py` ⭐：`compute_study_plan` 确定性排期（扣除日程与固定占用 → 扫空隙 → 切块：剩余不足最小块时对半均分避免浪费 → 每日预算封顶 → deadline 硬边界）；容量不足返回 feasible=false 而非硬塞；`scan_free_slots` 空闲扫描；`cut_blocks` 纯函数
  - 5 个新工具：`analyze_document`（PDF→事实+估算引导）、`scan_free_slots`、`get_preferences`、`propose_preferences`（偏好修改同样走 PendingChange 确认+可撤销）、`propose_study_plan`（排期→批量学习块预览，标题自动编号 1/7…7/7）
  - 提示词规则 11/12：估算须说明依据且保守、feasible=false 必须如实告知、长期习惯→提议偏好
  - 附件通道通用化：image_ids 同时承载图片与 PDF，转录注记按 content_type 指路对应工具；前端 📎 支持 PDF（📄 chip）、消息附件回显（服务端解析 attachments 元数据）
  - `scripts/make_sample_pdf.py`：生成演示作业 PDF（2 页 8 题）
  - 测试 +18（后端共 98）：排期算法（睡眠/午休/每日上限/周末上限/均分切块/不可行）、偏好提议→确认→撤销、PDF 解析、学习计划端到端
- **验收标准**（真实 Qwen 实测）：
  - [x] 「晚上10点半后别安排学习，12-2点午休」→ propose_preferences 预览 → 确认后生效（模型还先 get_preferences 对比出"原来是 23:00"）
  - [x] 上传作业 PDF +「12月14日前完成」→ analyze_document（2 页 8 题）→ 模型估算 480 分钟并**说明依据**（每题约 60 分钟保守估计）→ 7 个学习块全部避开已有日程、不碰午休、不晚于 22:30、首日恰好用满 240 分钟上限
  - [x] 批量确认后写入（source=agent）、逐条 undo 全部还原
  - [x] 后端 98 测试 / 前端 31 测试 / lint 全绿
- **知识点**：混合规划（LLM 判断语义量、算法解约束满足）、偏好即约束的建模、feasible=false 的诚实设计、PDF 作为不可信输入的防御
- **事故记录**：E2E 脚本用无 ids 的 accept-all，把用户留在库里的 15 条 pending 变更一并接受了（用户自己提议的数据，保留 accepted 并告知撤销方式；测试产物已全部 undo）。教训：**批量接受接口在自动化脚本里必须显式传 ids**。

### ✅ 阶段 8：进阶特性（动态重排 + 自然语言复盘）（2026-12-08 完成，主线收官）

- **目标**：计划赶不上变化时一键顺延；用自然语言问统计。
- **交付物**：
  - `Event.plan_task` 字段（迁移 a499b0c81fd8）：AI 学习规划批次标记——**重排只认此标记**，课表导入（series）和普通 AI 提议虽同为 source=agent 也绝不会被误顺延
  - `propose_reschedule` 工具 + `changes.propose_reschedule`：按 plan_task 分组重排（每个任务保住自己的 DDL：显式参数 > 从学习块描述解析原 DDL > 目标日+7 天），生成「删旧块+建新块」一批变更，全部接受原子生效；容量不足 feasible=false 不生成
  - `get_statistics` 工具 + `services/statistics.py`：按分类/按天/按来源聚合时长、关键词过滤、每日空闲分钟（与排期同口径遵守偏好）、待办完成情况；超 62 天范围跳过按天明细
  - 提示词规则 13/14：统计数字必须原样引用工具结果严禁心算；重排只动学习块、DDL 沿用原计划
  - 测试 +12（后端共 110）：统计精确值/裁剪/关键词/按天空闲、重排全流程（含撤销复原）、只动 plan_task、DDL 解析优先级、不可行不生成
- **验收标准**（真实 Qwen 实测）：
  - [x] 「上周花了多少时间？」→ get_statistics 报 580 分钟，**与脚本独立算的地面真值完全一致**；「下周哪天最闲」→ 自主链 scan_free_slots 答 12/20（960 分钟，避开已导入课表）
  - [x] 「明天傍晚有事，英语复习顺延」→ 模型先 query_events 定位 3 个学习块 → propose_reschedule 生成 3 删+3 建共 6 条原子变更、DDL 自动沿用 → 接受后旧块消失新块落位 → 9 步 undo 全部复原零残留
  - [x] 后端 110 测试 / 前端 31 测试 / lint 全绿
- **知识点**：重排的建模（批次标记 vs 来源标记）、让 LLM「算数」的正确姿势（工具算、模型说）、原子批量变更
- **已知打磨点**：尾块可能短于 block_min（为精确凑满总时长的设计取舍，如 50+120+10）；未来可做块长再平衡。多任务同时重排时各组新块互不感知（单任务为主流场景，预览确认兜底）。

### ✅ 阶段 9：企业微信渠道——消息驱动 Agent（2026-12-08 真实验收通过：智能机器人长连接）

- **目标**：在企业微信里给自建应用发消息即可驱动**同一个 Agent**（同一套工具循环、同一 PendingChange 铁律），结果推回企业微信；文字指令远程确认/拒绝变更。
- **交付物**：
  - 新增 `app/channels/` 渠道适配层（与 api/ 同级：可调 agent/ 与 services/，禁止被反向依赖）——兑现架构预留的「channels 适配层」
  - `channels/wecom_crypto.py`：企微官方加密方案（SHA1 验签 + AES-256-CBC + receiveid 校验 + XML 信封解析），纯函数无 I/O 可独立单测
  - `channels/wecom.py`：消息编排——MsgId 去重（企微 5 秒超时重推）、成员白名单、整句精确匹配指令（确认/拒绝/新对话/帮助）、channel_key 会话绑定、消费 agent_stream 把流式事件合并为单条回复（ask_user 转编号选项、changes_proposed 转确认提示）、主动 message/send（access_token 缓存、长回复 ≤600 字分段封顶 4 段）
  - `api/routes/wecom.py`：GET 回调 URL 验证 + POST 消息接收——验签解密后**立即回 200 空串**，处理放 BackgroundTasks（Starlette 线程池，与同步 Agent 循环匹配）
  - `Conversation.channel_key`（迁移 97dcc32df500）：外部渠道会话绑定，唯一索引，网页会话为 NULL；「新对话」指令解绑、旧会话保留
  - 配置：`WECOM_CORP_ID/AGENT_ID/SECRET/TOKEN/ENCODING_AES_KEY/ALLOW_USERS`（回调三项任一缺失 = 渠道未启用，路由 404）；.env.example 已补填写指引
  - 测试 +33（后端共 146）：加解密回环/篡改/串企业/签名规则钉死、URL 验证、假 LLM 全链路、去重、白名单、确认/拒绝/新对话/帮助、非指令句不误判、回复拼装与分段纯函数
- **验收标准**：
  - [x] pytest 159 全绿 + ruff 全过（离线，绝不调 LLM 与企微 API）
  - [x] 真实验收（2026-12-08，智能机器人长连接渠道）：企微单聊发消息 → 「思考中…」流式气泡 → 最终答复，指令/确认链路与网页端同源；自建应用回调渠道同日完成 URL 验证（GET 200），但推送被「回调域名 ICP 备案主体须与企业一致」审核拦截，作为有备案域名后的备选保留
- **知识点**：渠道适配器模式（多入口单 Agent）、企微回调加密方案与 5 秒时限、流式事件到纯文本交互的降级
- **已知边界（v1）**：仅文字消息（图片/PDF 走网页端）；确认是文字指令非卡片；无定时推送（早报/DDL 提醒在候选方向）；单用户假设（user_id=1）
- **v2 增补（2026-12-08 同日晚）智能机器人长连接渠道**：真实配置时发现自建应用「接收消息 URL」要求**回调域名 ICP 备案主体与企业主体一致**（用户无备案域名，隧道域名过审不了，验证 200 后推送被域名审核作废）。改走智能机器人 API 模式 **WebSocket 长连接**（官方明确不受企业域名/IP 限制，无需公网地址与加解密）：新增 `channels/wecom_bot.py`（wss://openws.work.weixin.qq.com + aibot_subscribe 订阅 + aibot_msg_callback 收 + aibot_respond_msg 流式帧回复「思考中…」→最终内容 finish=true + 30s ping 心跳 + 指数退避重连，随 FastAPI lifespan 起停）；编排抽为渠道无关的 `wecom.dispatch_text`（XML 渠道与 bot 渠道共用指令/Agent/PendingChange）；配置 `WECOM_BOT_ID/WECOM_BOT_SECRET`。约束：每机器人仅一条长连接（同时只跑一个后端实例）。测试 +9（后端共 159）：帧解析/构造、流式帧顺序、非文本提示、吞掉回复收尾、bot 渠道会话绑定。待真实验收（创建 API 模式机器人取凭证）。当晚真实验收通过后追加：⑤ 企微渠道默认**自动模式**（`wecom_auto_mode`，用户指定）——dispatch 将 auto_mode 传入 Agent 轮次，提议自动生效（仍走 PendingChange、网页端可撤销），帮助文案随模式自适应；测试 +2（后端共 161）。⑥ bot 渠道多模态：image/mixed/file(PDF) 帧 → url+每链接独立 aeskey 下载解密（官方媒体方案 AES-256-CBC、IV=钥前 16 字节）→ 魔数嗅探 → uploads 同一白名单入库 → image_ids 透传 Agent（与网页端 analyze_image/analyze_document 同链路）；语音/视频不支持；测试 +7（后端共 168）

### 🏁 主线完成后的候选方向（按需启动，无固定顺序）

- 前端体验迭代：用户已提出会有后续 UI 反馈；候选还有年视图（热力概览）、聊天 Markdown 渲染、暗色主题、日程拖拽改时间
- 主动推送：每日日程简报、DDL 临近且进度落后提醒（需后台定时任务，APScheduler/celery）
- 企业微信渠道深化：阶段 9 已实现 v1（文字对话 + 指令确认）；语音消息、确认卡片（模板卡片消息）、定时推送（早报/DDL 提醒）仍是候选
- 多用户与登录鉴权（表结构已预留 user_id）
- 生产化：PostgreSQL 迁移、部署到云服务器、LLM 成本监控

### 📦 附录：企业微信集成（暂缓 → 2026-12-08 阶段 9 已实现 v1）

原计划内容：扫码绑定、消息回调（文字/语音增删改查）、确认卡片、上下文感知推荐（Next Best Action）、每日 8:00 简报推送、DDL 落后提醒。
**v1 已实现**：文字消息回调（官方加密方案验签解密）→ 同一个 Agent 循环 → 主动推送回复；「确认/拒绝/新对话/帮助」文字指令；PendingChange 确认流程不降级（确认指令 = 显式 ids 批量接受）。
**未做（候选）**：扫码绑定（单用户场景无必要）、语音消息、确认卡片、定时推送、NBA 推荐。
部署前提：管理后台自建应用凭证（CorpID/AgentId/Secret/Token/EncodingAESKey）+ 公网可达回调 URL（本地开发用 ngrok/cpolar 等内网穿透，见 CLAUDE.md 企微渠道约定）。

## 偏差记录

> 实施过程中与原计划的偏差（范围调整、技术改道）记录在这里，注明日期与原因。

- 2026-12-05（阶段 2）**年视图延后**：日/周/月已覆盖核心场景，年视图（热力概览）优先级低，待主线功能完成后按需补充。
- 2026-12-05（阶段 2）**月视图跨天日程简化**：多天日程仅在开始日显示 chip；Todo 拖拽目标仅日/周时间轴（月视图无时间轴语义）。
- 2026-12-05（阶段 2）**Docker 基础镜像走国内加速**：本机 Docker 首选加速器 xuanyuan.me 已停止免费服务（403），基础镜像源参数化为 `BASE_REGISTRY` 构建参数，compose 默认 `docker.1ms.run/library`；国际网络改回 `docker.io/library` 即可，Dockerfile 本身保持标准。
- 2026-12-05（阶段 2）**容器启动自动迁移**：原计划手动执行 `alembic upgrade head`，改为容器 CMD 内置「先迁移后启动」，避免全新部署忘跑迁移导致 no such table。
- 2026-12-05（阶段 2 反馈）**分类筛选 UI 暂时移除**：原需求「支持按分类筛选视图」，用户反馈分类不在顶部展示；筛选入口待用户明确期望的位置/形式后再实现（后端 category_id 查询参数保留可用）。
- 2026-12-08（阶段 8 后·用户反馈）**前端整体重构为 Liquid Glass 风格**：① 全站磨砂玻璃视觉（渐变环境底 + backdrop-filter 面板 + 大圆角柔影）；② chat 窗改为全高、左缘可拖宽（300-720px，持久化）、可整体隐藏（右缘竖排浮标唤回）；③ 工具栏（新建日程/日期选择器/翻页）留在日历区；④ 变更确认卡片移入 chat 窗输入框上方，「最近已应用」只保留最近 1 条；⑤ 去掉 🤖 图标；⑥「自动」开关从琥珀色改为主题色浅染。另修复：backend/data/（上传文件/示例）全面移出版本控制。
- 2026-12-08（第二轮 UI 反馈）**Liquid Glass v2 + 布局再调整**（对齐 Apple「Adopting Liquid Glass」规范：玻璃只用于控制层、内容层近实底保可读、顶缘 1px 镜面高光、同心圆角、胶囊控件、避免玻璃叠玻璃、按压缩放反馈）：① 日历与工具栏**合为一体**玻璃卡片（工具栏=卡片头部条）；② Todo 移回 chat 面板**上方固定 1/3 高**、列表内部滚动（撤销浮层方案与工具栏开关）；③ 月视图改**多月页垂直堆叠 + scroll-snap 无缝自然滚动**（窗口=锚点月前6后18共25页，IntersectionObserver 吸附检测回写 currentDate，外部导航出窗时重建窗口瞬时对齐），**恢复左右箭头**做标准月精确跳动；④ chat 空状态问候语改「我该如何让你的一天井井有条？」居中、加大加深；⑤ 去掉输入框 placeholder；⑥ Todo 快速添加**新增截止时间**（datetime-local，可选可清除）；⑦ 环境渐变加饱和让玻璃有折射内容。
- 2026-12-08（第三轮 UI 反馈）**右侧双卡片 + 零渐变**：① 右列改为与左卡片同高的**两张独立玻璃卡**（待办卡固定 1/3 + 对话卡 2/3，共用 .glass-card 基类）；② 侧板收展改 **Apple 式圆形玻璃气泡**（展开时悬浮右列左缘，收起时固定屏幕右缘，参照用户提供的 Apple Liquid Glass 侧板截图）；③ 待办筛选条与日/周/月切换**同规格**（复用 .view-switch）；④ 新建待办改为与「+ 新建日程」**同款主按钮**（点击展开内联表单：标题+截止时间+添加/取消）；⑤ **全站移除一切渐变**：背景改纯色 #eceef3，主按钮/今天标记/用户气泡/接受按钮全部纯色。
- 2026-12-08（第四轮 UI 反馈 + 分类授权）：① 待办筛选去「全部」；待办卡无标题，「+ 新建待办」主按钮与筛选条同行、头部加发丝横线（与左工具栏同构）；② 输入条改 Gemini 式圆角容器：[+] 附件、自动增高文本、圆形发送 ↑，两钮同高；③ 全站按钮统一高度 `--ctrl-h: 32px`（btn 全系/auto/view-switch/date-input/ask-option/cat-option）；④ 「最近更改」行 = **最近一次对话**的变更聚合计数（「新建 2 日程，删除 1 待办」，不写标题），灰色圆形撤销钮与发送同形同尺寸，去绿底去 ✓ 前缀；⑤ **Agent 获得分类权限**：`query_categories` + `propose_category_changes`（create/update 均走 PendingChange 确认可撤销，真实验收通过）；⑥ 修复测试抓到的 undo_change 函数体被插入截断 bug。
- 2026-12-08（第五轮 UI 反馈·细节定版）：① 删除待办卡头部下方重复的旧「新建待办」按钮（新建入口仅头部一处）；② 输入条附件加号移到文本**左侧**；③ 发送箭头改粗描边 SVG（更饱满）；④ 待办筛选条左对齐，与「+ 新建待办」间距 = 工具栏「新建日程→日/周/月」间距（6px）；⑤ 拖拽把手去掉中间灰色指示条（被误认为滚动条），仅 hover 变色提示；⑥ 「自动」开关去方框，改纯文字 + iOS 式滑动轨道（checkbox appearance:none 化身）；⑦ 「暂无待办」与 chat 问候语同字体（1.15rem/600/深色）垂直居中；⑧ 工具栏日期标题不加重、与「今天」同字号；⑨ chat 头部改**礼宾铃 SVG 图标**（替代文字标题）；⑩ 日程块地点前分隔符改 `@`。
- 2026-12-08（第六轮 UI 反馈·微调定版）：① 待办卡头部行 padding 与左工具栏完全一致（10px 16px + 同发丝线），视觉对齐；② chat 头部改「助手」文字标题 + **自动开关移到左侧**（与标题同组），新对话留右侧；③ 提示词新增规则 16：Agent 生成的日程/待办标题用简洁纯文本（不加冒号/括号/前缀装饰）；学习块系统编号后缀同步由「（i/n）」改为「 i/n」，_BLOCK_SUFFIX_RE 随之更新。
- 2026-12-08（第七轮 UI 反馈·字号与符号定版）：① 全站按钮字号统一——「新对话」由 mini 规格改为与「今天」同规格（.btn 默认尺寸），.btn--mini 字号对齐 0.84rem（仅变更卡/待办表单次级按钮沿用）；② 「自动」文字字号与「助手」标题一致（0.92rem/600），iOS 滑动开关移到「自动」文字**右侧**；③ Agent 生成标题符号最少化：提示词规则 16 扩充（禁星号/间隔号等装饰符号）；学习块编号曾试改「第i共n块」纯汉字形式，用户对比后定版**保留斜杠「 i/n」**（_BLOCK_SUFFIX_RE 维持 r"\s*\d+/\d+$"）。
- 2026-12-08（第八轮 UI 反馈·待办新建弹窗化）：① 「新建待办」由头部下方内联表单改为**弹窗**（新增 TodoDialog，与「新建日程」EventDialog 同构：uiStore.todoDialog 状态 + useState 初值/key 重挂载 + Esc/点遮罩关闭，复用 .dialog 样式族，字段=标题+可选截止时间）；② 修复两钮错位——原 .todo-panel 自带 padding(12px 14px) 叠加在 .todo-head 之外，致「新建待办」比「新建日程」低 12px、右 2px；现面板 padding 移入 .todo-list，头部贴卡片边缘与工具栏完全同构，两钮同一水平线；③ 截止时间空值提示固定为「yyyy/mm/dd --:--」——datetime-local 的原生占位段跟随浏览器语言且 placeholder 属性无效，用 .dt-hint 覆盖层 + 透明字色隐藏原生段实现（聚焦/有值即恢复）。
- 2026-12-08（课表导入真实使用反馈）**单日停课当轮排除**：用户用校历+课表两张图导入整学期（284 节），模型已从校历识别出「5月14日运动会停课」，但展开算法无排除入口，只能提示用户「事后手动删」——违反「在本轮对话中解决」的预期。修复：`expand_patterns` 增加 `exclude_dates` 参数（模型语义判断日期、算法确定性跳过，符合混合规划铁律）；`SeriesProposePayload.exclude_dates`（list[date]，随 payload 持久化，提议试算/预览/接受三处口径一致）；propose_series_events schema 增加该参数；提示词规则 8 明确「识别出单日停课/放假必须当轮放进 exclude_dates，严禁让用户事后手动删；已写入的课表用 delete 提议删当天」。测试 +3（后端共 149）：纯函数排除、payload 往返端到端、非法日期校验。
- 2026-12-05（阶段 4·用户实测发现 bug）**LLM 输出 category_id=0 导致 accept 炸外键**：Qwen 把「无分类」写成 `category_id: 0`；`EventCreate` 的 `int | None` 视 0 为合法、propose 层又漏了分类存在性检查（手动 API 有，违反同源校验铁律），accept 时 INSERT 触发 FK 约束——REST 路径裸 500，自动模式的错误信息还被 `getattr(exc, "detail")` 吞成 `[]`（SQLAlchemy 的 `.detail` 是 list 不是 str）。修复（纵深防御五层）：① propose 层把 0/""/"0" 归一化为 null 并补分类存在性检查、update 分支补 EventUpdate/TodoUpdate 同源校验；② accept 层重验分类存在与合并时间（防提议后漂移），失败转 400；③ schema 的 category_id/series_id 加 `ge=1`（手动 API 传 0 → 422）；④ `_exc_detail` 只认非空字符串、否则回退「类型: 消息」并截断；⑤ main.py 兜底 IntegrityError → 409。另强化工具描述与提示词（id 禁止用 0 占位）。新增 5 个回归测试（后端共 52 个）。
