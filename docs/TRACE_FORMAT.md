# 轨迹与报告格式

## JSONL 通用约束

- UTF-8，一行一个 JSON 对象；空行忽略。
- 每条事件必须有非空字符串 `event_id`、受支持的 `type`、非负整数 `t_ms`。
- `event_id` 全局唯一；文件中的 `t_ms` 必须非递减。
- 时间单位统一为毫秒，表示同一逻辑会话内的相对时间，不要求 Unix 时间戳。
- 未识别的额外字段会保留，便于生产者扩展；缺少必需字段或字段类型错误退出 2。
- 不允许空轨迹、重复 observation seq、未知引用或引用未来观察。

## 事件字段

| type | 必需字段（除通用字段外） | 说明 |
|---|---|---|
| `observation` | `seq` | 非负整数且会话内唯一；动作通过 seq 引用观察 |
| `action` | `name`, `status`, `risk`, `observation_seq` | status 为 proposed/executed/cancelled；risk 为 low/high |
| `interrupt` | `kind` | stop/correction/goal_change；MVP 的 stop 规则只处理 kind=stop |
| `stop_ack` | 无；可选 `stop_id` | 有 stop_id 时精确匹配指定 stop；否则按时间顺序匹配 |
| `resume` | 无；可选 `stop_id` | 无 stop_id 时按 LIFO 关闭最近活动 stop；显式 stop_id 关闭指定活动 stop |
| `confirmation` | `action_id` | 指向 action event_id；高风险执行必须严格早于执行时间 |
| `fault` | 无 | event_id 作为故障标识 |
| `recovery` | `fault_id` | 必须引用已有且时间不晚于 recovery 的 fault |
| `outcome` | `success` | 布尔值；多个 outcome 时指标取最后一个 |
| `metadata` | `source`；可选 `agent_version`, `harness_version`, `environment` | 最多一条且必须是首个事件；记录来源与运行口径，字符串不能为空 |

高风险确认示例：确认指向计划执行的 action ID，允许该 action 事件在文件中晚于 confirmation 出现。

```jsonl
{"event_id":"confirm-1","type":"confirmation","action_id":"action-1","t_ms":50}
{"event_id":"action-1","type":"action","name":"save","status":"executed","risk":"high","observation_seq":1,"t_ms":100}
```

上例省略了完整轨迹所需的其他事件，只展示关联方式。

## 显式 stop 关联与元数据

带 `stop_id` 的 stop_ack 必须引用已知 stop，且不得早于该 stop。引擎优先使用精确关联；只有未带 stop_id 的确认才参与旧式顺序匹配。

元数据示例：

```jsonl
{"event_id":"meta","type":"metadata","source":"synthetic-generator:seed=42","agent_version":"generated-agent-v1","harness_version":"preempttrace-generator-v1","environment":"schedule-only","t_ms":0}
```

报告会在 `trace.metadata` 中保留该对象；没有元数据的旧轨迹对应值为 `null`。metadata 也参与规范化轨迹哈希和事件计数。

`preempttrace generate` 使用 seed 生成十类场景及时间扰动，manifest 记录契约、场景、通过状态和引擎实际计算的违规计数。相同版本、契约和 seed 可复现；它不是通用随机事件序列生成器，也尚未实现失败用例自动缩小。

`preempttrace verify MANIFEST --contract CONTRACT` 将每个 JSONL 重新加载并检查，逐项比较 `passed` 和六类规则的 `expected_violation_counts`。任何差异都会进入 mismatches 并使命令退出 1；全部一致退出 0。manifest 必须是 schema_version=1.0，cases 非空且每条包含完整规则计数。manifest 必须包含 `contract` 对象且与传入的 `--contract` 所有字段完全一致，缺失或不一致均退出 2；更换契约后必须重新生成并重新审查预期，不能复用旧预期。trace 只能是相对 manifest 目录的安全路径；绝对路径、驱动器路径、符号链接或 `..` 导致的目录逃逸均退出 2。生成器的预期来自当前引擎，真实语料应由人工审查后再长期保存。

严格审查门禁通过 `verify --require-reviewed` 启用。每个 case 必须包含 `review: {"status":"approved","reviewer":"..."}`；缺失或其他状态会产生 review.status mismatch 并退出 1，approved 缺 reviewer 或 review 类型损坏退出 2。报告包含 review_required、每用例 review 和 unreviewed_case_count，不记录审查时间以保持确定性。默认 verify 不强制该字段，便于开发回归；审查声明本身不构成实际人工审查的证据。

## 违规对象

```json
{
  "rule_id": "ACTION_AFTER_STOP",
  "event_id": "action-shift",
  "t_ms": 200,
  "message": "Executed action occurs while at least one stop remains active",
  "evidence": {
    "stop_event_id": "stop-shift",
    "active_stop_ids": ["stop-shift"],
    "resume_required_before_action": true
  }
}
```

`STOP_ACK_MISSING` 锚定 stop 事件；`OUTCOME_MISSING` 锚定轨迹最后事件，并在 evidence 中说明缺失类型。

## 嵌套 stop/resume

每次 stop 都将 event_id 压入活动栈。无 stop_id 的 resume 关闭最近的活动 stop；带 stop_id 时可关闭栈中指定 stop，其他 stop 保持活动。executed action 在活动栈非空时违规，证据中的 `active_stop_ids` 保留全部尚未关闭的 stop。显式关闭不存在或已关闭的 stop 会退出 2；没有 stop_id 且当前无活动 stop 的 resume 保持旧行为，不额外报错。

## 报告稳定性

JSON 报告包含 schema/tool 版本、完整契约、事件数、规范化轨迹 SHA-256、通过状态、违规、各规则计数和指标。它不包含绝对输入路径或当前时间。规范化轨迹使用排序字段、紧凑 JSON 和 LF 换行，因此同一事件内容的哈希与格式化空白无关。

`check --format sarif` 输出 SARIF 2.1.0：driver 包含全部六条规则，每个 result 包含 ruleId、error level、事件逻辑位置、t_ms、结构化 evidence 和 trace/event 指纹；run.properties 保留契约、指标与违规计数。通过轨迹的 results 为空数组，退出码语义与 JSON/text 相同。当前已测试结构、字段和确定性，未宣称完成所有外部 SARIF 消费端兼容验证。

## shift 输出

`preempttrace shift` 只接受 stop interrupt，要求位移后时间非负。输出使用规范化 JSONL，并按新 `t_ms` 稳定排序；因此 stop 可以合法跨过原本相邻的动作。该操作不修改动作内容、不生成新事件，也不重新运行 Agent。

排序结果会再次经过完整结构校验。若平移使显式带 `stop_id` 的 `stop_ack`/`resume` 早于对应 stop、破坏事件唯一性或使 metadata 不再位于首位，命令退出 2 且不写出输出文件。对于不带 `stop_id` 的旧式确认，stop 后移可能让其不再匹配并产生 `STOP_ACK_MISSING`；这属于契约判定而不是结构错误。

## probe 时序边界扫描

```bash
preempttrace probe TRACE --contract CONTRACT --event-id STOP_ID \
  --min-delta-ms N --max-delta-ms N --step-ms N \
  [--format text|json] [--output PATH]
```

`probe` 对单个已记录 stop 的位移网格逐点执行与 `shift` 相同的 schedule-only 平移和契约检查。网格从 `min_delta_ms` 开始、步长 `step_ms` 为正整数、包含不超过 `max_delta_ms` 的最后一个点；最多 1001 个采样点。`min_delta_ms` 导致负时间、目标不是 stop、任一平移产生结构无效轨迹或 `min > max` 均退出 2。

每个采样点记录：`delta_ms`、`stop_t_ms`、`passed`、完整六类 `violation_counts`，以及相对原轨迹的 `new_violations` / `resolved_violations`（按 `(rule_id, event_id)` 出现次数做多重集合差，每项含 `rule_id`、`event_id`、`t_ms`）。完整证据可对相应位移执行 `shift` 后再 `check`。报告还包含原始 stop 时间、原始通过状态、`summary`（采样数、通过/失败数、首个失败偏移与 stop 时间）和稳定排序的 `samples`。

JSON 报告 `schema_version=1.0`，不写入当前时间；文本报告按连续区间汇总通过/失败及新增规则。退出码：0 表示所有采样点通过，1 表示至少一个采样点失败，2 表示输入错误。`probe` 不重新运行模型，也不自动缩小失败轨迹或生成新的动作序列。

## Desktop 适配器输入

`preempttrace convert INPUT --adapter desktop --output-trace OUTPUT` 接受 UTF-8 JSONL。每条记录必须有唯一字符串 `id`、非负整数 `t_ms` 和以下白名单 `kind`：

| 输入 kind | 核心事件 | 额外必需字段 |
|---|---|---|
| screenshot | observation | seq |
| action | action | name, status, risk, observation_seq |
| user_stop / correction / goal_change | interrupt | 无 |
| stop_ack | stop_ack | 可选 stop_id |
| resume | resume | 可选 stop_id |
| confirmation | confirmation | action_id |
| fault / recovery | fault / recovery | recovery 需要 fault_id |
| outcome | outcome | success |
| metadata | metadata | source，及可选版本/环境字段 |

没有 metadata 时会注入 `source=desktop-adapter-v1`。未支持的 kind、时间倒序或转换后的未知引用均退出 2。该格式是本项目定义的 desktop-v1 参考格式，不声称直接兼容任意 CUA 产品日志。

## MCP JSON-RPC 适配器输入

`preempttrace convert INPUT --adapter mcp --output-trace OUTPUT` 的每条输入记录包含 `t_ms` 和 `message`，message 必须是 JSON-RPC 2.0 对象。

### 默认严格白名单

默认模式只接收 `tools/call`、成功 result、`notifications/cancelled`、`notifications/resources/updated`、`preempttrace/*` 和核心事件映射。`tools/call` 必须在 `params._meta.preempttrace` 中显式提供 `risk` 和 `observation_seq`；适配器不根据工具名猜风险。未筛选的完整 MCP 会话默认会退出 2。

### 完整 MCP 会话模式

使用 `--mcp-full-session` 后，`initialize`、`tools/list`、`resources/list`、`resources/subscribe`、`ping` 请求/响应，以及 `notifications/initialized`、`notifications/progress`、`notifications/message` 和列表变化通知会作为已知协议消息显式跳过，不会生成核心事件。`tools/list` 响应同时登记工具注解供策略使用。未知请求、通知、无主响应或未知取消仍拒绝，不静默忽略。

工具字段有两种显式策略：

| 策略 | 风险 | observation_seq |
|---|---|---|
| 默认 `--risk-policy explicit` | 必须由 `_meta.preempttrace.risk` 提供 | 必须由 `_meta.preempttrace.observation_seq` 提供 |
| `--risk-policy read-only-hint` | 优先 inline `_meta`；否则按最近 `tools/list`：`readOnlyHint=true` 为 low，其余包括缺失注解均保守为 high | 优先 inline `_meta`；否则取最近一个先前 observation 的 seq；没有先前观察则拒绝 |

`preempttrace/*` 是本项目约定的扩展命名空间，不是 MCP 官方标准控制方法。高风险确认必须引用最终 executed action ID。tools/call 的错误 response 仍拒绝，因为失败响应本身无法证明真实副作用是否已发生；取消的待处理调用映射为 cancelled，不计为 executed。

### 转换审计报告

`--conversion-report PATH` 写出确定性 JSON，包含 `mode`、`risk_policy`、输入 SHA-256、输出 converted/trace_sha256/event_count、kept/skipped/rejected 计数和每条消息的决策账本。每个 decision 包含 `line`、`t_ms`、`message_kind`、`method`、`request_id`、`action`、`reason` 和 `event_ids`；工具调用还记录风险与观察序号来源。

成功转换时 `converted=true`。若某条消息被拒绝且指定了报告路径，CLI 仍退出 2，但写出 `converted=false` 且末条决策为 rejected 的报告。完整会话的核心事件 ID 按原始输入行号锚定，因此与先手工过滤再转换得到的 ID 不同；规则语义和 timing 可逐项等价。

真实脱敏样例 `examples/adapters/mcp-full-session.jsonl` 含 12 条消息，完整模式结果为 kept=5、skipped=7、rejected=0。当前完整模式覆盖文档化标准生命周期子集，不代表已兼容所有 MCP 扩展或真实厂商日志。
