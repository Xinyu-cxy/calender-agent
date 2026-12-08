# 日程规划智能体

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://docs.docker.com/compose/)

面向学生和工作者的智能日程规划助手。  

用户可以通过自然语言、图片或 PDF 描述需求，AI 负责分析意图、查询日程、追问缺失信息并生成变更。所有操作都遵循：**理解 → 澄清追问 → 冲突检查 → 预览确认 → 执行写入 → 可撤销**

## 录屏展示



## 技术栈

| 层级 | 技术 |
|---|---|
| 前端 | React 19、TypeScript、Vite、TanStack Query、Zustand |
| 后端 | Python 3.11+、FastAPI、SQLAlchemy 2、Pydantic v2、Alembic |
| 数据库 | SQLite；通过 SQLAlchemy 可迁移到 PostgreSQL |
| LLM | 通义千问、DashScope OpenAI兼容接口 |
| 通信 | REST、SSE 流式输出、企业微信 WebSocket 长连接 |
| 部署 | Docker Compose、Nginx、Docker volume |
| 测试 | pytest、Ruff、Vitest、Oxlint |

## 快速开始

### 环境要求

- Windows：PowerShell 或 Git Bash
- Python 3.11+
- Node.js 20+
- Docker Desktop（Docker 部署可选）

### 本地开发

```bash
# 配置后端
cd backend
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
cp .env.example .env
```

编辑 `backend/.env`
```dotenv
LLM_API_KEY=sk-xxxxxxxx
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_MODEL=qwen4-max
LLM_VISION_MODEL=qwen4-max
```

```bash
# 初始化数据库并启动后端
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python scripts/seed.py
.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
```

```bash
# 启动前端
cd frontend
npm install
npm run dev
```

访问：

- 前端：<http://localhost:5173>
- 后端文档：<http://localhost:8000/docs>
- 健康检查：<http://localhost:8000/api/health>


```bash
# docker compose
cp backend/.env.example backend/.env
docker compose up -d --build
```

访问 <http://localhost:8080>。SQLite 数据保存在 Docker volume `planner-data` 中；容器启动时会自动执行 Alembic migration。

## 微信机器人渠道

项目支持企业微信自建应用回调与智能机器人 API 模式长连接。
推荐使用智能机器人长连接：无需公网域名或回调备案。

```dotenv
WECOM_BOT_ID=机器人 BotID
WECOM_BOT_SECRET=机器人长连接 Secret
WECOM_AUTO_MODE=true
```

- 企业微信渠道默认自动接受变更，但仍生成 PendingChange，可在网页端撤销。
- `确认 / 新对话 / 帮助 / 撤销` 可作为精确指令使用。
- 没有机器人凭证时后端仍正常运行，不影响本地网页。

详细配置见 [企业微信渠道约定](docs/architecture.md) 和 [.env.example](backend/.env.example)。

## Agent 与数据架构

项目采用分层依赖：

```text
浏览器
  └─ React / TanStack Query / Zustand
       └─ REST / SSE
            └─ FastAPI api
                 ├─ services（业务规则）
                 └─ agent（LLM 与工具编排）
                      └─ services（只读查询 / PendingChange 写入）
                           └─ SQLAlchemy / SQLite
```

- `api/`：参数校验、响应组装，不写业务逻辑
- `services/`：日程、待办、冲突、排期、统计等业务规则
- `agent/`：模型调用、工具循环、提示词，不直接操作 ORM
- `models/`：SQLAlchemy 数据模型
- `schemas/`：Pydantic API 契约
- `channels/`：企业微信渠道适配，不反向依赖 Agent 核心

写入安全铁律：

1. 模型只能调用受限工具，不能直接执行任意 SQL。
2. 所有 AI 增删改先落 `PendingChange`。
3. 接受前重新校验外键、时间和数据漂移。
4. 批量接受使用同一数据库事务，一条失败整体回滚。
5. 撤销使用变更前快照或逆向删除恢复。
6. 自动模式只是确认环节的自动化，不绕过 PendingChange。

## 目录结构

```text
backend/
  app/
    agent/       # LLM、工具循环、视觉与提示词
    api/routes/  # REST 和 SSE 路由
    channels/    # 企业微信适配层
    models/      # SQLAlchemy 模型
    schemas/     # Pydantic 请求响应契约
    services/    # 核心业务逻辑
  scripts/       # 种子数据与演示附件生成
  tests/         # pytest 测试

frontend/
  src/
    features/    # calendar / todo / copilot / changes
    api/         # API 客户端、类型与时间转换
    store/       # Zustand UI 状态

docs/
  architecture.md
  development-plan.md
  requirements.md
```

## 测试与代码检查

后端：

```bash
cd backend
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
```

前端：

```bash
cd frontend
npm run test
npm run lint
npm run build
```

测试遵循确定性与隔离原则：

- 不进行真实 LLM 调用，使用脚本化假客户端覆盖 Agent 循环。
- 企业微信测试不发真实外部消息。
- 排期、课表展开、冲突检测和统计使用确定性算法。