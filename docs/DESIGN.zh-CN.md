# PreemptTrace 设计说明

## 1. 核心问题与最小边界

PreemptTrace 的核心不是“Agent 聪不聪明”，而是“已记录的 Agent 行为是否违反可执行、可版本化的时序契约”。输入是过去发生的结构化事件，输出是确定性违规证据和指标。工具不加载 Agent、不调用模型、不触发动作。

MVP 保留五个差异化要素：

1. **Temporal Contract**：观察年龄、停止确认期限和 outcome 要求写入 `contract_version=1.0` 的 JSON。
2. **Counterfactual Timing Shift**：平移 stop 并重新检查，探索用户优先边界。
3. **Fail-first Evidence**：违规定位到规则、事件、毫秒时间和结构化证据，而非只有总分。
4. **Baseline Diff**：CI 默认只阻止新增违规，同时展示已解决违规和指标变化。
5. **Model/Harness 中立**：无 LLM SDK、无厂商依赖、无模型调用。

## 2. 十八期学习总结到设计的映射

本设计依据用户提供的十八期学习内容的六点总结，而不是逐期原始笔记；因此不虚构每一期的独立结论。

| 学习收获 | 具体设计映射 |
|---|---|
| Agent 表现依赖 harness、上下文、工具接口和验证，不能只看榜单 | 输入显式记录 observation、action、confirmation 和 outcome；工具定位为 harness 中立检查器 |
| 长程 Agent 有错误累积、过期指令、虚假完成和验证瓶颈 | `STALE_OBSERVATION` 检查观察年龄；`OUTCOME_MISSING` 要求程序化结果，Agent 自称完成不算 outcome |
| MCP 走向事件订阅，Coding Agent 走向长时和持续运行 | 采用统一事件流与毫秒时间戳，而非请求/响应单轮评分 |
| Computer Use Agent 走向连续视频流、实时动作和中途打断 | observation 使用单调 seq；stop、stop_ack、resume 是一等事件；检查 stop 后执行 |
| 单步速度、端到端耗时、成功率、成本和人工介入常被混淆 | 分开报告首动作延迟、端到端耗时、task_success、stop 确认延迟和动作数；MVP 不虚构成本指标 |
| 具身智能也有动态环境、人工纠正、失效恢复和安全执行 | fault/recovery 通过 fault_id 关联；high-risk action 需要事前 confirmation；格式不绑定桌面厂商 |

## 3. 确定性与输入可信度

确定性来自以下约束：

- JSONL 内时间戳必须非递减，event_id 必须唯一。
- observation seq 必须唯一，action 不得引用未知或未来观察。
- confirmation 必须指向已知 action，recovery 必须指向已知 fault。
- 所有检查只依赖输入事件和契约，不依赖系统时间、随机数、网络或模型。
- JSON 报告不写入 `generated_at`，事件和违规采用稳定排序。
- 平移后按 `t_ms` 稳定排序，使跨越相邻事件的 stop 仍产生合法 JSONL；同时间事件保持原相对顺序。
- 0.2 的 seeded 生成器只在生成阶段使用本地伪随机数，seed 明确写入 manifest；检查引擎本身仍不使用随机数。生成用例的预期结果来自同一引擎的实际判定，并通过 JSONL 回读复验。

严格输入错误与契约违规分开：前者退出 2，后者退出 1。这样 CI 不会把“文件损坏”误报为“Agent 违规”。

0.3 的输入适配器采用白名单而非静默丢弃未知消息。Desktop 映射显式 desktop-v1 记录；MCP 将 tools/call 请求与成功响应关联为 proposed/executed，并要求调用方显式提供风险和观察引用。控制面使用 preempttrace/* 扩展而非冒充 MCP 标准。JSON-RPC error 因执行语义不明确而拒绝转换，避免把可能的失败或副作用误判为安全。所有适配结果都会再次通过核心事件校验。

0.7 在不改变默认严格模式的前提下增加完整会话模式。已知 MCP 生命周期消息必须逐条进入 kept/skipped/rejected 审计账本，未知消息仍拒绝；这不是静默过滤。风险注解策略是显式选择：仅在 read-only-hint 模式下才将 `tools/list` 的 readOnlyHint=true 推导为 low，其他情况保守为 high，观察引用只能来自真实先前观察，不虚构序号。策略来源会随决策保存，rejected 输入也能生成审计报告。事件 ID 锚定原始输入行号，因此与预过滤轨迹的 ID 不逐字相同，但核心字段可做语义等价验证。

1.0 在不改变六条规则语义的前提下补强反事实边界与回归可信度：

- `probe` 在单个 stop 的有界线性网格上复用 `shift` 与规则引擎，逐点报告通过状态、违规计数和相对原轨迹的新增/已解决违规；它是确定性的边界扫描，不是任意事件序列生成或自动缩小。
- 每次平移后的轨迹必须先通过结构校验再参与检查或写出，避免显式 `stop_ack`/`resume` 引用或 metadata 顺序损坏后被当成正常反事实。
- `verify` 把 manifest 的 `contract` 与运行传入的契约强绑定，防止更换阈值后仍沿用旧预期而制造“通过”的假象。
- 1.0 的兼容性承诺只覆盖接口、格式与判定语义，不把合成/本地协议证据升级为生产效果证明。

## 4. 规则与关联语义

- 只有 `status=executed` 的动作参与观察年龄、stop 后执行和高风险确认检查。
- 观察年龄为 `action.t_ms - observation.t_ms`，只有严格大于阈值才违规。
- 每个 stop 压入活动栈；无 stop_id 的 resume 按 LIFO 关闭最近 stop，显式 resume.stop_id 关闭指定活动 stop。只要栈非空，executed action 就记为 ACTION_AFTER_STOP，证据包含完整 active_stop_ids；stop_ack 不会隐式 resume。
- confirmation 必须与 executed action 的 event_id 完全一致，且确认时间严格早于动作执行时间。
- stop_ack 可通过可选 stop_id 精确匹配指定 stop，即使确认出现在后续 stop 之后也不会错配；未提供 stop_id 的旧轨迹仍按时间顺序在下一 stop 前匹配。重复关闭或关闭未知活动 stop 的显式 resume 作为输入错误处理。
- recovery 只通过显式 fault_id 计数，避免“故障后任意恢复事件都算恢复”。
- outcome 是轨迹中的程序化结果记录。工具验证其存在和布尔值，不声称独立验证外部环境。

## 5. Baseline Diff 语义

违规身份由 `(rule_id, event_id)` 构成，并按出现次数做多重集合差：

- 候选多出的违规进入 `new_violations`，决定 CI 是否退出 1。
- 基线有而候选没有的进入 `resolved_violations`。
- 指标使用完整 before/after 值；数值指标额外给出 delta。
- 基线已有违规不会单独导致 diff 失败，但 check 仍会失败，避免基线机制掩盖当前状态。

事件 ID 变化会被视为旧违规解决和新违规出现，因此轨迹生产器应使用稳定事件 ID。

## 5A. 回归语料库语义

0.5 的 verify 将 manifest 视为可审查的行为快照：每条用例保存预期 passed 和完整六规则计数，当前引擎重新加载轨迹后逐字段比较。它用于发现引擎或轨迹变化，不替代 baseline diff 的版本间报告对比，也不证明生成时的规则本身正确。生成 manifest 只是回归起点；真实脱敏轨迹需要人工确认预期后才能作为独立验收依据。路径解析限制在 manifest 目录内，避免不可信语料引导工具读取任意本地文件。

0.6 增加可选严格门禁，防止把未审查的引擎输出直接当作生产验收标准。approved 与 reviewer 是显式声明而非可信身份系统，工具不验证人的身份或审查过程，因此该机制只负责让“语料是否声明已审查”成为显式、可测试的 CI 条件。

## 6. 反事实的诚实边界

MVP 只回答：“**若其余已记录事件保持不变，仅 stop 时间改变，契约会如何判定？**”

它不回答：“真实 Agent 在新时序下是否仍会生成这些事件？”后者需要 live agent replay，包括模型版本与配置、解码参数、随机种子、工具响应、外部状态和副作用隔离。当前实现不伪造这种能力。

1.0 的 `probe` 同样只在这个边界内工作：它把停止时刻移动到给定网格点并重新判定同一条已记录轨迹，不推断 Agent 在新时序下会不会选择其他动作，也不把“所有采样点通过”解释为真实系统安全。Bounded grid 也意味着它不保证找到最小时序边界，只保证报告网格上的第一处失败与通过/失败区间。

## 7. 已确认事实与合理假设

### 已确认事实

- 没有用户提供的真实生产轨迹；仓库三条核心示例轨迹和生成套件均为合成数据。`examples/adapters/mcp-full-session.jsonl` 来自一次本地双进程 stdio MCP 协议集成运行，客户端是确定性非 LLM 程序、任务是合成只读文件读取；它证明协议路径可复现，不是生产、第三方厂商或 LLM Agent 证据。
- 当前实现不访问网络、不调用付费 API、不执行真实动作。
- 当前实现仅依赖 Python 3.11+ 标准库；1.0 的 CI 覆盖 Windows、Ubuntu、macOS 的 Python 3.11—3.14。
- 验收结果来自实际命令，详见 `ACCEPTANCE.md`；合成/本地协议验收不能外推为生产有效性。

### 合理假设

- 轨迹生产器能提供稳定 event_id、单调毫秒时间和可信的 observation seq。
- 高风险动作是否安全可由“严格事前 confirmation”部分近似，但这不等于完整授权策略。
- 单条 JSONL 表示一个逻辑会话；跨进程、多 Agent 和分布式时钟合并留待后续。
- outcome 由外部程序化校验器写入，PreemptTrace 不负责该校验器本身的正确性。

## 8. 创新性的可验证表述

PreemptTrace 不宣称“全球首创”。它提出的可被外部使用和比较验证的假设是：

> 将版本化时序契约、逐事件证据、stop 时序反事实和只阻止新增违规的 CI 基线组合在一个模型中立的本地工具中，是否能比单看任务成功率更早发现流式 Agent 回归？

该假设需要真实用户轨迹、与其他工具的工作流对比和独立复现来检验，当前合成/本地协议示例只能说明实现行为，不能证明普遍有效性。1.0 增加 `probe` 后，可验证的增量假设是：对同一轨迹做有界 stop 位移网格扫描，能否比单点手工平移更稳定地暴露时序契约边界；这仍需真实事故轨迹集来评估误报、漏报和实际定位价值。
