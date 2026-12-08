<h1 align="center">日程规划智能体</h1>

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://docs.docker.com/compose/)

面向学生和工作者的智能日程规划助手。  

用户可以通过自然语言、图片或 PDF 描述需求，AI 负责分析意图、查询日程、追问缺失信息并生成变更。所有操作都遵循：**理解 → 澄清追问 → 冲突检查 → 预览确认 → 执行写入 → 可撤销**

## 录屏展示

### 作品功能演示

![作品功能演示](./presentation.gif)

### 企业微信机器人演示

![企业机器人展示](./wechat.gif)

<video controls preload="metadata" width="100%">
  <source src="./wechat.mp4" type="video/mp4">
  当前浏览器不支持内嵌视频，请<a href="./wechat.mp4">打开企业微信机器人演示</a>。
</video>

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