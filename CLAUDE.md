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

前端（在 `frontend/` 目录执行）：
- 开发：`npm run dev`（5173 端口，`/api` 代理到 8000）
- 构建/类型检查：`npm run build`
- Lint：`npm run lint`

Docker：根目录 `docker compose up -d --build`。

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

## 当前进度

- [x] 阶段 0：项目骨架（2026-12-05）
- [ ] 阶段 1：数据模型 + CRUD API ← 下一步
- [ ] 阶段 2-8：见 docs/development-plan.md

企微集成已决议暂缓（2026-12-05），列入未来扩展。
