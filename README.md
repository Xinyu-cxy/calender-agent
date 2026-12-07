# 📅 AI 智能日程与学习规划助手

集成 AI Copilot 侧边栏的智能日历与待办应用：除基础日程管理外，可通过自然语言、截图、PDF 理解意图，结合空闲时间主动拆分任务、规划学习进度。遵循「**理解 → 追问澄清 → 预览确认 → 执行写入**」的交互模式——所有 AI 产生的日历变更都必须经人工确认后才落库。

> 📄 产品需求 [docs/requirements.md](docs/requirements.md) · 架构设计 [docs/architecture.md](docs/architecture.md) · 开发计划 [docs/development-plan.md](docs/development-plan.md)

## 技术栈

| 端 | 技术 |
|---|---|
| 前端 | React 19 · TypeScript · Vite 8（日历组件手写，完全掌控 AI 预览交互）|
| 后端 | Python 3.12 · FastAPI · SQLAlchemy 2 · Pydantic v2 |
| 数据库 | SQLite（开发期零配置，可平滑切换 PostgreSQL）|
| LLM | 通义千问 qwen-plus / qwen-vl-plus（阿里云百炼 DashScope · OpenAI 兼容接口）|
| 部署 | Docker Compose |

## 快速开始

### 1. 启动后端（Windows Git Bash）

```bash
cd backend
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]" -i https://pypi.tuna.tsinghua.edu.cn/simple
.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
```

验证：浏览器打开 <http://localhost:8000/api/health> 应返回 JSON；<http://localhost:8000/docs> 是 FastAPI 自动生成的交互式 API 文档。

### 2. 启动前端（另开一个终端）

```bash
cd frontend
npm install
npm run dev
```

打开 <http://localhost:5173>，应看到「后端连通性自检 ✅」。

### 3. Docker 全栈部署（前端 + 后端一键起）

```bash
docker compose up -d --build
# 打开 http://localhost:8080 （nginx 托管前端并把 /api 反代到后端）

# 首次运行给容器灌入演示数据（容器数据库与本地开发库相互独立）：
docker compose exec backend python scripts/seed.py
```

### 4. 配置 LLM 密钥（AI Copilot 对话必需）

在[阿里云百炼控制台](https://bailian.console.aliyun.com/)创建 API Key，然后：

```bash
cd backend
cp .env.example .env   # 编辑 .env 填入 LLM_API_KEY
```

## 测试与代码检查

```bash
cd backend && .venv/Scripts/python -m pytest         # 后端测试
cd backend && .venv/Scripts/python -m ruff check .   # 后端 lint
cd frontend && npm run test                          # 前端单测 (vitest：日历布局算法)
cd frontend && npm run lint                          # 前端 lint (oxlint)
cd frontend && npm run build                         # 前端类型检查 + 生产构建
```

## 开发进度

- [x] **阶段 0**：项目骨架（前后端可运行、Docker 文件、架构文档）
- [x] **阶段 1**：数据模型 + 日程/待办/分类 CRUD API（Alembic 迁移、种子数据、22 个测试）
- [x] **阶段 2**：日历核心视图（日/周/月）+ Todo 面板 + 拖拽入日历 + Docker 全栈
- [x] **阶段 3**：Agent 核心（Qwen 工具调用循环 + SSE 流式聊天侧边栏，真实联调通过）
- [x] **阶段 4**：人机协同确认（虚线预览块 / Diff / 批量接受同一事务 / 撤销 / 可选自动模式，真实联调通过）
- [x] **阶段 5**：澄清式追问（可点选选项卡片）+ Todo 智能拆解 + 冲突预警（算法算替代时段，真实验收通过）
- [x] **阶段 6**：多模态截图导入——任意日程截图识别（会议通知/海报）+ 课表整学期批量导入（真实 qwen-vl 验收通过；演示图片生成：`backend/scripts/make_sample_images.py`）
- [x] **阶段 7**：DDL 智能学习规划——PDF 作业解析、对话式偏好设置（睡眠/午休/每日上限）、确定性排期拆学习块（真实验收通过；演示 PDF：`backend/scripts/make_sample_pdf.py`）
- [x] **阶段 8**：动态重排（"没完成，顺延"一句话重排学习块并保住 DDL）+ 自然语言复盘统计（数字由工具确定性计算）——**主线 0-8 全部完成** 🎉

各阶段目标与验收标准详见 [docs/development-plan.md](docs/development-plan.md)；主线完成后的候选方向见该文件「🏁」节。
