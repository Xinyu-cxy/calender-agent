# CLAUDE.md — AI 协作项目说明

本文件供 Claude Code 等 AI 助手在本仓库工作时阅读。人类可读的完整文档在 `docs/`。

## 项目概述

AI 智能日程与学习规划助手：日历/待办应用 + AI Copilot 侧边栏（自然语言、截图、PDF 多模态），核心交互是「理解 → 追问澄清 → 预览确认 → 执行写入」。单仓库（monorepo）：`backend/`（FastAPI）+ `frontend/`（React/Vite）。

必读文档：`docs/architecture.md`（架构与 Agent 设计）、`docs/development-plan.md`（阶段计划与当前进度）。

## 常用命令

后端（在 `backend/` 目录执行，Windows Git Bash）：
- 启动开发服务：`.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000`
- 测试：`.venv/Scripts/python -m pytest`
- Lint：`.venv/Scripts/python -m ruff check .`
- 安装依赖（新增后）：`.venv/Scripts/python -m pip install -e ".[dev]" -i https://pypi.tuna.tsinghua.edu.cn/simple`
- 数据库迁移：改完 models/ 后 `.venv/Scripts/python -m alembic revision --autogenerate -m "描述"` 生成迁移，人工审查后 `.venv/Scripts/python -m alembic upgrade head` 应用（新克隆的库必须先 upgrade head）
- 种子数据：`.venv/Scripts/python scripts/seed.py`（幂等；--force 强制追加）

前端（在 `frontend/` 目录执行）：
- 开发：`npm run dev`（5173 端口，`/api` 代理到 8000）
- 构建/类型检查：`npm run build`
- 单测：`npm run test`（vitest，覆盖日历布局算法等纯函数）
- Lint：`npm run lint`

Docker 全栈：根目录 `docker compose up -d --build`，访问 http://localhost:8080（nginx 托管前端 + 反代 /api）。容器数据库独立于本地开发库，演示数据：`docker compose exec backend python scripts/seed.py`。

## 架构铁律（写代码必须遵守）

1. **分层单向依赖**：`api/`（路由，只做参数校验和响应组装）→ `services/`（业务逻辑）→ `models/`+`db/`（数据）。禁止反向依赖、禁止路由里写业务逻辑。
2. **Agent 工具只调 services**：AI 与人工操作走同一套业务规则；`agent/` 不得直接操作 ORM。
3. **AI 写入必须走 PendingChange**（阶段 4 起）：任何 Agent 发起的增删改先落 `PendingChange` 表待用户确认，绝不静默写 Event/Todo。只读工具可直接执行。
4. **LLM 供应商隔离**：只有 `backend/app/agent/llm.py` 允许出现 LLM SDK 调用；模型名、base_url、key 全部来自 `app/core/config.py`（env 驱动）。当前供应商为通义千问 DashScope（OpenAI 兼容接口，`openai` SDK）。
5. **schemas 与 models 分离**：API 出入参一律用 Pydantic schema（XxxCreate/XxxUpdate/XxxRead），不直接暴露 ORM 对象。
6. **前端状态**：服务器数据用 TanStack Query，纯 UI 状态用 Zustand（阶段 2 起引入）；组件按 `features/calendar|todo|copilot` 划分。
7. **每个阶段的交付物必须有 pytest 测试**；提交前跑通测试与 lint。

## 代码风格

- Python：ruff（line-length 100，规则见 pyproject.toml）；完整类型注解；模块/函数 docstring 用中文。
- TypeScript：strict 模式；函数组件 + hooks；注释用中文解释「为什么」。
- 标识符（变量/函数/类名）一律英文；面向用户的文案用中文。
- Git 提交信息：中文，格式 `阶段N: 概要`，例如 `阶段0: 项目骨架与架构文档`。**由用户本人执行 commit，AI 只提供建议的提交命令与信息，不要代为提交。**

## 协作工作流（与用户约定）

每完成一个阶段：
1. 实现代码 + 测试，并本地验证通过；
2. 向用户讲解本阶段写了什么、为什么这样设计；
3. 补充本阶段涉及的知识（用户对 Agent/LLM 开发是新手，重点解释 Agent 概念；用户后端经验丰富，后端常规内容从简）；
4. 给出建议的 git commit 命令，由用户自己提交；
5. 更新 `docs/development-plan.md`（状态勾选）与 `docs/architecture.md`（如有架构变化），必要时同步 README 进度列表。

## 前端既定约定（阶段 2 起生效）

- 时间转换一律走 `src/api/datetime.ts`（naive 本地时间约定），组件内不手拼 ISO 字符串
- 服务器数据只经 TanStack Query hooks（`features/*/hooks.ts`）获取/变更，组件不直接 fetch；纯 UI 状态只进 `store/uiStore.ts`（Zustand）
- 算法类纯函数独立成文件并配 vitest 单测（参照 `calendar/layout.ts`）
- 弹窗表单用「useState 初值 + key 重挂载」初始化，不用 effect 回填（React Compiler/oxlint 会告警）
- tsconfig 开了 verbatimModuleSyntax / erasableSyntaxOnly / noUnusedLocals：类型导入必须 `import type`，禁用 enum/参数属性，未使用变量会编译失败
- UI 风格（2026-12-08 用户定版，对齐 Apple「Adopting Liquid Glass」）：玻璃材质**只用于控制层**（--glass-chrome），内容层用近实底（--glass-content）；玻璃面 = 半透明+blur/saturate+顶缘镜面高光(--specular)+柔影；控件胶囊形（border-radius:999px）、同心圆角、:active 缩放 0.96；禁止玻璃叠玻璃（卡片内子区块用发丝线分隔）；**禁止任何渐变**（用户明令：背景纯色、按钮/标记/气泡全纯色）；不用装饰性 emoji 图标；卡片表面统一用 .glass-card 基类
- 布局：左「一体式日历卡片」（工具栏是卡片头部）+ 右列**两张同高独立玻璃卡**（待办卡固定 1/3 仅列表内滚 + 对话卡 2/3）；右列左缘拖宽 300-720px；收展用 Apple 式**圆形玻璃气泡**（展开时悬浮右列左缘、收起时固定屏幕右缘），均存 localStorage；待办卡无标题、「+ 新建待办」主按钮与筛选条（仅待办/已完成，复用 .view-switch）同行、头部发丝横线；第八轮：待办面板无外层 padding（原 12px 14px 移入 .todo-list），头部贴卡片边缘，「新建待办」与「新建日程」同一水平线对齐；新建待办走 TodoDialog 弹窗（uiStore.todoDialog，与 EventDialog 同构同 .dialog 样式族），内联表单已删；截止时间空值提示固定「yyyy/mm/dd --:--」（.dt-hint 覆盖层，datetime-local 不支持 placeholder）；月视图 = 多月页堆叠 + scroll-snap 无缝滚动（外部导航经 store 订阅，滚动回写经 IntersectionObserver，scrollSyncRef 防环），箭头做标准月跳动；变更卡片在 chat 输入框上方；chat 空状态问候语固定文案居中
- 控件规格（第四/五轮定版）：输入条 = Gemini 式圆角容器（[+] 附件在文本**左** / 自动增高 textarea / 圆形发送=粗描边 SVG 箭头，两钮同高 32px）；**全站按钮统一高度 var(--ctrl-h)=32px**；「自动」= 无边框文字+iOS 滑动开关（checkbox appearance:none）；拖拽把手无视觉指示条（仅 hover 底色）；「最近更改」= 最近一次对话变更的聚合计数（新建 N 日程…）+ 灰色圆形撤销钮（与发送同形同尺寸，禁绿色）；待办卡头部：新建按钮+筛选条左对齐间距 6px+发丝横线，无标题、无「全部」筛选；空态文案与 chat 问候语同字体居中；工具栏日期标题不加重；chat 头部 = 「助手」文字标题 + 自动开关居左（新对话留右）；日程地点分隔符用 @；待办卡头部 padding 与左工具栏一致（10px 16px）视觉对齐
- 控件规格（第七轮定版）：全站按钮字号统一——「新对话」与「今天」同规格（.btn 默认尺寸），.btn--mini 字号 0.84rem（仅变更卡接受/拒绝、待办表单添加/取消等次级按钮沿用）；「自动」文字与「助手」标题同字号（0.92rem/600），滑动开关在文字**右**侧，间距 12px
- Agent 生成内容规范（第六/七轮）：日程/待办标题必须简洁纯文本（提示词规则 16：禁冒号/括号/书名号/「活动：」类前缀，星号/间隔号等装饰符号尽可能少）；学习块系统编号后缀为「 i/n」（用户对比「第i共n块」后定版保留斜杠），_BLOCK_SUFFIX_RE 同步

## Agent 层测试约定（阶段 3 起生效）

- 测试**绝不真实调用 LLM**：用假客户端 monkeypatch `loop_module.llm.get_llm_client`（剧本化流式 chunk），见 tests/test_chat_stream.py
- Agent 循环自开会话（流式响应生命周期与 Depends 会话不同步）：测试用 monkeypatch 替换 `loop_module.session_factory` 为内存库 sessionmaker（conftest.py 已内置）
- 工具实现（agent/tools.py）永不抛异常：错误转 JSON 文本喂回模型自纠错；新工具必须同时更新 TOOLS_SCHEMA 与 _REGISTRY（有一致性测试盯着）
- SSE 事件约定：conversation / message_delta / tool_call(start|end) / error / done，前后端解析器各自有单测（backend tests + frontend sse.test.ts）

## 当前进度

- [x] 阶段 0：项目骨架（2026-12-05）
- [x] 阶段 1：数据模型 + CRUD API + Alembic 迁移 + 种子数据（2026-12-05）
- [x] 阶段 2：前端日历核心视图 + Todo 面板 + Docker 全栈（2026-12-05）
- [x] 阶段 3：Agent 核心——Qwen 工具循环 + SSE 聊天侧边栏，真实联调通过（2026-12-05）
- [x] 阶段 4：人机协同确认——PendingChange 状态机 + propose 工具 + 预览块/Diff/批量事务/撤销，真实联调通过（2026-12-05）
- [x] 阶段 5：澄清追问（ask_user）+ 冲突预警（check_time_conflicts + 替代时段算法）+ Todo 智能拆解，真实验收通过（2026-12-05）
- [x] 阶段 6：多模态截图导入——analyze_image（qwen-vl）+ propose_series_events（后端确定性展开课表）+ 图片上传，真实验收通过（2026-12-06）
- [x] 阶段 7：DDL 智能学习规划——PDF 解析、UserPreference 偏好模型（走 PendingChange）、确定性排期算法，真实验收通过（2026-12-07）
- [x] 阶段 8：动态重排（propose_reschedule，只动 plan_task 标记的学习块）+ 统计复盘（get_statistics），真实验收通过（2026-12-08）——**主线 0-8 全部完成**
- [x] 阶段 9：企业微信渠道——channels/ 适配层；智能机器人 WebSocket 长连接真实验收通过（2026-12-08，无需公网域名）；自建应用加密回调渠道代码就绪，受 ICP 备案域名限制搁置为备选
- [ ] 后续：按需迭代（前端体验/推送/企微深化/多用户，见 development-plan.md「🏁」节）

## 规划与偏好约定（阶段 7 起生效）

- 混合规划铁律：模型只做语义判断（估算耗时/判断图片类型），排期/展开/统计一律确定性算法（services/planning.py、services/series.py）；算法容量不足返回 feasible=false，模型必须如实转告
- 偏好修改必须走 propose_preferences → PendingChange（entity_type='preference'），没有直写接口；GET /api/preferences 只读
- 附件通道（ChatRequest.image_ids）对图片和 PDF 通用；转录注记按 content_type 指路 analyze_image / analyze_document
- 自动化脚本调用 accept-all 必须显式传 ids（真实教训：空 ids 会把用户所有 pending 变更一并接受）
- 动态重排（阶段 8）：只重排 `Event.plan_task` 非空的 AI 学习块——课表导入（series）与普通 AI 提议虽同为 source=agent 也不许动；重排变更 = 删旧+建新一批，引导用户「全部接受」保持原子性；统计数字一律出自 services/statistics.py，模型只转述

## 多模态与批量变更约定（阶段 6 起生效）

- 图片一律先 `POST /api/uploads`（MIME 白名单 + uuid 重命名），聊天只传 image_ids；视觉模型调用只在 `llm.call_vision`，提取提示词与解析在 `agent/vision.py`，输出必须过 Pydantic 校验
- 课表等重复日程批量导入走 `entity_type='series'` 的**单条** PendingChange：日期展开由 `services/series.expand_patterns` 确定性计算（单双周以 term_start 当周为第 1 周），预览 preview_events 由后端实时展开，**前端不得重算日期**
- 单日停课/放假（运动会、节假日调休）必须在**提议当轮**经 `exclude_dates` 排除（模型从校历/图片语义识别日期、展开算法确定性跳过；随 payload 持久化，试算/预览/接受三处口径一致）——严禁照常导入再让用户手动删；已写入的课表用 propose_event_changes 的 delete 删当天（提示词规则 8，2026-12-08 真实使用反馈）
- 演示图片：`scripts/make_sample_images.py`（输出 data/samples/，git 忽略）

## 变更（PendingChange）约定（阶段 4 起生效）

- 状态机：pending → accepted/rejected；accepted → undone（撤销）。任何写入 Agent 数据的代码都必须走 services/changes.py
- 提议校验与手动 API 同源（EventCreate/TodoCreate），AI 无特权；accept 前重新校验（防提议后数据漂移）
- accept_all 是同一事务：一条失败整批回滚；新加变更类型时保持这个边界
- 前端确认入口有两处（日历预览块 ✓/✗、侧边栏变更卡片），共用 features/changes/hooks.ts 的 mutations，成功后同时失效 changes/events/todos 三类缓存
- 自动模式（ChatRequest.auto_mode，前端 Copilot「自动」开关，默认关）：propose 后由系统立即接受，但**必须仍走 PendingChange 通道**（保审计与撤销）；未来新增任何写入能力都不得提供绕过 PendingChange 的直写选项
- Agent 分类权限（用户 2026-12-08 授权）：query_categories 只读 + propose_category_changes 写（create/update 走 PendingChange，重名/色值校验与手动 API 同源）；Agent 给日程挂分类只能用已存在分类的真实 id
- LLM 工具参数防御（真实事故教训）：id 类参数在 propose 层归一化（0/""→null，`_clean_fk_id`）+ 外键存在性检查；accept 层重验存在性与合并时间（防提议后漂移）；提取异常信息不可盲信 `exc.detail`（SQLAlchemy 的 `.detail` 是 list），用 `loop._exc_detail`；新增工具字段时保持这套防御

## 企业微信渠道约定（阶段 9 起生效）

- `app/channels/` 是与 `api/` 同级的**入口适配层**：可调 `agent/` 与 `services/`，agent/services 绝不可反向 import channels（Agent 核心渠道无关，加渠道只加适配层）
- 回调必须秒回：路由验签解密后立即回 200 空串，处理放 BackgroundTasks（企微 5 秒无响应会重推同一消息，按 MsgId 进程内 LRU 去重）
- **PendingChange 铁律在渠道里不降级**：企微渠道默认**自动模式**（`wecom_auto_mode=true`，用户 2026-12-08 指定：变更生成后自动生效，仍走 PendingChange、网页端「最近已应用」可撤销）；「确认/拒绝」指令保留兜底（自动模式下通常无 pending）；帮助文案随模式自适应；未来加卡片/语音等能力同样不得绕过 PendingChange
- 指令 = 整条消息精确匹配（确认/拒绝/新对话/帮助等集合见 channels/wecom.py），避免「确认一下明天的日程」被误吞；非精确匹配一律进 Agent
- 会话连续性靠 `Conversation.channel_key`（"wecom:<FromUserName>"，唯一索引）；「新对话」指令解绑（置 NULL），旧会话保留历史
- 对外发消息只有 `wecom.send_text` 一个出口（access_token 进程内缓存、长回复 ≤600 字分段封顶 4 段）；渠道测试 monkeypatch `wecom.send_text` + `wecom.session_factory`，绝不外发、绝不调真实 LLM；conftest 强制 `wecom_bot.is_configured=False`（开发机 .env 有真凭证，TestClient 的 lifespan 会真订阅长连接并踢掉用户的生产连接——真实事故隐患 2026-12-08）
- 配置全走 env（WECOM_*，见 .env.example）；corp_id/token/aes_key 任一缺失 = 渠道未启用，`/api/wecom/callback` 返回 404；成员白名单 WECOM_ALLOW_USERS（留空 = 全员）
- v1 边界：仅文字消息；真实部署需公网回调 URL（本地开发用 ngrok/cpolar 等内网穿透指到 8000 端口）
- **智能机器人长连接渠道（v2，2026-12-08）**：自建应用回调 URL 受「域名 ICP 备案主体须与企业一致」限制（无备案域名即死路）；智能机器人 API 模式长连接（`channels/wecom_bot.py`，wss 出站、BotID+Secret、无需公网/加解密）为无域名场景的正解。业务编排一律走渠道无关的 `wecom.dispatch_text`（两渠道共用）；回复用流式帧（先「思考中…」后 finish=true 收尾，req_id 透传回调）；每机器人仅一条长连接——**同时只跑一个后端实例**；配置 WECOM_BOT_ID/WECOM_BOT_SECRET，随 lifespan 起停；bot 渠道多模态：单聊发图片/图文混排/PDF 文件 → 媒体 aeskey 解密 + 魔数嗅探 + uploads 同一白名单 → image_ids 进 Agent（语音/视频不支持）；「新对话」指令重开会话

## 数据层既定约定（阶段 1 起生效）

- 时间统一 naive 本地时间：模型字段默认值用 `db.session.local_now`，API 时间字段用 `schemas.common.LocalDatetime`（自动剥离时区后缀）
- 枚举字段（priority/status/source）存字符串，取值由 Pydantic Literal 校验，不用数据库 ENUM
- service 层抛 `core.exceptions` 的业务异常（NotFoundError/BadRequestError/ConflictError），main.py 统一映射 HTTP 状态码；路由不写业务逻辑
- 查询关系字段一律 selectinload 预取，禁止依赖懒加载（响应序列化时会话可能已关闭）
- SQLite 外键依赖连接时 PRAGMA foreign_keys=ON（db/session.py 与 tests/conftest.py 都已处理），新建 engine 的地方不要漏
