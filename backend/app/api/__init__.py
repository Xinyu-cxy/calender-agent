"""API 路由层（FastAPI Router）。

职责边界：只做「参数校验 + 调用 service + 组装响应」，不写业务逻辑。
规划（阶段 1 起逐步加入）：
- routes/events.py      日程 CRUD
- routes/todos.py       待办 CRUD
- routes/categories.py  分类 CRUD
- routes/chat.py        Agent 对话接口（SSE 流式，阶段 3）
- routes/changes.py     待确认变更的接受/拒绝（阶段 4）
"""
