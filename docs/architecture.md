# InsightFlow 架构

## 设计目标

InsightFlow 把“信息研究助手”拆成可替换端口和小型领域服务。核心 Agent 不依赖 LangChain、LangGraph 或 CrewAI；模型只负责决策和生成，可靠性由外围代码负责。

```mermaid
flowchart LR
    S["RSS / GitHub / arXiv"] --> C["采集、标准化、去重"]
    C --> DB[(PostgreSQL)]
    T["APScheduler"] --> L["Redis 分布式锁"]
    L --> O["研究 Orchestrator"]
    DB --> O
    O --> A["最小 Agent Loop"]
    A <--> X["六个受控工具"]
    A --> V["结构与证据校验"]
    V --> W["企业微信幂等投递"]
    W --> F["用户反馈"]
    F --> M["记忆候选"]
    F --> K["Skill 候选"]
    K --> R["Replay + 发布门禁"]
    R --> H{"人工审批"}
    H -->|通过| AK["激活版本"]
    H -->|拒绝| AR["归档并记录原因"]
    AK --> X
    O --> E["PostgreSQL 事件"]
    E -.脱敏镜像.-> LF["可选 Langfuse"]
```

## 一次研究运行

1. 调度任务获取 Redis 锁，避免多实例重复执行。
2. Collector 拉取增量内容；失败时编排器使用带 freshness 标记的缓存结果。
3. 内容被标准化、按稳定键 upsert、去重并聚类。
4. Context Builder 按预算装入当前任务、最近情节、长期记忆和激活 Skill。接近 token 上限时，旧消息被结构化摘要替代，工具调用与结果保持成对。
5. Agent loop 最多执行配置的步数。模型可从六个 JSON Schema 工具中选择；Pydantic 校验参数，错误会作为可纠正的工具结果回到循环。
6. 研究结果先做结构校验，再检查 verified claim 是否都有 evidence ID。超时或超步数触发确定性降级摘要。
7. Delivery Service 用稳定幂等键投递企业微信，重试不会产生重复日报。
8. 运行轨迹、证据、成本、延迟和状态事件写入 PostgreSQL；Langfuse 是失败可忽略的第二 sink。

## 记忆设计

```mermaid
flowchart TD
    W["Working Memory\n本轮消息与工具结果"] --> EP["Episode\n目标、动作、证据、结果、反馈"]
    EP --> MC["Memory Candidate\n带来源、置信度和提议原因"]
    MC --> G{"规则 / 评测 / 人审"}
    G -->|通过| LM["Long-term Memory\n可检索事实与偏好"]
    G -->|不通过| Q["隔离或归档"]
    LM --> CB["Context Builder"]
```

候选区和激活区物理、状态上隔离。模型不能在一次运行里把自己的总结直接变成生产事实。检索时综合相关性、新鲜度、置信度与反馈；每条长期记忆保留来源，便于失效和审计。

## Skill 自进化与治理

Skill 是可版本化的 Markdown 操作规程，而不是任意可执行代码。Reflector 从高质量 episode 中提出新增或修改候选，并记录 action、内容哈希和原因。候选先在固定版本 Replay 数据集上与当前基线对比：任务成功率或相关性必须提升，同时 groundedness、重复率和关键召回不能退化，延迟和 token 成本不得越界。

通过自动门禁仍不等于上线。只有人工明确批准，版本才从 `candidate` 变为 `active`。拒绝原因和哈希会持久化，避免反复提出相同坏建议；回滚只允许切回曾经 Replay 通过且人工批准的版本。

## 可靠性边界

- PostgreSQL：业务数据、episode、版本、评测和审计事件的事实来源。
- Redis：短期互斥锁，不承载不可恢复的业务事实。
- Langfuse：可选的脱敏可视化副本，故障不能阻断主流程。
- 外部模型与搜索：都有超时和错误分类；认证错误、限流、供应商错误分别记录。
- 企业微信：发送前渲染并计算幂等键，网络重试与业务去重分离。

## 部署拓扑

Docker Compose 启动 `api`、`postgres`、`redis`。API 等待两个依赖健康，执行 Alembic migrations 后再启动 Uvicorn。镜像包含开发测试依赖，便于作品演示时在同一环境执行完整测试；正式部署可另建不含 `dev` extra 的精简镜像。
