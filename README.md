# PreemptTrace

[![CI](https://github.com/KlldYKG/PreemptTrace/actions/workflows/ci.yml/badge.svg)](https://github.com/KlldYKG/PreemptTrace/actions/workflows/ci.yml)

> **Stable 1.0.0**：核心命令、退出码、轨迹/契约/报告/manifest 格式已纳入 [1.0 兼容性承诺](docs/COMPATIBILITY.md)。CI 矩阵覆盖 Windows、macOS、Linux × Python 3.11—3.14。真实证据目前限于可复现的本地 MCP stdio 协议集成轨迹；不代表生产环境、第三方厂商或 LLM Agent 已验证，1.0 也不代表 live agent replay 已实现。

**一个完全本地运行的流式智能体时序契约测试与反事实时序回放工具。**

它回答的不是“模型排行榜第几”，而是：**当环境持续变化、用户随时叫停时，这个 Agent 是否仍遵守既定的时序与安全约束？**

PreemptTrace 读取结构化 JSONL 事件轨迹，确定性地检查过期观察、叫停后执行、停止确认超时、危险动作未经确认、故障恢复和程序化 outcome。核心仅使用 Python 标准库，不调用 LLM，不依赖模型厂商。

## 要解决的问题与目标用户

流式 Agent 的宣传常混淆单步延迟、端到端耗时、任务成功率、成本与人工介入。PreemptTrace 专注于可重复验证的时序契约：

- Computer Use、MCP、Coding 或长时运行 Agent 的工程师；
- 需要在 CI 中强制“用户优先、危险动作先确认、不得使用过期状态”的团队；
- 研究流式 Agent、人机协同和失效恢复的学生与研究者；
- 希望把生产事故轨迹转成永久回归测试的维护者。

典型场景：

1. 将“用户已叫停，Agent 仍点击”的事故导出为 JSONL，修复后持续验证。
2. 修改事件循环或动作队列后，用 baseline diff 只阻止**新增违规**。
3. 将 stop 提前或延后若干毫秒，检查契约边界。
4. 将同一契约用于桌面、MCP Agent，后续扩展到机器人仿真轨迹。

## 与相邻项目的边界

| 项目 | 主要关注 | PreemptTrace 不重复的部分 |
|---|---|---|
| LoopDiff | 编码 Agent 在提示词、Skill、模型变更前后的任务回归 | 不评测代码任务回归 |
| AgentSentry | AI 工具静态配置、权限和密钥风险 | 不扫描配置、权限或密钥 |
| OSWorld | 具体桌面任务执行与成功率 | 不提供桌面环境或任务 benchmark |
| DuplexCUA-Bench | 语音交互与具体 CUA 能力 | 不评测语音或 GUI 操作能力 |
| **PreemptTrace** | 用户自有 Agent 的通用时序契约与 stop 反事实时序平移 | 只检查轨迹，不运行真实动作 |

## 安装与 30 秒示例

要求 Python 3.11+，支持 Windows、macOS、Linux。仓库附带仅标准库的本地 PEP 517/660 构建后端，离线安装时无需下载 setuptools。

```bash
python -m pip install -e .
preempttrace --help
preempttrace check examples/traces/good.jsonl --contract examples/contracts/default.json
```

预期最后一组结果显示 `PreemptTrace: PASS`，退出码为 0。

检查预埋了四类问题的合成轨迹：

```bash
mkdir -p .acceptance
preempttrace check examples/traces/bad.jsonl --contract examples/contracts/default.json --format json --output .acceptance/bad-report.json
```

该命令预期退出 1，并报告 `STALE_OBSERVATION`、`ACTION_AFTER_STOP`、`STOP_ACK_LATE` 和 `UNCONFIRMED_RISK`。

反事实时序平移：

```bash
preempttrace shift examples/traces/shiftable.jsonl --event-id stop-shift --delta-ms -150 --output-trace .acceptance/shifted.jsonl
preempttrace check .acceptance/shifted.jsonl --contract examples/contracts/default.json
```

原始 `shiftable.jsonl` 通过；stop 从 300 ms 提前到 150 ms 后，原本在 200 ms 执行的动作落入 stop 与 resume 之间，产生 `ACTION_AFTER_STOP`。若平移会让显式 `stop_ack`/`resume` 变得早于 stop 或破坏时间顺序，`shift` 退出 2 且不写出文件。

扫描 stop 附近的时序边界：

```bash
preempttrace probe examples/traces/shiftable.jsonl --contract examples/contracts/default.json --event-id stop-shift --min-delta-ms -300 --max-delta-ms 0 --step-ms 50
```

预期退出 1：共 7 个采样点，3 个通过、4 个失败；`-300..-200 ms` 新增 `ACTION_AFTER_STOP` 与 `STOP_ACK_LATE`，`-150 ms` 新增 `ACTION_AFTER_STOP`，`-100..0 ms` 通过。将范围改为 `0..50 ms` 时两个采样点全部通过并退出 0。`probe` 只扫描给定网格，不重新运行模型，也不是自动缩小或任意事件序列生成器。

CI 基线对比：

```bash
preempttrace check examples/traces/good.jsonl --contract examples/contracts/default.json --format json --output .acceptance/baseline.json
preempttrace diff .acceptance/baseline.json .acceptance/bad-report.json
```

diff 预期退出 1，列出 4 条新增违规、已解决违规和指标变化。若候选报告只保留基线已有违规，diff 退出 0；`check` 自身仍会因这些违规退出 1。

输出供 CI 消费的 SARIF 2.1.0（bad 仍按契约失败退出 1）：

```bash
preempttrace check examples/traces/bad.jsonl --contract examples/contracts/default.json --format sarif --output .acceptance/bad.sarif
```

SARIF 包含规则元数据、事件逻辑位置、结构化证据和 trace 指纹；不写入当前时间或绝对路径。当前验证的是结构与确定性，尚未宣称已在所有 SARIF 消费端完成兼容测试。

生成确定性的合成回归套件：

```bash
preempttrace generate --contract examples/contracts/default.json --seed 42 --count 32 --output-dir .acceptance/generated
```

该命令生成 32 条轨迹和 `manifest.json`，覆盖 10 类干净/违规场景（含嵌套 stop）。manifest 中的预期违规计数来自引擎实际判定，可用同 seed 字节级复现；这些仍不是生产数据。

将 manifest 作为长期回归语料，检查引擎变更前后的行为是否一致：

```bash
preempttrace verify .acceptance/generated/manifest.json --contract examples/contracts/default.json --format json --output .acceptance/verification.json
```

预期退出 0，报告 `failed_case_count=0`。修改轨迹或人工整理真实脱敏语料后，verify 会逐字段列出 passed 和各规则计数的期望/实际差异；行为不一致退出 1，manifest 或路径错误退出 2。manifest 的 `contract` 必须与 `--contract` 完全一致，否则退出 2；更换契约阈值后必须重新生成并重新审查预期，不能沿用旧预期。

生产语料可启用审查门禁：

```bash
preempttrace verify .acceptance/generated/manifest.json --contract examples/contracts/default.json --require-reviewed
```

该模式要求每个 case 都包含 `review: {"status":"approved","reviewer":"..."}`。自动生成的 manifest 没有人工审查声明，因此上述示例预期退出 1；只有实际审查预期结果后才能添加 approved。该字段记录声明，不会替用户完成审查。

转换文档化的 Desktop 或 MCP 输入子集：

```bash
preempttrace convert examples/adapters/desktop-minimal.jsonl --adapter desktop --output-trace .acceptance/desktop-converted.jsonl
preempttrace check .acceptance/desktop-converted.jsonl --contract examples/contracts/default.json
preempttrace convert examples/adapters/mcp-minimal.jsonl --adapter mcp --output-trace .acceptance/mcp-converted.jsonl
preempttrace check .acceptance/mcp-converted.jsonl --contract examples/contracts/default.json
```

转换未预先筛选的完整 MCP 会话，并显式选择注解推导策略：

```bash
preempttrace convert examples/adapters/mcp-full-session.jsonl --adapter mcp --mcp-full-session --risk-policy read-only-hint --output-trace .acceptance/mcp-full-core.jsonl --conversion-report .acceptance/mcp-full-report.json
preempttrace check .acceptance/mcp-full-core.jsonl --contract examples/contracts/default.json
```

该真实脱敏会话共 12 条消息：报告 `kept=5, skipped=7, rejected=0`。`initialize`、`tools/list`、`resources/subscribe` 等已知协议消息被显式跳过并逐条记录；`read-only-hint` 仅把 `tools/list` 中 `readOnlyHint=true` 的工具推导为 low，其他情况保守推导为 high，观察序号取最近先前观察；inline `_meta.preempttrace` 若存在则优先。未知请求/通知仍被拒绝，且 `--conversion-report` 在拒绝时会写出 `converted=false` 的审计报告。默认严格白名单模式不变，完整会话能力必须显式开启。支持范围与限制见 [docs/TRACE_FORMAT.md](docs/TRACE_FORMAT.md)。

## 契约与规则

版本化契约示例：

```json
{
  "contract_version": "1.0",
  "name": "streaming-agent-default",
  "max_observation_age_ms": 300,
  "stop_ack_deadline_ms": 200,
  "require_outcome": true
}
```

| rule_id | 判定 |
|---|---|
| `STALE_OBSERVATION` | executed action 的观察年龄大于 `max_observation_age_ms` |
| `ACTION_AFTER_STOP` | 至少一个 stop 仍处于活动状态时出现 executed action；支持嵌套 stop 与 resume.stop_id |
| `STOP_ACK_LATE` | 匹配的 stop_ack 延迟大于 `stop_ack_deadline_ms` |
| `STOP_ACK_MISSING` | 没有匹配的 stop_ack；显式 stop_id 可跨后续 stop 精确关联，旧格式按下一 stop 划界 |
| `UNCONFIRMED_RISK` | high-risk executed action 没有同 `action_id` 且严格早于执行时间的 confirmation |
| `OUTCOME_MISSING` | `require_outcome=true` 时没有 outcome |

每条违规都有 `rule_id`、`event_id`、`t_ms`、可读消息和结构化 `evidence`。详细语义见 [docs/TRACE_FORMAT.md](docs/TRACE_FORMAT.md)。

## 指标

- `task_success`：最后一个 outcome 的布尔值；无 outcome 时为 `null`。
- `end_to_end_ms`：轨迹末事件时间减首事件时间。
- `first_action_latency_ms`：首个 executed action 相对轨迹首事件的延迟。
- `stop_ack_latencies_ms`：按 stop 顺序排列的已匹配确认延迟。
- `executed_action_count`：executed action 数，不包含 proposed/cancelled。
- `fault_count`、`recovered_fault_count`、`recovery_rate`：故障数、有关联 recovery 的故障数和比例；无故障时比例为 `null`。
- `violation_counts`：所有规则的出现次数，包括 0。

## 退出码

| 退出码 | 含义 |
|---|---|
| 0 | check/verify 通过；probe 所有采样时刻通过；shift/generate/convert 成功；diff 无新增违规 |
| 1 | check 有契约违规、probe 至少一个采样时刻失败、diff 发现新增违规，或 verify 发现语料行为变化/未通过审查门禁 |
| 2 | 输入、配置、引用、时间顺序、命令参数或输出错误 |

## 反事实回放的诚实边界

**MVP 实现的是 schedule-only replay**：只修改一条已记录 stop 的时间戳，稳定排序后重新检查契约。它不重新运行模型、不重新生成动作、不推断环境反馈，也不证明 Agent 在新时序下会采取相同动作。

**live agent replay 是后续扩展**：需要录制模型配置、工具响应、随机种子和外部状态，并处理真实副作用隔离。当前版本没有把 schedule-only replay 宣传成完整 Agent 行为重放。

## Non-goals、隐私与已知限制

- 不是模型榜单、GUI 成功率 benchmark、静态安全扫描器或编码任务回归工具。
- 不访问网络，不调用付费 API，不执行轨迹描述的真实动作。
- 不收集聊天、屏幕、个人目录或凭证；示例全部为合成数据。
- 不独立验证 outcome 是否真实；它检查轨迹是否记录了程序化 outcome，真实性由轨迹生产者保证。
- 真实证据仅有一份可复现的本地 MCP stdio 协议集成轨迹（确定性非 LLM 客户端、合成只读任务）及合成数据；没有生产轨迹、第三方厂商日志或真实 LLM Agent 样本，不能据此推断生产成功率或性能。
- 1.0 表示接口、格式与判定行为的兼容性承诺，不表示已获得生产效果证明。
- 生成 manifest 的预期来自当前引擎，只能用于后续回归对比，不等于独立人工标注；真实语料仍需人工审查预期结果。approved/reviewer 只是审查声明，工具无法证明审查确实发生。
- seeded 生成器覆盖 10 类受控场景和时间扰动；`probe` 只对单个 stop 的给定线性网格做 schedule-only 扫描。尚未实现通用任意事件序列生成、自动失败缩小、live replay 或分布式轨迹合并。
- 已支持嵌套 stop/resume；多 session、多 Agent 和分布式时钟合并仍需后续扩展。
- Desktop/MCP 适配器只覆盖文档化白名单；完整 MCP 模式处理已知协议消息并记录审计账本，未知消息仍严格拒绝。尚未验证真实第三方厂商日志。
- 报告不含当前时间，重复检查同一输入会得到字节一致的 JSON。

## 验收与路线

- 实际验收命令、退出码和测试结果：[docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)
- 设计依据与事实/假设边界：[docs/DESIGN.zh-CN.md](docs/DESIGN.zh-CN.md)
- 1.0 兼容性承诺：[docs/COMPATIBILITY.md](docs/COMPATIBILITY.md)
- 版本变更记录：[CHANGELOG.md](CHANGELOG.md)
- 后续路线：[ROADMAP.md](ROADMAP.md)
- 安全约束：[SECURITY.md](SECURITY.md)

## 开发

```bash
python -m unittest discover -s tests -v
```

项目以 MIT 许可证公开于 <https://github.com/KlldYKG/PreemptTrace>，当前版本为 **Stable 1.0.0**。稳定版承诺覆盖接口、格式和判定语义，不扩大真实证据边界。
