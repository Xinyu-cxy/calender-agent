"""Agent 层：LLM 调用、工具定义与 Agent 循环（阶段 3 实现）。

规划结构：
- llm.py       Qwen(DashScope OpenAI 兼容接口) 客户端封装。
               全项目唯一与 LLM 供应商耦合的文件，换供应商只改这里。
- tools.py     工具（Function Calling）定义与注册表。
               工具分两类：只读工具直接执行；写入类工具只生成 PendingChange。
- loop.py      Agent 循环：用户消息 -> LLM -> 工具调用 -> 结果回填 -> ... -> 最终回复
- prompts.py   系统提示词（角色设定、行为准则、澄清规范）

Agent 架构详解见 docs/architecture.md 第 6 节。
"""
