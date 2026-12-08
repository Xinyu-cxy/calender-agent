# 系统架构设计

> 本文档随阶段推进持续修订。当前对应进度：**阶段 8 完成，0-8 主线全部交付**（动态重排 + 统计复盘经真实 Qwen 验收）。后续候选方向见 development-plan.md。
> 面向读者的双重目标：① 作为开发的架构契约；② 作为 Agent 开发的学习材料（重点章节是第 6 节）。

## 1. 系统总览

```
┌──────────────────────────── 浏览器 ────────────────────────────┐
│  React SPA（Vite 构建）                                         │
│  ┌────────────────────────┐   ┌─────────────────────────────┐  │
│  │ 日历 / Todo 主区域        │   │ AI Copilot 侧边栏            │  │
│  │ (日/周/月/年视图, 预览块)  │   │ (流式对话, 澄清表单, 确认按钮) │  │
│  └────────────────────────┘   └─────────────────────────────┘  │
└────────────────────────────┬───────────────────────────────────┘
                             │ HTTP REST (JSON) + SSE (流式对话)
                             │ 开发: Vite proxy；生产: Nginx 反代（同源 /api）
┌────────────────────────────▼───────────────────────────────────┐
│  FastAPI 后端                                                   │
│                                                                 │
│  ┌──────────┐      ┌──────────────┐      ┌───────────────────┐ │
│  │ api/ 路由 │ ───→ │ services/    │ ←─── │ agent/            │ │
│  │ (人操作)  │      │ 业务逻辑(共用) │      │ LLM+工具+循环(AI)  │ │
│  └──────────┘      └──────┬───────┘      └─────────┬─────────┘ │
│                           │                        │ HTTPS      │
│                    ┌──────▼───────┐                ▼            │
│                    │ models/ ORM  │      通义千问 DashScope       │
│                    └──────┬───────┘      (OpenAI 兼容接口)        │
└───────────────────────────┼─────────────────────────────────────┘
                     SQLAlchemy
                     ┌──────▼───────┐
                     │ SQLite 文件   │ （生产可换 PostgreSQL，只改连接串）
                     └──────────────┘
```

三个关键角色分工：

- **前端 SPA**：所有用户交互。日历上同时渲染「已确认日程（实线）」和「AI 提议的待确认变更（虚线预览块）」。
- **后端 FastAPI**：数据与业务规则的**唯一**入口。人（通过 REST API）和 AI（通过 Agent 工具）最终都调用同一套 service 层——保证 AI 做的事和人做的事遵守同样规则。
- **通义千问 LLM**：Agent 的「大脑」，只负责理解与决策，**不直接触碰数据库**。它想改数据时只能「提议」（生成待确认变更），由用户点头后后端才执行。

## 2. 技术选型与理由

| 层 | 选择 | 理由 |
|---|---|---|
| 前端框架 | React 19 + TypeScript + Vite 8 | 生态最成熟；TS 保证跨阶段重构安全；Vite 开发体验快 |
| 日历组件 | **手写**（不用 FullCalendar 等现成库） | 核心差异化交互（虚线预览块内嵌确认按钮、Diff 高亮、Todo 拖入时间轴）高度定制，自己写时间轴网格控制力最强，代码量可控 |
| 前端状态 | TanStack Query（服务器状态）+ Zustand（UI 状态），阶段 2 引入 | 职责分离：Query 管数据缓存/失效/重试，Zustand 管「当前视图、选中日期」这类纯 UI 状态 |
| 后端框架 | FastAPI | 原生异步（SSE 流式必需）、Pydantic 自动校验、自动生成 OpenAPI 文档（/docs） |
| ORM | SQLAlchemy 2.0 | Python 事实标准；声明式模型 + 完整类型提示 |
| 数据库 | SQLite →（可选）PostgreSQL | 开发期零配置单文件；因走 SQLAlchemy，切换只需改 `DATABASE_URL` |
| LLM | qwen-plus（主力）/ qwen-vl-plus（视觉） | 国内直连、中文强、成本低；Function Calling、流式、视觉能力齐全 |
| LLM SDK | `openai` Python 官方包 | DashScope 提供 OpenAI 兼容接口，直接复用成熟 SDK，不引入 LangChain（见下） |
| 部署 | Docker Compose | 一条命令起全栈；SQLite 数据用 named volume 持久化 |
| 测试 | pytest + FastAPI TestClient | 进程内测试 HTTP 层，快且稳定 |

**为什么不用 LangChain / 类似框架？** 本项目的 Agent 循环（工具调用 → 执行 → 回填 → 再决策）用 OpenAI SDK 手写约 100 行，逻辑完全透明可控。框架会隐藏我们最需要理解和定制的部分（尤其是人机协同的暂停/确认点），对学习型项目得不偿失。

## 3. 后端分层架构

```
backend/
├── pyproject.toml          # 依赖与工具配置（ruff/pytest）
├── .env.example            # 环境变量模板（真实 .env 被 git 忽略）
├── Dockerfile
├── data/                   # SQLite 数据文件目录（*.db 被 git 忽略）
├── app/
│   ├── main.py             # FastAPI 入口：创建 app、挂中间件、注册路由
│   ├── core/config.py      # 全局配置（pydantic-settings，env 驱动）
│   ├── api/                # 路由层：参数校验 + 调 service + 组装响应
│   │   └── routes/         #   events.py / todos.py / chat.py（SSE）...
│   ├── schemas/            # Pydantic 契约：XxxCreate / XxxUpdate / XxxRead
│   ├── services/           # 业务逻辑：排期、空闲扫描、冲突检测、统计...
│   ├── models/             # SQLAlchemy ORM 表模型
│   ├── db/                 # Engine / SessionLocal / Base
│   ├── channels/           # 渠道适配层（阶段 9 起）：外部消息渠道 ↔ Agent 循环
│   │   ├── wecom_crypto.py #   企微回调验签 + AES-256-CBC 加解密（纯函数）
│   │   └── wecom.py        #   消息编排：去重/指令/驱动 agent_stream/主动推送
│   └── agent/              # ⭐ Agent 层（阶段 3 起）
│       ├── llm.py          #   唯一与 LLM 供应商耦合的文件
│       ├── tools.py        #   工具定义与注册表
│       ├── loop.py         #   Agent 循环驱动器
│       └── prompts.py      #   系统提示词
└── tests/
```

**三条铁律**（AI 助手与人类开发者共同遵守，见根目录 CLAUDE.md）：

1. 依赖方向单向：`api → services → models/db`，禁止反向；路由层不写业务逻辑。
2. `agent/tools.py` 里的工具实现只调用 `services`，不直接操作 ORM——**AI 与人工共用同一套业务规则**。
3. `channels/`（阶段 9 起）与 `api/` 同级，是**入口适配层**：可调用 `agent/` 与 `services/`（复用同一 Agent 循环与业务规则），但 agent/services 绝不可反向依赖 channels——保证 Agent 核心渠道无关，加新渠道只加适配层。

## 4. 前端结构（阶段 2 已落地）

```
frontend/src/
├── api/
│   ├── types.ts        # 与后端 schemas 对齐的 TS 类型（手动同步，后续可 openapi 生成）
│   ├── client.ts       # fetch 封装：统一 JSON/错误处理（ApiError 带 status + detail）
│   └── datetime.ts     # naive 本地时间 <-> API 格式 / datetime-local 控件格式互转
├── features/
│   ├── calendar/
│   │   ├── layout.ts           # ⭐ 重叠日程并排布局算法（纯函数，配 layout.test.ts）
│   │   ├── hooks.ts            # TanStack Query：events/categories 查询与变更
│   │   ├── CalendarToolbar.tsx # 视图切换 / 翻页 / 今天 / 新建 / 分类筛选
│   │   ├── TimeGridView.tsx    # 日/周时间轴网格（点击空白建日程、Todo 拖放、当前时间红线）
│   │   ├── MonthView.tsx       # 月网格（chip 摘要，点击格子进日视图）
│   │   ├── EventBlock.tsx      # 日程块（阶段 4 在此扩展 AI 预览态：虚线 + 确认按钮）
│   │   ├── CategoryPicker.tsx  # 分类下拉：色点+名称，支持内联新建分类（名称+选色）
│   │   └── EventDialog.tsx     # 新建/编辑弹窗（useState 初值 + key 重挂载初始化）
│   ├── todo/
│   │   ├── hooks.ts
│   │   └── TodoPanel.tsx       # 待办列表 + 快速添加 + 拖拽源（dataTransfer 携带转化数据）
│   └── copilot/
│       └── CopilotPlaceholder.tsx  # 阶段 3 替换为流式对话界面
├── store/uiStore.ts    # Zustand：视图/当前日期/弹窗（纯 UI 状态）
├── App.tsx             # 布局壳：日历区(工具栏+视图+Todo玻璃浮层) + 全高 chat 窗(可拖宽/隐藏)
└── main.tsx            # 入口：QueryClientProvider
```

**状态管理分工**（重要约定）：服务器数据（日程/待办/分类）**只**存在于 TanStack Query 缓存，变更后按 queryKey 前缀失效、所有视图自动刷新；纯 UI 状态（当前视图、选中日期、弹窗）**只**进 Zustand。两者不越界、不重复存储。

**视觉与布局（2026-12-08 用户定版，Apple「Adopting Liquid Glass」规范）**：玻璃材质只用于控制层（一体式日历卡片、chat 面板、工具栏条、浮层控件），内容层（网格、日程块、消息文本）保持近实底高可读；玻璃表面 = 半透明 + backdrop blur/saturate + 顶缘镜面高光（inset white）+ 柔影；控件胶囊形、同心圆角、按压缩放。布局：左「日历一体卡片（工具栏头部 + 视图内容）」+ 右「全高玻璃面板（Todo 固定 1/3 + AI 对话 2/3）」；chat 面板左缘拖宽（300-720px）、可隐藏为右缘浮标，均持久化 localStorage；月视图为**多月页垂直堆叠 + scroll-snap 无缝滚动**（IntersectionObserver 吸附回写 currentDate，工具栏箭头做标准月精确跳动）；变更确认卡片位于 chat 输入框上方（已应用仅留最近 1 条）。

## 5. 数据模型（阶段 1 已落地，字段级）

```mermaid
erDiagram
    Category ||--o{ Event : "分类"
    EventSeries ||--o{ Event : "重复日程批次"
    Conversation ||--o{ Message : "包含"
    Conversation ||--o{ PendingChange : "产生"
    Message ||--o{ PendingChange : "触发变更"
    PendingChange }o--o| Event : "作用于"
    PendingChange }o--o| Todo : "作用于"
```

| 实体 | 关键字段 | 状态 |
|---|---|---|
| Category | name（同用户唯一）、color（#RRGGBB）——用户自建，不预置、无图标 | ✅ 阶段 1 |
| Event | title、start_at、end_at（CHECK: end>start）、description、location、category_id、series_id、source(manual/agent)、plan_task（AI 学习规划批次标记，动态重排只认它） | ✅ 阶段 1 |
| EventSeries | name、description —— 一批重复日程（如整学期课表），支持整组撤销 | ✅ 阶段 1 |
| Todo | title、due_at、status(pending/done)、estimate_minutes、source —— 按用户反馈不设优先级/分类 | ✅ 阶段 1 |
| Conversation / Message | Agent 对话历史（即 LLM 的「记忆」），完整转录含工具调用与结果；user 消息可带 image_ids_json；Conversation.channel_key 绑定外部渠道会话（唯一索引，如 "wecom:zhangsan"，网页会话为 NULL） | ✅ 阶段 3/6/9 |
| Upload | 上传文件元数据（图片/PDF，MIME 白名单、uuid 重命名；文件本体存 data/uploads/，Docker 中位于数据卷） | ✅ 阶段 6/7 |
| UserPreference | 学习偏好与精力模型：睡眠窗口、每日/周末学习上限、学习块时长范围、每日固定占用（午休等）；排期算法的约束来源，修改走 PendingChange | ✅ 阶段 7 |
| PendingChange | ⭐ 待确认的 AI 变更（人机协同核心）；conversation_id 记录来源会话，source_message_id 记录触发变更的用户消息 | 阶段 4 |
| UserPreference | 用户偏好与精力模型（午休/睡眠/周末上限…） | 阶段 7 |

所有业务表统一带：`id`（自增主键）、`user_id`（预留多用户，当前恒为 1，有索引）、`created_at` / `updated_at`。

六个关键建模决策：

1. **允许日程重叠**：数据库不加时间唯一约束。「冲突」只是提醒信息（阶段 5 的冲突预警），不是错误；重叠日程的并排展示由前端布局算法解决（阶段 2）。
2. **重复日程「实例物化」**：整学期课表不存 RRULE 规则，而是每节课生成一条具体 Event，用 `series_id` 归组（外键 `ondelete=SET NULL`，删系列不删日程）。理由：查询简单（按时间范围直接查）、批量撤销容易（按 series_id 整组删）、避免规则展开的边界复杂度（调课/节假日）。代价是数据量略大，学期级别（数百条）完全无压力。
3. **预留 user_id**：所有业务表带 `user_id` 字段（当前固定为 1）。单用户阶段不做登录鉴权，但避免未来接企微多用户时全表迁移。
4. **时间统一为 naive 本地「墙上时间」**：全项目不存时区信息（`db/session.py` 的 `local_now()`）；API 收到带时区后缀的输入自动剥离（`schemas/common.py` 的 `LocalDatetime`）。理由：单用户本地应用，日程语义就是「墙上时钟几点到几点」；aware/naive 混存是 Python 日期时间的经典事故源。未来若做多时区同步（如企微），在边界处转换。
5. **SQLite 外键必须显式开启**：SQLite 默认不执行外键约束（历史兼容包袱），必须在每个连接上执行 `PRAGMA foreign_keys=ON`，否则 `ondelete=SET NULL` 静默失效。已在 `db/session.py` 和测试夹具中统一处理。
6. **枚举用字符串而非数据库 ENUM**：status/source 存普通字符串，合法值由 Pydantic `Literal` 在 API 边界校验。理由：SQLite 无原生枚举；加新取值无需数据库迁移；对 Agent 友好（LLM 生成的就是字符串）。
7. **分类由用户自建，不预置**（2026-12-05 用户反馈，迁移 9107e8f54179）：种子数据不创建分类；用户在事件弹窗内通过 CategoryPicker 内联新建（名称 + 颜色，无图标字段）；Todo 精简为「标题 + DDL + 状态 + 预估耗时」，不设优先级与分类。

## 6. Agent 架构 ⭐（核心章节；阶段 3-4 已实现：只读查询 + 写入预览确认，均经真实 Qwen 联调）

### 6.1 什么是 Agent（30 秒版本）

**Agent = 会用工具的 LLM + 让它反复用工具的循环。**

普通 LLM 调用是一问一答：给文本、还文本。而开启「Function Calling（工具调用）」后，模型除了返回文本，还可以返回一个**结构化的请求**：「我想调用工具 `query_events`，参数是 `{date: 明天}`」。我们的后端执行这个工具，把结果作为一条新消息喂回给模型；模型再决定下一步——继续调工具，还是给出最终回答。这个「模型 → 工具 → 模型 → …」的循环就是 **Agent 循环**，它让 LLM 从「只会说」变成「能查、能算、能（在受控前提下）改」。

```
用户："看看我下午有什么安排，4点帮我加个1小时的会"
   │
   ▼  POST /api/chat（SSE 流式）
┌──────────────── Agent 循环（app/agent/loop.py）────────────────┐
│ 第1轮: LLM 决定调用 query_events(start=今天12:00, end=今天24:00) │
│        → 后端执行 → 结果: [14:00-15:30 数据结构课] → 回填给 LLM   │
│ 第2轮: LLM 判断 16:00 空闲，调用 propose_event(16:00-17:00 会议) │
│        → 后端只写入 PendingChange（不碰真实日历）→ 回填给 LLM     │
│ 第3轮: LLM 产出最终文本："已生成预览：16:00-17:00 会议，           │
│        与你 14:00 的数据结构课不冲突，请在日历上确认" → 循环结束    │
└─────────────────────────────────────────────────────────────┘
   │ SSE 全程流式推送：文本增量、工具调用事件、新预览通知
   ▼
侧边栏逐字显示回复；日历上出现 16:00-17:00 的虚线预览块 [接受] [取消]
```

### 6.2 工具设计：读随便，写必须确认

| 类别 | 工具 | 行为 | 状态 |
|---|---|---|---|
| 只读 | `query_events` / `query_todos` | 直接执行，结果回给模型 | ✅ 阶段 3 |
| 只读 | `check_time_conflicts` | 冲突检测 + 返回**算法算出的**替代空闲时段 | ✅ 阶段 5 |
| 只读 | `analyze_image`（qwen-vl） | 图片（课表/通知/海报/聊天截图）→ 结构化日程 JSON（Pydantic 校验） | ✅ 阶段 6 |
| 只读 | `analyze_document`（pypdf） | PDF → 页数/题号计数/文本摘录等**确定性事实**，耗时估算由模型基于事实判断 | ✅ 阶段 7 |
| 只读 | `scan_free_slots` | 扫描空闲窗口（避开日程 + 遵守睡眠/午休偏好） | ✅ 阶段 7 |
| 只读 | `get_preferences` | 读取学习偏好 | ✅ 阶段 7 |
| 只读 | `query_categories` | 全部已有分类（id/名称/颜色） | ✅ 阶段 8 后（用户授权） |
| **写入** | `propose_category_changes` | 分类新建/改名/改色——同样走 PendingChange 确认与撤销 | ✅ 阶段 8 后 |
| 交互 | `ask_user`（结构化澄清问题 + 选项） | SSE 推 ask_user 事件渲染可点选卡片；本轮结束，等用户下一条消息 | ✅ 阶段 5 |
| **写入** | `propose_event_changes` / `propose_todo_changes` | **不直接改数据**，批量生成 PendingChange；结果自动附带冲突信息 | ✅ 阶段 4 |
| **写入** | `propose_series_events`（课表批量） | 后端**确定性展开**整学期实例（`exclude_dates` 跳过单日停课/放假，模型从校历识别日期、算法执行排除）；仅用户明确要求分类时才查询并传入分类 ID，省略 `category_id` 则保持未分类；整组存为一条 PendingChange(entity_type='series')，一次确认/一次撤销 | ✅ 阶段 6 |
| **写入** | `propose_preferences` | 偏好修改同样走 PendingChange（确认生效、可撤销） | ✅ 阶段 7 |
| **写入** | `propose_study_plan` | 确定性排期算法切学习块，批量生成 event 类 PendingChange；容量不足 feasible=false 不硬塞 | ✅ 阶段 7 |
| **写入** | `propose_reschedule` | 动态重排：按 `plan_task` 标记定位 AI 学习块，删旧建新一批变更原子生效；DDL 沿用原计划 | ✅ 阶段 8 |
| 只读 | `get_statistics` | 时长聚合/每日空闲/待办统计——数字全部确定性计算，模型只转述 | ✅ 阶段 8 |

**混合规划模式**（阶段 7 引入，后续规划类功能沿用）：模型负责**语义判断**（这份作业大概要多少分钟、这个截图是课表还是通知），确定性算法负责**约束求解**（学习块排在哪个空隙、切多长、单双周怎么展开）。两者以工具为界：模型给参数，算法给结果，模型把结果说成人话。容量不足时算法返回 `feasible=false`，模型必须如实告知并给建议——**宁可承认排不下，不许硬塞或撒谎**。

这个「读写分离」的工具设计是整个产品安全性的基石：模型无论多自信，写操作都停在预览态，由人做最终决定（Human-in-the-loop；自动模式下也是系统代接受，记录可撤销）。

冲突防护是**双保险**（阶段 5）：提示词要求写入前先调 `check_time_conflicts`，冲突时把选择权交给用户（替代时段/保持重叠/另定）；即使模型跳过了预检，`propose_*` 的结果里也会自动附上冲突详情与提示（conflict_hint），逼模型如实转告。替代时段由确定性算法计算（占用区间合并→扫空隙→按距离排序），不让模型编时间。

### 6.3 Human-in-the-loop：PendingChange 状态机（阶段 4 已实现）

```mermaid
stateDiagram-v2
    [*] --> pending: Agent 调用 propose_* 工具(校验与手动API同源)
    pending --> accepted: 用户点「接受」(单条/批量同一事务)
    pending --> rejected: 用户点「拒绝」
    accepted --> undone: 用户点「撤销」(按快照逆向恢复)
    rejected --> [*]
    undone --> [*]
```

- PendingChange 记录：操作类型（create/update/delete）、目标实体、变更 payload（JSON）、来源会话（conversation_id）与触发用户消息（source_message_id）、状态；**撤销的数据基础**是 accept 时写入的 before_snapshot（update/delete 的目标原值）或 applied_entity_id（create 的新实体 id）。
- 已应用变更汇总与撤销按 `source_message_id` 分组，只显示并撤销当前对话最近一条产生变更的用户消息；没有产生变更的新消息不会覆盖该组。
- 待确认变更只在来源对话显示；新对话不带入旧会话的待确认项，回到原对话仍可处理。「全部接受」只接受当前对话最近一条产生变更的用户消息，其余待处理项可单独接受或拒绝。
- 前端日历把 pending 的 create/update 渲染成**虚线半透明预览块**（浮层，不参与重叠布局），块上内嵌 [✓]/[✗]；delete 在原日程块上加红虚线标记；侧边栏变更卡片提供字段级 **Diff**（如 `16:00–17:00 → 16:30–17:30`）、[全部接受] 与已应用变更的 **[撤销]**。
- 批量接受是**同一事务**：任何一条失败（如目标已被手动删除）则整批回滚，日历不会出现"接受了一半"的中间态。
- 双保险设计：提示词明令「绝不声称已完成」（第一道），工具层根本没有直接写入能力、只能生成 pending（第二道）。
- **自动模式**（2026-12-05 用户要求增补，默认关闭）：`ChatRequest.auto_mode=true` 时，Agent 循环在 propose 成功后立即接受本批变更（复用 accept_all 的同一事务），SSE 发 `changes_applied`（替代 `changes_proposed`），并在喂回模型的工具结果里加 `auto_applied` 标记——模型据此把措辞从「请确认」改为「已完成、可撤销」。关键设计：**自动模式不绕过 PendingChange**，变更记录、审计与撤销通道完整保留，只是把「人点接受」换成「系统接受」；两种工作模式（确认/自动）注入系统提示词，措辞规范各不相同。
- **确认模式等待用户选择**：propose 成功后发 `changes_proposed` 并暂停 Agent，前端可接受/拒绝；所有变更处理完成后，Agent 才将选择结果回填工具记录并生成最终回复。等待期间 SSE 心跳保持连接，用户完成选择后本轮正常结束，前端恢复发送和新建对话。

### 6.4 对话与上下文管理

- LLM 本身**无记忆**，所谓「对话记忆」= 每次请求把历史消息重发一遍。Conversation/Message 表就是这个历史的持久化。
- 每次请求的上下文构成：`系统提示词（固定）` + `历史消息（含工具调用记录）` + `本轮用户消息`。系统提示词放最前且保持稳定，利于命中服务商的上下文缓存、降低成本。
- 系统提示词内容（prompts.py，阶段 3 起打磨）：角色设定、行为准则（写操作必须先 propose、信息不足必须 ask_user 不许猜）、当前日期时间（动态注入）、输出语言与风格。
- 上下文长度：qwen-plus 有 128K 级别窗口，前期全量重发足够；超长会话的截断/摘要策略留到需要时再做（避免过度设计）。

### 6.5 流式输出：为什么用 SSE

Agent 一轮回复可能持续几秒到几十秒（含多次工具调用），必须流式推送否则体验极差。选 **SSE（Server-Sent Events）** 而非 WebSocket：

- 对话是「服务端 → 客户端」的单向推送，SSE 正好匹配；
- SSE 就是普通 HTTP 响应（`text/event-stream`），FastAPI 原生支持、Vite proxy/Nginx 直接可转、浏览器 EventSource 自带断线重连；
- WebSocket 的双向能力这里用不上，还要额外处理连接管理。

SSE 事件类型全集：`conversation`（会话就绪，前端保存 id）、`message_delta`（文本增量逐字渲染）、`tool_call`（工具调用 start/end + 人类可读摘要）、`changes_proposed`（生成待确认变更，确认模式）、`changes_waiting`（确认期间的心跳）、`changes_resolved`（用户处理结果）、`changes_applied`（已自动应用，自动模式）、`ask_user`（澄清问题 + 可点选选项）、`done` / `error`。

## 7. LLM 接入层（通义千问）

- **接入方式**：阿里云百炼 DashScope 的 OpenAI 兼容模式。`openai` SDK + `base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"`。
- **模型配置**（全部 env 驱动，改配置即换模型）：
  - `qwen-plus`：默认主力（对话、工具调用、规划），能力/价格均衡；
  - `qwen-max`：复杂规划可切换（更强更贵）；
  - `qwen-vl-plus`：视觉模型，阶段 6 课表截图识别用（图片+文本混合输入）。
- **供应商隔离**：全项目只有 `app/agent/llm.py` 出现 openai SDK；未来若换 Claude/GPT，新增适配实现 + 改 env，业务代码零改动。
- **密钥安全**：API Key 只存在于 `backend/.env`（已 gitignore）与 Docker 环境变量；`.env.example` 提供模板。
- **失败降级**：LLM 调用失败（网络/限流/余额）时通过 SSE `error` 事件返回友好提示；日历的手动功能（REST API）完全不依赖 LLM，AI 挂了产品仍可用。

## 8. 部署架构

**开发模式**（日常迭代用这个，热重载）：

```
浏览器 → Vite dev server (5173, HMR) --/api 代理--> uvicorn --reload (8000) → SQLite 文件
```

**Docker 模式**（交付/演示，阶段 2 起可用）：

```
浏览器 → http://localhost:8080 → Nginx（容器 80 端口）
          ├── /    → 前端静态文件（多阶段构建: node build → nginx）
          └── /api → backend 容器 (uvicorn 8000) → volume: planner-data (SQLite)
```

- `docker compose up -d --build` 一键起全栈；
- 后端容器 CMD 为「先 `alembic upgrade head` 再 `exec uvicorn`」：全新部署自动建表，schema 永远与代码版本一致；
- nginx 已预置 SSE 友好反代配置（`proxy_buffering off` + 1 小时读超时），阶段 3 的 Agent 流式对话直接复用，不会被缓冲破坏；
- 国内网络适配：基础镜像源经 `BASE_REGISTRY` 构建参数走 `docker.1ms.run/library`（compose 中配置），PyPI/npm 分别有 `PIP_INDEX_URL`/`NPM_REGISTRY` 参数；国际环境改回官方源即可；
- 注意：容器内 SQLite 存于 `planner-data` 卷，与本地开发库（backend/data/planner.db）是**两个独立数据库**；容器首次使用执行 `docker compose exec backend python scripts/seed.py` 灌入演示数据。

## 9. 安全与边界

1. **密钥不入库**：.env + .gitignore 双保险；仓库只提交 .env.example 模板。
2. **AI 不静默写库**：PendingChange 机制（6.3 节），从架构上杜绝「AI 把日历弄乱」。
3. **输入校验**：所有 API 入参经 Pydantic schema 校验；工具参数经 JSON Schema 校验后才执行。
4. **提示注入防护**：日历内容/PDF 文本对模型来说是「数据」不是「指令」，系统提示词中明确约束；用户上传内容在传给 LLM 前包裹明确的数据边界标记（阶段 6-7 细化）。
5. **CORS**：开发期仅放行 `localhost:5173`；生产同源部署无需跨域。
6. **成本控制**：DashScope 按 token 计费；开发期用 qwen-plus、限制 max_tokens、对话历史定期清理。

## 10. 未来扩展（当前不做，但设计上留了口子）

- **企业微信渠道**：v1 已在阶段 9 实现（`channels/wecom`：回调验签解密、文字消息驱动 Agent、指令确认/拒绝、主动推送）。深化候选：语音消息、模板卡片确认（代替文字指令）、定时推送（每日简报/DDL 提醒，需引入后台任务调度）。
- **多用户**：表结构已预留 `user_id`；届时补登录鉴权与数据隔离即可。
- **PostgreSQL / 云端部署**：改 `DATABASE_URL` + compose 加 db 服务。
