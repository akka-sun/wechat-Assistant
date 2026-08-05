# 个人微信通道代码导读

## 一条消息如何运行

1. `channels/weixin/client.py` 调用 `getupdates`，把供应商 JSON 转成严格 DTO。
2. `channels/weixin/poller.py` 拒绝群聊和非 owner，再调用数据库消息唯一约束去重。
3. `composition.py` 读取 active memory 和 active skill，构建本轮上下文。
4. `runtime/loop.py` 驱动最小 pi-style 循环；模型只负责决策，工具由 JSON Schema 和
   Pydantic 校验后执行。
5. `runtime/context.py` 在压力下先裁剪可恢复工具输出，再生成结构化摘要；摘要失败则使用
   确定性降级结果。
6. 结果经 `poller.py` 携带原 `context_token` 发回微信，完整轨迹写入 runtime events。

## 记忆与自进化

明确表达的偏好先由 `MemoryCurator` 生成带消息 trace 证据的候选，再按现有置信度规则激活。
Agent 自己调用 `save_candidate_memory` 时只能写 candidate，不能绕过治理。技能仍使用现有
`SkillReflector → ReplayRunner → ReleaseGate → 人工批准 → active version` 流程；微信通道只
加载 active skill，不拥有第二套技能数据库，也不能修改 Python 源码或权限。

## 故障边界

- Redis：配对码、调度锁和短期协调。
- PostgreSQL：唯一 owner、游标、context token、消息幂等、记忆、技能和审计事实。
- iLink：长轮询与发送；临时错误退避，`errcode=-14` 转为 `relogin_required`。
- Replay：只运行注入的离线 executor，没有 WeChat client，因此不会产生真实外发副作用。
