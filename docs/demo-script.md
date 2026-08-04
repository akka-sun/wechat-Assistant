# InsightFlow 演示脚本

目标时长 8 分钟。演示分为“可执行闭环”和“模块能力”两部分，避免把确定性演示说成真实外部联网运行。

## 1. 启动（1 分钟）

```bash
cp .env.example .env
docker compose up --build -d
docker compose ps
curl http://localhost:8000/health
```

Compose 启动 API、生产演示数据库、隔离测试数据库和 Redis；API 会先执行两套迁移。

## 2. 执行真实持久化学习闭环（3 分钟）

```bash
docker compose exec api python -m insightflow.demo_cli
```

这条命令使用确定性 Collector、Research Model 和 Recording Delivery Client，所以不需要外部密钥；其余边界均使用正式实现：

1. Collector 产生一个稳定条目，ItemRepository 写入 PostgreSQL，Deduplicator 聚类并持久化 Evidence。
2. ResearchRun、Claim、Digest 和 RuntimeEvent 被保存；verified claim 引用真实 Evidence ID。
3. DeliveryService 使用业务幂等键记录 sent 状态，RedisLock 防止同一目标并发运行。
4. Useful Feedback 和 Episode 被保存；Reflector 读取成功 Episode 的轨迹和反馈，生成候选 Skill。
5. ReplayRunner 加载 `evals/cases.jsonl`，执行候选 Skill 文档中的证据绑定规则并与基线比较。
6. 本地操作者运行 CLI 即构成显式人工批准；没有 `human_approved=True` 时生命周期服务会拒绝激活。
7. 第二轮从 PostgreSQL 加载 Active Skill 的完整文档，研究摘要发生变化，并记录 `skill_loaded` 事件。

输出会展示 `candidate_id`、`replay_passed`、第二轮 `loaded_skills` 和应用 Skill 后的摘要。CLI 可再次运行；已有激活 Skill 时会直接进入复用路径。

## 3. 查看正式模块（2 分钟）

演示 CLI 没有伪装成外部生产流量。以下能力由独立的单元/集成测试覆盖：

- RSS、GitHub Release、arXiv Collector；
- 最小 Agent loop、六工具、JSON/Pydantic 纠错和上下文压缩；
- 企业微信 HTTP client、回调签名和并发幂等投递；
- 候选长期记忆、激活隔离、纠错和 Episode 脱敏；
- PostgreSQL 事件与可选 Langfuse 故障隔离；
- 采集缓存降级、模型超时降级和调度锁。

架构图见 `docs/architecture.md`，关键实现可从 `runtime/loop.py`、`demo.py`、`skills/lifecycle.py` 和 `evaluation/replay.py` 开始阅读。

## 4. 验收（2 分钟）

```bash
docker compose exec api python -m pytest -q
docker compose exec api python -m ruff check src tests
```

测试使用独立的 `insightflow_test` 数据库，不会删除演示数据库中的 Skill 或运行记录。PostgreSQL 是事实源；外部可观测平台关闭或失败时，本地事件仍保留。

收尾：InsightFlow 的“自进化”不是让模型修改生产代码，而是把成功 Episode 总结为受版本、Replay、人工批准和回滚保护的知识资产。
