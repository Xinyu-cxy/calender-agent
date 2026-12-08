"""渠道适配层（阶段 9 起）。

与 api/ 同级的**入口适配器**：把外部消息渠道（企业微信等）翻译成
对 Agent 循环与 services 的调用，并把结果翻译回渠道消息格式。

依赖规则（与架构铁律一致）：
- channels/ 可以调用 agent/ 与 services/（复用同一套业务规则与 Agent 循环）；
- agent/ 与 services/ 绝不可反向 import channels/；
- 路由层（api/routes/wecom.py）只做参数解析与响应组装，编排在 channels/。
"""
