# InsightFlow

个人微信 iLink 部署说明见 [docs/weixin-deployment.md](docs/weixin-deployment.md)。
架构代码导读见 [docs/weixin-architecture.md](docs/weixin-architecture.md)，演示步骤见
[docs/weixin-demo.md](docs/weixin-demo.md)。

InsightFlow 是一个面向企业微信的信息研究 Agent 简历项目。项目实现 RSS、GitHub 与 arXiv 采集器、最小自研 Agent 循环、证据绑定和企业微信幂等投递，并提供不依赖外部密钥的确定性本地组合来复现完整学习闭环。用户反馈会进入记忆与技能候选流程；候选必须通过 Replay 评测和人工审批才能成为可复用的激活技能。

项目重点不是套用现成 Agent 框架，而是展示 Agent 工程中的关键边界：有限步工具循环、上下文压缩、结构化输出校验、可追溯证据、分层记忆、受治理的技能沉淀、可观测性和离线评测。

## 一分钟启动

需要 Docker Desktop（Compose v2）。在仓库根目录执行：

```bash
cp .env.example .env
docker compose up --build -d
docker compose exec api alembic upgrade head
docker compose exec api python -m pytest -q
```

PowerShell 中第一条命令可写为 `Copy-Item .env.example .env`。

确认服务：

```bash
curl http://localhost:8000/health
docker compose ps
```

预期健康接口返回：

```json
{"status":"ok","service":"insightflow"}
```

运行一次可重复的真实持久化学习闭环（首次运行请使用空数据库卷）：

```bash
docker compose exec api python -m insightflow.demo_cli
```

该命令使用确定性外部 I/O，但真实经过 PostgreSQL、Redis 锁、幂等投递、反馈、Episode、Skill 反思、Replay 门禁、人工批准和第二轮 Skill 加载；因此不需要模型或企业微信密钥也能演示工程闭环。再次执行时会复用已激活 Skill。

停止服务（数据库卷会保留）：

```bash
docker compose down
```

若希望同时移除本地演示数据，显式执行 `docker compose down -v`。

## 配置

`.env.example` 中所有值都是非秘密示例。当前默认 FastAPI 本地组合直接消费数据库、Redis 和 Agent 限制字段。

- `TEST_DATABASE_URL` 由 Compose 指向隔离测试库，测试不会修改演示数据。

`MODEL_*`、`SUMMARY_MODEL_*`、`GITHUB_TOKEN`、`WEB_SEARCH_*`、WeCom 和 Langfuse credentials 是为生产组合适配器预留的字段；当前本地组合不会把它们当作已启用能力。只有在组合根显式构造并注入对应 adapter 后才生效。

不要提交真实密钥；`.env` 已被 `.gitignore` 排除。

## 主要能力

- RSS、GitHub Release、arXiv 采集，标准化、去重与主题聚类。
- 六个明确工具：本地条目检索、网页检索、记忆读写、技能加载与技能提议。
- 每条已验证结论绑定证据 ID；无证据内容会被降级或拒绝。
- 工作记忆、情节记忆和长期记忆候选分层，候选写入不会直接污染生产记忆。
- 从成功轨迹反思 Skill 候选；Replay 对比基线，人工批准后激活，支持回滚。
- PostgreSQL 本地事件作为可靠审计记录，可选 Langfuse 只接收脱敏后的辅助追踪。
- Redis 分布式锁、有限重试、幂等企业微信投递与采集失败时的缓存降级。

## 开发与验证

Python 3.11+：

```bash
python -m pip install -e ".[dev]"
python -m ruff check src tests
python -m pytest -q
docker compose config
```

宿主机直接运行集成测试时，数据库地址通常是 `localhost:54329`，Redis 地址是 `localhost:56379`；容器内则使用服务名 `postgres` 和 `redis`。

## 项目结构

```text
src/insightflow/
  collectors/       # RSS、GitHub、arXiv 适配器
  pipeline/         # 标准化、去重、研究编排和降级
  runtime/          # 最小 Agent loop、模型、工具和上下文压缩
  memory/           # episode、候选长期记忆和检索排序
  skills/           # Skill 解析、反思、版本、审批与回滚
  evaluation/       # Replay 数据集、指标和发布门禁
  observability/    # PostgreSQL 可靠事件与可选 Langfuse
  delivery/         # 企业微信渲染、投递和幂等控制
  scheduling/       # APScheduler 任务、Redis 锁和重试
```

架构细节见 [docs/architecture.md](docs/architecture.md)，完整演示讲稿见 [docs/demo-script.md](docs/demo-script.md)。

## 当前运行边界

FastAPI 组合根提供健康检查、订阅、反馈、企业微信回调和 `/demo/*` 闭环接口，并在 lifespan 中启动已绑定的确定性本地研究调度器。公开 Demo API 不提供 Skill 审批接口；审批只能由显式本地操作或带认证的企业微信管理回调完成。这个默认组合用于离线复现与面试演示：数据库、锁、治理和投递状态都是真实实现，只有网络采集、模型和企业微信发送被确定性 adapter 替代。生产部署时通过现有端口注入 RSS/GitHub/arXiv、模型供应商和 WeCom client。
