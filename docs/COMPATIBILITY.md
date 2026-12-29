# 1.0 兼容性承诺

本文说明 PreemptTrace 1.0 对外的稳定接口。版本号遵循语义化版本：破坏兼容性的变更需要新的主版本；向后兼容的新增能力进入次版本；修复进入修订版本。

## 稳定接口

### 命令行

以下命令和已有参数在 1.x 中保持兼容：

- `check TRACE --contract CONTRACT [--format text|json|sarif] [--output PATH]`
- `shift TRACE --event-id STOP_ID --delta-ms N --output-trace PATH`
- `probe TRACE --contract CONTRACT --event-id STOP_ID --min-delta-ms N --max-delta-ms N --step-ms N [--format text|json] [--output PATH]`
- `diff BASELINE_REPORT CANDIDATE_REPORT [--format text|json] [--output PATH]`
- `generate --contract CONTRACT --seed N --count N --output-dir PATH`
- `convert INPUT --adapter desktop|mcp --output-trace PATH` 以及已有 MCP 选项
- `verify MANIFEST --contract CONTRACT [--require-reviewed] [--format text|json] [--output PATH]`

可以新增可选参数、可选格式或可选输出字段，但不能改变已有参数的含义。删除或重命名已有命令/参数需要主版本。

### 退出码

| 退出码 | 含义 |
|---|---|
| 0 | 命令成功；check/verify 通过；probe 所有采样时刻通过；diff 无新增违规 |
| 1 | 契约违规、发现新增违规、语料行为变化/审查门禁未通过、probe 至少一个采样时刻失败 |
| 2 | 输入、配置、路径、引用、时间顺序、参数或输出错误 |

### 轨迹格式

- JSONL，一行一个 JSON 对象；事件类型为 `observation`、`action`、`interrupt`、`stop_ack`、`resume`、`confirmation`、`fault`、`recovery`、`outcome`、`metadata`。
- 未知附加字段会被保留；新增可选字段属于次版本能力。删除字段、改变字段类型或改变已有规则语义需要新的轨迹/契约版本。
- 现有六条规则 ID 与判定语义保持稳定。新增规则必须由新契约或显式启用的方式控制，不能悄悄改变 1.0 契约的判定。

### 契约、报告和 manifest

- 契约 `contract_version` 为 `"1.0"`，字段为 `name`、`max_observation_age_ms`、`stop_ack_deadline_ms`、`require_outcome`。
- check JSON 报告、probe JSON 报告、diff 报告和 verify 报告的 `schema_version` 为 `"1.0"`；SARIF 输出使用 2.1.0。
- manifest `schema_version` 为 `"1.0"`；每条 case 必须包含完整六规则计数，并可选包含 `review`。manifest 的 `contract` 必须与 `verify --contract` 完全一致。
- 输出不包含当前时间或绝对输入路径；相同版本、相同输入产生字节一致的 JSON 报告。诊断文本可以改进，但不构成机器接口。

### 适配器

- Desktop `desktop-v1` 白名单和 MCP 严格白名单/完整会话模式已记录的输入消息保持兼容。
- 未知 MCP 请求、未知通知和无法证明执行语义的错误响应继续拒绝，不得在次版本中改为静默跳过。
- 新增已知协议方法或可选策略可以进入次版本，但必须显式记录在文档和审计账本中。

## 不保证稳定的内容

- `generate` 在相同版本、契约和 seed 下可复现，但不同版本可能改变生成轨迹与预期计数；这些是回归样例，不是数据格式承诺。
- 文本报告的具体排版、错误消息措辞和新增字段的顺序。
- 未记录在文档中的第三方私有日志格式；适配器只承诺白名单子集。
- Python 版本：1.0 的 CI 覆盖 3.11–3.14；CPython 3.15+ 可能可用但尚未验证。
- 性能上限：单条轨迹和 probe 网格只受内存与时间约束，probe 主动限制为最多 1001 个采样点。

## 1.0 不等于生产效果已被证明

1.0 表示接口、格式与判定行为稳定，不表示已有生产环境、第三方厂商日志或 LLM Agent 有效性证据。当前证据范围见 README 和 `docs/ACCEPTANCE.md`。

## 弃用流程

如需移除已有命令行参数或输入字段，至少提前一个次版本在 CHANGELOG 和文档中标记弃用；实际移除留到下一个主版本。
