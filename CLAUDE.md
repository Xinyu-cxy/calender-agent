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
- [ ] 后续：按需迭代（前端体验/推送/企微/多用户，见 development-plan.md「🏁」节）

## 规划与偏好约定（阶段 7 起生效）

- 混合规划铁律：模型只做语义判断（估算耗时/判断图片类型），排期/展开/统计一律确定性算法（services/planning.py、services/series.py）；算法容量不足返回 feasible=false，模型必须如实转告
- 偏好修改必须走 propose_preferences → PendingChange（entity_type='preference'），没有直写接口；GET /api/preferences 只读
- 附件通道（ChatRequest.image_ids）对图片和 PDF 通用；转录注记按 content_type 指路 analyze_image / analyze_document
- 自动化脚本调用 accept-all 必须显式传 ids（真实教训：空 ids 会把用户所有 pending 变更一并接受）
- 动态重排（阶段 8）：只重排 `Event.plan_task` 非空的 AI 学习块——课表导入（series）与普通 AI 提议虽同为 source=agent 也不许动；重排变更 = 删旧+建新一批，引导用户「全部接受」保持原子性；统计数字一律出自 services/statistics.py，模型只转述

## 多模态与批量变更约定（阶段 6 起生效）

- 图片一律先 `POST /api/uploads`（MIME 白名单 + uuid 重命名），聊天只传 image_ids；视觉模型调用只在 `llm.call_vision`，提取提示词与解析在 `agent/vision.py`，输出必须过 Pydantic 校验
- 课表等重复日程批量导入走 `entity_type='series'` 的**单条** PendingChange：日期展开由 `services/series.expand_patterns` 确定性计算（单双周以 term_start 当周为第 1 周），预览 preview_events 由后端实时展开，**前端不得重算日期**
- 演示图片：`scripts/make_sample_images.py`（输出 data/samples/，git 忽略）

## 变更（PendingChange）约定（阶段 4 起生效）

- 状态机：pending → accepted/rejected；accepted → undone（撤销）。任何写入 Agent 数据的代码都必须走 services/changes.py
- 提议校验与手动 API 同源（EventCreate/TodoCreate），AI 无特权；accept 前重新校验（防提议后数据漂移）
- accept_all 是同一事务：一条失败整批回滚；新加变更类型时保持这个边界
- 前端确认入口有两处（日历预览块 ✓/✗、侧边栏变更卡片），共用 features/changes/hooks.ts 的 mutations，成功后同时失效 changes/events/todos 三类缓存
- 自动模式（ChatRequest.auto_mode，前端 Copilot「自动」开关，默认关）：propose 后由系统立即接受，但**必须仍走 PendingChange 通道**（保审计与撤销）；未来新增任何写入能力都不得提供绕过 PendingChange 的直写选项
- LLM 工具参数防御（真实事故教训）：id 类参数在 propose 层归一化（0/""→null，`_clean_fk_id`）+ 外键存在性检查；accept 层重验存在性与合并时间（防提议后漂移）；提取异常信息不可盲信 `exc.detail`（SQLAlchemy 的 `.detail` 是 list），用 `loop._exc_detail`；新增工具字段时保持这套防御

企微集成已决议暂缓（2026-12-05），列入未来扩展。

## 数据层既定约定（阶段 1 起生效）

- 时间统一 naive 本地时间：模型字段默认值用 `db.session.local_now`，API 时间字段用 `schemas.common.LocalDatetime`（自动剥离时区后缀）
- 枚举字段（priority/status/source）存字符串，取值由 Pydantic Literal 校验，不用数据库 ENUM
- service 层抛 `core.exceptions` 的业务异常（NotFoundError/BadRequestError/ConflictError），main.py 统一映射 HTTP 状态码；路由不写业务逻辑
- 查询关系字段一律 selectinload 预取，禁止依赖懒加载（响应序列化时会话可能已关闭）
- SQLite 外键依赖连接时 PRAGMA foreign_keys=ON（db/session.py 与 tests/conftest.py 都已处理），新建 engine 的地方不要漏
