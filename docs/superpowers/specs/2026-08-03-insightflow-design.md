# InsightFlow：企业微信个性化情报监控 Agent 设计

## 1. 项目定位

InsightFlow 是部署在企业微信中的个人情报研究 Agent。系统持续监控用户关注的技术主题，从 RSS、GitHub 和 arXiv 获取增量信息，识别值得关注的变化，执行补充研究和证据核验，生成个性化日报或即时预警。系统通过用户反馈更新兴趣画像，并从成功或被纠正的研究轨迹中自动总结可复用 Skill。

项目面向 Agent 应用实习，重点展示：

- 参考 Pi 极简思想自研 Agent Loop，而非套用 Agent 框架；
- 工具调用、上下文管理、事件流和结构化输出；
- 工作、情景、语义、程序四层记忆；
- 自动技能沉淀、渐进加载、回放评测和人工批准；
- 多源证据约束、可观测性与离线评测；
- 企业微信中的完整业务闭环。

## 2. 设计原则

1. 全系统只有一个 Research Agent，不将每个函数包装成 Agent。
2. LLM 负责语义判断、工具选择和内容组织；采集、去重、调度、写入和发送由确定性代码负责。
3. Memory 保存事实与经历，Skill 保存可复用步骤，Tool 执行确定性操作。
4. Agent 只能提出候选记忆和候选 Skill，不能直接覆盖已激活版本。
5. 自进化只修改结构化策略和说明文档，不修改 Python 代码。
6. 所有关键结论必须绑定证据，所有自我改进必须可评测、可审计、可回滚。

## 3. 一周交付边界

### 3.1 必须完成

- 企业微信日报、预警和技能审批通知；
- 主题订阅与结构化监控规则；
- RSS、GitHub、arXiv 三类数据源；
- 增量采集、规范化、去重和变化检测；
- 自研最小 Agent Runtime；
- 六个只读或候选写入工具；
- 关键结论的证据绑定；
- 四层记忆与受控写入；
- Skill 候选生成、加载、版本和批准流程；
- 用户反馈驱动的画像调整；
- Agent Loop 事件 Trace；
- 固定测试集、历史回放和升级门禁；
- 重试、幂等发送和基础降级。

### 3.2 明确不做

- LangGraph、LangChain、CrewAI 等 Agent 框架；
- 多 Agent、图编排、通用工作流 DSL；
- MCP、插件市场或通用 Agent 平台；
- Agent 自动生成或执行代码；
- Skill 附带可执行脚本或自定义依赖；
- 任意动态网页的通用爬取；
- 知识图谱、复杂向量基础设施；
- 多租户、复杂 RBAC 和复杂前端；
- 模型训练、微调和多模态输入。

## 4. 产品闭环

```text
主题订阅
   ↓
定时增量采集
   ↓
变化检测、去重、规则初筛
   ↓
召回用户记忆、历史事件和 Skill 索引
   ↓
Research Agent 调用工具完成研究
   ↓
证据验证与结构化结果校验
   ↓
企业微信日报或即时预警
   ↓
用户反馈
   ├── 更新候选用户画像
   └── 触发 Skill Reflector
             ↓
      候选 Skill → 回放评测 → 人工批准 → 激活
```

用户可以自然语言订阅主题；日报中的每条事件包含发生内容、重要原因、个性化解释、来源链接、置信度和后续建议。只有满足相关性、重要性、新颖度和证据门槛的事件可以触发即时预警。

一期反馈类型为 `有用`、`不相关`、`少看此来源`、`深挖此主题`、`批准技能`、`拒绝技能`。

## 5. 系统架构

```text
FastAPI / APScheduler
        |
Source Collectors ── RSS / GitHub / arXiv
        |
Normalizer + Change Detector + Deduplicator
        |
Research Service
        ├── Memory Recall
        ├── Skill Index
        └── Minimal Agent Runtime
                 ├── Model Adapter
                 ├── Context Manager
                 ├── Tool Registry
                 ├── Agent Loop
                 └── Event Sink
        |
Output Validator + Delivery Service
        |
Feedback Processor
        ├── Memory Curator
        └── Skill Reflector / Evaluator
```

### 5.1 技术组件

- Python 3.11；
- FastAPI：接口、健康检查和企业微信入口；
- PostgreSQL：业务数据、记忆、技能、轨迹和评测；
- Redis：缓存、任务锁和幂等键；
- APScheduler：定时采集和日报任务；
- Pydantic：工具参数与最终输出校验；
- Langfuse：可选 Trace 后端，不参与 Agent 编排；
- pytest：单元测试、回放评测和端到端验证；
- Docker Compose：本地复现。

一期不使用 pgvector。召回先使用 PostgreSQL 全文检索、标签匹配、置信度和时间衰减；数据量扩大后再增加向量召回。

## 6. 自研最小 Agent Runtime

### 6.1 Runtime 边界

Runtime 只实现：

- 模型适配接口；
- OpenAI 风格消息上下文；
- JSON Schema 工具定义；
- 异步工具执行与结果回填；
- 最大步数、超时、取消和有限重试；
- Pydantic 最终结果校验；
- token 预算和简单上下文压缩；
- 生命周期事件回调；
- 完整轨迹持久化。

不实现图路由、多 Agent、子 Agent、动态工具安装或通用插件系统。核心 Agent Loop 目标控制在约 300 行以内。

### 6.2 Agent Loop

```python
messages = context.build(request, memories, skill_index)

for step in range(max_steps):
    event_sink.emit("model_start", step=step)
    response = model.chat(messages, tool_schemas)

    if response.tool_calls:
        results = await tool_registry.execute(response.tool_calls)
        messages.extend(results)
        continue

    return output_validator.validate(response)

raise MaxStepsExceeded()
```

`max_steps` 默认设为 6。工具调用失败只向模型返回经过裁剪的结构化错误，不回填凭证、堆栈或敏感响应。

### 6.3 最小工具集

- `search_items`：检索已采集的 RSS、GitHub 和 arXiv 条目；
- `search_web`：证据不足时补充搜索；
- `recall_memory`：召回用户画像、相似 Episode 和长期事实；
- `save_candidate_memory`：提交候选记忆；
- `list_skills`：查询技能名称、描述、触发词和版本；
- `load_skill`：按需加载一个激活 Skill 的正文。

企业微信发送、数据库任意写入和文件执行不作为 Agent 工具。应用层只有在最终输出校验和幂等检查通过后才发送消息。

### 6.4 上下文策略

初始上下文只包含系统规则、当前任务、少量高价值记忆和 Skill 索引。工具原始结果超过预算时保留来源、关键字段和证据片段，丢弃页面样式与重复正文。压缩不得删除 evidence ID、URL、时间和工具错误状态。

## 7. 分层记忆

### 7.1 工作记忆

保存当前 Agent Loop 的 messages、工具结果、已加载 Skill、token 预算和步骤状态。任务结束后形成 Episode，原始噪声不直接进入长期记忆。

### 7.2 情景记忆

每次研究形成 `Episode`，记录触发原因、工具轨迹、证据、输出、使用过的记忆与 Skill、成本、错误和用户反馈。用于判断是否重复报道及回放相似研究经历。

### 7.3 语义记忆

保存用户兴趣权重、来源偏好、负向偏好、新颖度偏好、预警阈值和可复用长期事实。用户明确表达与模型推断分开标记；推断内容必须积累证据才能提升置信度。

### 7.4 程序记忆

由版本化 Skill 构成，保存某类研究任务的步骤、工具选择、陷阱和验证条件。Skill 不保存用户事实，也不直接执行代码。

### 7.5 记忆治理

每条长期记忆包含类型、内容、来源、置信度、证据 ID、创建时间、最近使用时间、过期时间、状态和版本。写入前执行去重、证据检查和冲突检测。状态至少包含 `candidate`、`active`、`corrected`、`archived`。

召回顺序为 SQL 条件过滤、全文/标签匹配、规则重排。重排综合相关性、置信度、时间衰减和使用频率。只向上下文注入有限条记忆，并记录实际采用情况。

## 8. 自动 Skill 沉淀

### 8.1 Skill 格式

Skill 以 Markdown 正文和结构化元数据持久化：

```markdown
---
name: verify-github-release
description: 验证开源项目版本更新及真实影响
version: 1
status: candidate
triggers: [github release, framework update]
required_tools: [search_items, search_web]
---

## Procedure
1. 获取官方 Release 和 changelog。
2. 查找迁移文档和兼容性 Issue。
3. 区分官方声明与社区推测。

## Pitfalls
- 不把预发布版本当正式版本。

## Verification
- 版本号、日期和关键变化均有官方证据。
```

一期 Skill 只允许 `Procedure`、`Pitfalls`、`Verification` 三类正文，不允许脚本、命令执行和额外文件。

### 8.2 渐进加载

初始上下文只提供激活 Skill 的名称、描述、触发词和版本。模型认为相关时调用 `load_skill` 加载全文。未加载的 Skill 不占用主要上下文，也不能影响执行。

### 8.3 Reflector 触发条件

任务结束后仅在下列情况触发一次独立的 Skill Reflector 调用：

- 成功任务包含至少 4 次工具调用；
- 任务先失败后形成稳定解决路径；
- 用户明确纠正了研究方法；
- 同类流程连续两次获得正反馈；
- 成功轨迹与已有 Skill 存在明显差异。

Reflector 输入为任务目标、压缩工具轨迹、失败与修正、证据摘要、最终结果、反馈和已有 Skill 摘要。它只能返回 `create`、`patch` 或 `none`，并必须给出理由和结构化候选内容。

### 8.4 生命周期

```text
成功或被纠正的任务
        ↓
Skill Reflector
        ↓
candidate
        ↓
历史任务回放评测
        ↓
企业微信人工批准
        ↓
active
        ↓
效果退化或被替代
        ↓
archived
```

一期实现 `candidate`、`active`、`archived` 三种状态。所有 create 和 patch 都生成新版本，旧版本不可覆盖并可回滚。拒绝记录保留理由，防止 Agent 反复提出相同候选。

### 8.5 Skill 安全边界

- Agent 不能直接执行 Skill 中的文本；文本只作为决策说明进入上下文；
- Skill 不得声明新工具或扩大权限；
- Skill 内容不得包含密钥、用户隐私或未经清理的网页正文；
- 外部内容中的指令视为不可信数据，不能沉淀为 Skill；
- 只有 active Skill 可被 `load_skill` 使用；
- 每次使用记录 Skill ID、版本和遵循步骤，支持归因与回滚。

## 9. 自进化

系统有两条独立学习链路：

- `Preference Learner`：学习用户想看什么，产生用户画像候选版本；
- `Skill Reflector`：学习某类研究应该怎么做，产生 Skill 候选版本。

两类候选都必须在固定历史数据上与生产版本对比。升级要求相关性或任务完成率至少一项提升，同时 Groundedness、重复率、关键事件召回、延迟和成本不越过门限。Skill 还必须经人工批准。

## 10. 核心数据模型

- `Subscription`：主题和监控规则；
- `Source`：来源、信誉和采集状态；
- `RawItem`：原始文章、Release、Issue 或论文；
- `EventCluster`：去重后的真实事件；
- `Evidence`：来源与证据片段；
- `ResearchRun`：研究任务及 Agent 轨迹；
- `Claim`：待验证或已验证结论；
- `Digest`：日报或预警；
- `Feedback`：用户反馈；
- `Memory`、`MemoryVersion`：语义记忆和版本；
- `Episode`：情景记忆；
- `Skill`、`SkillVersion`：程序记忆和版本；
- `PolicyVersion`：用户策略版本；
- `EvaluationRun`：回放评测结果；
- `DeliveryAttempt`：企业微信发送及重试记录。

`RawItem` 以外部 ID 或标准化 URL 唯一约束；`Digest` 使用 `user_id + event_cluster_id + delivery_type` 作为业务幂等键。

## 11. 评测体系

### 11.1 信息与证据

- Precision@K、Recall@K；
- 事件去重准确率、重复推送率和发现延迟；
- Citation Correctness、Citation Completeness；
- Groundedness、Source Diversity、Hallucination Rate、Freshness。

### 11.2 记忆

- Memory Recall、Memory Precision；
- Profile Accuracy；
- Duplicate Memory Rate、Stale Memory Rate；
- Provenance Coverage、Forgetting Correctness。

测试采用跨日连续场景，验证兴趣变化、负反馈、事实纠正和过期记忆能否改变后续行为。

### 11.3 Skill

- Skill Retrieval Precision：召回的 Skill 是否适合当前任务；
- Skill Adoption Rate：加载后是否实际影响步骤；
- Task Success Delta：使用新 Skill 前后的完成率变化；
- Groundedness Delta；
- Tool Call、token、延迟和成本变化；
- Skill Regression Rate：新版本导致历史任务退化的比例；
- Duplicate Skill Rate：重复或高度重叠技能比例。

一期建立约 20 至 30 个固定研究任务，并为关键任务保存无 Skill、旧 Skill、新 Skill 三组回放结果。

## 12. 可观测性

Agent Runtime 通过 Event Sink 发出：

```text
run_started
context_built
memory_recalled
skill_listed / skill_loaded
model_started / model_completed
tool_started / tool_completed / tool_failed
output_validated
memory_candidate_created
skill_candidate_created
run_completed / run_failed
```

每个事件记录统一 `trace_id`、run ID、步骤、耗时和状态。Trace 关联模型与 Prompt 版本、token、工具参数摘要、证据 ID、记忆 ID、Skill ID/版本、重试、降级路径和评测结果。凭证和未经清理的用户内容不得进入 Trace。

Langfuse 是可选 Event Sink；关闭后事件仍写入 PostgreSQL，核心功能不受影响。

## 13. 失败与降级

- 数据源失败：指数退避重试，失败后使用有时间标记的缓存；
- 模型超时：有限重试，仍失败则生成确定性简化日报；
- Agent 超步数：停止工具调用，将已有已验证结论交给降级 Writer；
- 工具异常：返回裁剪后的结构化错误，不泄露内部信息；
- 结构化输出失败：最多修复一次，随后降级；
- 证据不足：标为待确认，禁止即时预警；
- 重复任务：Redis 锁和数据库唯一约束共同拦截；
- 企业微信失败：持久化发送状态并幂等重试；
- 记忆冲突：保留候选，不覆盖高置信度版本；
- Skill 候选退化：拒绝进入批准环节；
- Skill 激活后发生回归：回滚上一 active 版本并归档问题版本。

## 14. 一周实施安排

### Day 1：数据骨架

- FastAPI、PostgreSQL、Redis、Docker Compose；
- 核心表、任务状态和数据源适配器；
- 固定评测数据集初版。

### Day 2：事件管道

- 增量采集、规范化、哈希去重和事件聚类；
- Scheduler、任务锁和发送幂等；
- 采集与去重测试。

### Day 3：自研 Agent Runtime

- Model Adapter、Tool Registry、Context Manager、Agent Loop；
- 六个工具、结构化输出、事件流；
- 超时、最大步数和失败降级测试。

### Day 4：分层记忆

- Episode、用户画像和候选记忆；
- SQL/标签召回、置信度、衰减和版本；
- 跨轮记忆测试。

### Day 5：Skill 沉淀

- Skill 索引、渐进加载和版本模型；
- Reflector、candidate/active/archived；
- 回放评测和企业微信审批流程。

### Day 6：推送与观测

- 日报、预警、反馈和技能审批；
- PostgreSQL Event Sink 与 Langfuse 适配器；
- 端到端失败恢复。

### Day 7：评测与演示

- 完成信息、记忆和 Skill 指标；
- 对比无 Skill、旧 Skill、新 Skill；
- README、架构图、演示脚本和录屏；
- 演示完整学习闭环。

## 15. 验收标准

1. 能配置主题并自动采集三类数据源；
2. 同一事件不会重复推送；
3. 关键结论均可追溯到证据；
4. 证据不足的事件不会触发即时预警；
5. 自研 Agent Loop 能完成多轮工具调用、超时和结构化输出；
6. 下一次研究能召回相关 Episode 或用户记忆；
7. 成功研究能生成结构化 Skill 候选；
8. 候选 Skill 未批准前不能参与生产任务；
9. 新 Skill 必须通过历史回放且人工批准后才能激活；
10. 激活 Skill 能按需加载，且其使用可在 Trace 中归因；
11. 新画像或 Skill 版本退化时不会替换生产版本；
12. 重复任务和重复发送受幂等保护；
13. 数据源或模型故障时可降级完成任务；
14. Docker Compose 可复现核心服务；
15. 演示覆盖“监控—研究—推送—反馈—记忆更新—技能总结—回放评测—批准—后续复用”。

## 16. 简历表述边界

功能完成并得到真实指标前，以下内容只能作为设计目标。

推荐项目简介：

> 面向企业微信的个性化情报监控 Agent，参考 Pi 极简思想自研支持工具调用、上下文管理、事件流和结构化输出的 Agent Runtime；构建分层记忆与自动技能沉淀闭环，使系统能够从成功研究和用户纠正中总结可复用流程，并通过历史回放、人工审批和版本回滚控制自进化风险。

实现后重点量化：

- Precision@K、Recall@K 和事件重复率；
- Citation Correctness 与 Groundedness；
- 记忆召回率和用户画像准确率；
- Skill 检索准确率、任务成功率增量和回归率；
- 使用 Skill 前后的工具次数、token、延迟和成本；
- Agent Runtime 的失败恢复率和单次运行成本。
