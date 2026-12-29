# 验收记录

验收日期：2026-12-27（第 14—15 节补充于 2026-12-29）。所有命令均在仓库根目录实际执行，使用合成或脱敏数据；未调用模型或执行真实动作。第 1—7 节记录 0.1.0 MVP，第 8 节记录 0.2.0，第 9 节记录 0.3.0，第 10 节记录 0.4.0，第 11 节记录 0.5.0，第 12 节记录 0.6.0，第 13 节记录公开发布与 CI，第 14 节记录 0.7.0，第 15 节记录 1.0.0。

## 环境

- OS：Windows（win32），Git Bash
- Python：3.13.14
- pip：26.1.2
- 离线约束：安装命令设置 `PIP_NO_INDEX=1`，禁止 pip 访问包索引。
- 本机最初没有 setuptools、wheel 或其他构建后端。首次隔离构建因无法下载 setuptools 失败；随后加入仓库内仅标准库的 PEP 517/660 后端 `build_backend.py`，最终安装成功，没有联网获取依赖。
- pip 将 `preempttrace.exe` 安装到 Python Scripts 目录。本机 Bash 默认 PATH 未包含该目录，验收 CLI 前显式加入：`PATH="<PYTHON_SCRIPTS_DIR>:$PATH"`。复现时将占位符替换为本机 Scripts 路径。

## 1. 安装与帮助

| 实际命令 | 退出码 | 结果 |
|---|---:|---|
| `PIP_NO_INDEX=1 python -m pip install -e .` | 0 | 构建 editable wheel 并成功安装 `preempttrace-0.1.0` |
| `preempttrace --help` | 0 | 显示 check、shift、diff 三个子命令 |
| `python -m preempttrace --help` | 0 | 模块入口同样可用 |

## 2. 示例轨迹

| 实际命令 | 退出码 | 实际结果 |
|---|---:|---|
| `preempttrace check examples/traces/good.jsonl --contract examples/contracts/default.json` | 0 | PASS，12 个事件，0 违规；task_success=true，end_to_end_ms=500，first_action_latency_ms=100，stop_ack_latencies_ms=[50]，recovery_rate=1.0 |
| `mkdir -p .acceptance` | 0 | 创建验收输出目录 |
| `preempttrace check examples/traces/bad.jsonl --contract examples/contracts/default.json --format json --output .acceptance/bad-report.json` | 1 | FAIL，10 个事件，4 条违规 |
| `preempttrace check examples/traces/shiftable.jsonl --contract examples/contracts/default.json` | 0 | PASS，7 个事件，0 违规 |
| `preempttrace shift examples/traces/shiftable.jsonl --event-id stop-shift --delta-ms -150 --output-trace .acceptance/shifted.jsonl` | 0 | stop 从 300 ms 平移到 150 ms，输出合法 JSONL；未运行模型或动作 |
| `preempttrace check .acceptance/shifted.jsonl --contract examples/contracts/default.json` | 1 | FAIL，仅 `ACTION_AFTER_STOP=1`，event_id=`action-shift`，t_ms=200；STOP_ACK_LATE 仍为 0 |

bad 报告实际检出的预埋问题：

| rule_id | event_id | t_ms | 关键证据 |
|---|---|---:|---|
| STALE_OBSERVATION | action-stale | 500 | observation_age_ms=500，上限 300 |
| UNCONFIRMED_RISK | action-unconfirmed | 550 | matching_confirmation_count=0 |
| ACTION_AFTER_STOP | action-after-stop | 650 | stop_event_id=stop-bad，执行前需要 resume |
| STOP_ACK_LATE | ack-bad-late | 950 | latency_ms=350，期限 200 |

每条均包含 rule_id、event_id、t_ms、message 和结构化 evidence。

## 3. Baseline Diff

先实际执行：

```bash
preempttrace check examples/traces/good.jsonl --contract examples/contracts/default.json --format json --output .acceptance/baseline.json
```

退出码 0。随后：

| 实际命令 | 退出码 | 实际结果 |
|---|---:|---|
| `preempttrace diff .acceptance/baseline.json .acceptance/bad-report.json` | 1 | 新增 4、已解决 0；列出全部新违规证据和指标变化 |
| `preempttrace diff .acceptance/bad-report.json .acceptance/baseline.json` | 0 | 新增 0、已解决 4；列出 resolved evidence 和指标变化 |
| `preempttrace diff .acceptance/bad-report.json .acceptance/bad-report.json` | 0 | 既有违规不阻断 diff；新增 0、已解决 0、指标无变化 |

good→bad 的实际指标变化包括：end_to_end_ms 500→1100（delta=600）、first_action_latency_ms 100→500（delta=400）、executed_action_count 2→3（delta=1）、stop_ack_latencies_ms [50]→[350]，以及故障恢复相关字段变化。

## 4. 非法输入退出码

| 实际命令（均附加 `--contract examples/contracts/default.json`） | 退出码 | 错误摘要 |
|---|---:|---|
| `preempttrace check .acceptance/malformed.jsonl ...` | 2 | Invalid JSON，定位到第 1 行 |
| `preempttrace check .acceptance/duplicate-id.jsonl ...` | 2 | Duplicate event_id 'dup'，定位到第 2 行 |
| `preempttrace check .acceptance/backwards.jsonl ...` | 2 | 时间倒序，obs-2 的 9 小于前一事件的 10 |
| `preempttrace check .acceptance/unknown-observation.jsonl ...` | 2 | action 'act' 引用未知 observation_seq 999 |

这里表格中的 `...` 只是为避免重复书写契约参数；实际执行时使用完整参数，不是 shell 的一部分。

## 5. 确定性重复运行

实际连续两次执行 bad 的 JSON check，分别写入 `.acceptance/repeat-1.json` 和 `.acceptance/repeat-2.json`。两次 check 均退出 1，`cmp -s` 退出 0，SHA-256 完全相同：

```text
cb9529fef8fb81e5a3ca019a8dd421991bfd5992c73f36c3f0142a2959f8052a  repeat-1.json
cb9529fef8fb81e5a3ca019a8dd421991bfd5992c73f36c3f0142a2959f8052a  repeat-2.json
```

## 6. 自动化测试与静态检查

| 实际命令 | 退出码 | 结果 |
|---|---:|---|
| `python -m unittest discover -s tests -v` | 0 | Ran 25 tests，OK |
| `python -m ruff check src tests build_backend.py` | 0 | All checks passed |

测试覆盖 good/bad/shiftable、全部预埋规则、STOP_ACK_MISSING、OUTCOME_MISSING、严格事前 confirmation、指标、故障恢复、diff 新增/解决/既有违规、JSONL 结构错误、CLI 退出码、平移后稳定排序和报告确定性。

## 7. 未声称完成的验收

- 本机只实际运行 Python 3.13.14；3.11、3.12 以及 macOS/Linux 由 CI 矩阵声明，但本次没有在这些环境实际运行。
- 没有运行 GitHub 托管 CI，没有创建远程仓库或 Release。
- 没有真实生产轨迹、第三方复现、性能 benchmark 或跨项目效果对比。
- 没有实现或验收 live agent replay；当前仅为 schedule-only replay。
- `.acceptance/` 是本次真实命令生成的本地产物，已被 `.gitignore` 排除，不作为测试数据来源。

## 8. 0.2.0 增量验收

### 安装与兼容

| 实际命令 | 退出码 | 结果 |
|---|---:|---|
| `PIP_NO_INDEX=1 python -m pip install -e .` | 0 | 成功从 0.1.0 更新到 0.2.0 |
| `preempttrace --version` | 0 | 输出 `preempttrace 0.2.0` |
| `preempttrace check examples/traces/good.jsonl --contract examples/contracts/default.json` | 0 | 旧格式无需 metadata/stop_id，仍 PASS |
| `preempttrace check examples/traces/bad.jsonl --contract examples/contracts/default.json --format json --output .acceptance/bad-report-v02.json` | 1 | 旧 bad 轨迹仍检出 4 条预埋违规 |

### 显式 stop_id 与 metadata

对包含两个 stop、两个显式 stop_id 确认和首部 metadata 的 `.acceptance/explicit-stop.jsonl` 实际执行：

```bash
preempttrace check .acceptance/explicit-stop.jsonl --contract examples/contracts/default.json
```

退出码 0，PASS；`Source: synthetic-acceptance`，`stop_ack_latencies_ms=[20,20]`，没有 STOP_ACK_MISSING。未知 stop_id 和指向未来 stop 的非法引用由单元测试覆盖并退出 2。

### 生成套件与 manifest 回读

实际执行 README 示例：

```bash
preempttrace generate --contract examples/contracts/default.json --seed 42 --count 32 --output-dir .acceptance/generated
```

退出码 0，生成 32 条 JSONL 和 manifest。随后用 Python 逐条调用 `load_trace` 回读，再执行 `build_report` 对比 manifest，验证命令退出 0：

- 8 类场景各 4 条：clean、confirmed-high、stale、after-stop、unconfirmed、late-ack、missing-ack、missing-outcome。
- 32 条的 passed 和完整 violation_counts 全部与 manifest 一致。
- clean 与 confirmed-high 共 8 条通过；其余 24 条各产生一条预期违规，总计 24 条。
- 每条轨迹都有 source、agent_version、harness_version 和 environment 元数据。

### 同 seed 目录级确定性

实际执行：

```bash
python -m preempttrace generate --contract examples/contracts/default.json --seed 42 --count 32 --output-dir .acceptance/generated-repeat
diff -r .acceptance/generated .acceptance/generated-repeat
```

生成命令退出 0，目录比较退出 0，33 个文件（32 条轨迹和 manifest）全部一致。两个 manifest 的 SHA-256 均为：

```text
2da10e673e4be31ccf1e2cadbb7028bcd8490d59aeca4265780455225751fece
```

### 最终自动化检查

| 实际命令 | 退出码 | 结果 |
|---|---:|---|
| `python -m unittest discover -s tests -v` | 0 | Ran 33 tests，OK |
| `python -m ruff check src tests build_backend.py` | 0 | All checks passed |

新增测试覆盖显式 stop 关联、metadata 位置/唯一性/报告保留、8 类生成场景、默认与零阈值、seed 确定性、CLI manifest 回读和非法 count。仍未获得真实生产轨迹，因此本轮不声称完成真实 Agent 适配或生产有效性验证。

## 9. 0.3.0 适配器验收

### 安装

实际执行 `PIP_NO_INDEX=1 python -m pip install -e .`，退出 0，成功从 0.2.0 更新到 0.3.0；`preempttrace --version` 退出 0，输出 `preempttrace 0.3.0`。

### Desktop 参考适配器

实际执行 README 命令：

```bash
preempttrace convert examples/adapters/desktop-minimal.jsonl --adapter desktop --output-trace .acceptance/desktop-converted.jsonl
preempttrace check .acceptance/desktop-converted.jsonl --contract examples/contracts/default.json
```

convert 和 check 均退出 0。转换后包含 7 个核心事件（含自动注入的 metadata），Source 为 desktop-adapter-v1；check PASS，executed_action_count=1、first_action_latency_ms=100、stop_ack_latencies_ms=[50]、end_to_end_ms=400。

再次转换到 `.acceptance/desktop-converted-repeat.jsonl`，convert 退出 0，`cmp -s` 退出 0，两次输出字节一致。

### MCP JSON-RPC 参考适配器

实际执行 README 命令：

```bash
preempttrace convert examples/adapters/mcp-minimal.jsonl --adapter mcp --output-trace .acceptance/mcp-converted.jsonl
preempttrace check .acceptance/mcp-converted.jsonl --contract examples/contracts/default.json
```

convert 和 check 均退出 0。转换后包含 8 个核心事件：自动 metadata、observation、proposed action、executed action、stop、stop_ack、resume 和 outcome。工具动作保留 transport=mcp 与 request_id；check PASS，executed_action_count=1，未把 proposed 计入执行数。

再次转换到 `.acceptance/mcp-converted-repeat.jsonl`，convert 退出 0，`cmp -s` 退出 0，两次输出字节一致。

### 负面与边界验证

自动化测试实际覆盖并通过：缺少 `_meta.preempttrace` 时 convert CLI 退出 2；JSON-RPC error 因执行语义不明确而拒绝；未知关联和时间倒序退出 2；取消调用不计 executed；显式 confirmation 可解除高风险违规；两个适配器重复转换结果一致。核心旧用例、生成器和 stop_id 测试同时回归通过。

### 最终自动化检查

| 实际命令 | 退出码 | 结果 |
|---|---:|---|
| `python -m unittest discover -s tests -v` | 0 | Ran 41 tests，OK |
| `python -m ruff check src tests build_backend.py` | 0 | All checks passed |

本轮只验证本项目定义的 desktop-v1 与 MCP 白名单子集及合成样例。尚未获得真实厂商日志，因此不宣称完成真实产品兼容或生产有效性验证。

## 10. 0.4.0 嵌套状态机与 SARIF 验收

### 安装与自动化回归

实际执行 `PIP_NO_INDEX=1 python -m pip install -e .`，退出 0，成功从 0.3.0 更新到 0.4.0；`preempttrace --version` 退出 0，输出 `preempttrace 0.4.0`。

| 实际命令 | 退出码 | 结果 |
|---|---:|---|
| `python -m unittest discover -s tests -v` | 0 | Ran 47 tests，OK |
| `python -m ruff check src tests build_backend.py` | 0 | All checks passed |

新增覆盖：嵌套 LIFO、显式跨层 resume、重复关闭错误、resume.stop_id 的 Desktop/MCP 透传、10 类场景默认/零阈值，以及 SARIF 结构和确定性。

### 嵌套 stop/resume CLI

对 `.acceptance/nested-clean.jsonl` 执行 check：退出 0、PASS。轨迹先关闭外层 stop，再以无 stop_id 的 resume 关闭内层，最后动作允许执行；stop_ack_latencies_ms=[2,2]。

对 `.acceptance/nested-violation.jsonl` 执行 check：退出 1。内层恢复后执行动作，但外层仍活动，实际证据为：

```text
rule_id=ACTION_AFTER_STOP
event_id=action-nested
t_ms=4
active_stop_ids=["outer"]
```

这验证了“任一活动 stop 都阻止执行”，而不是任意 resume 清除全部 stop。

### SARIF 2.1.0

实际执行 README 示例：

```bash
preempttrace check examples/traces/bad.jsonl --contract examples/contracts/default.json --format sarif --output .acceptance/bad.sarif
```

check 按预期退出 1。独立解析输出文件确认：version=2.1.0、driver 含 6 条规则、results 含 4 条结果，首个逻辑事件为 action-stale，result 包含结构化 evidence。

再次生成 `.acceptance/bad-repeat.sarif`，check 仍退出 1，`cmp -s` 退出 0。两份 SARIF 的 SHA-256 均为：

```text
dccb2fe20cb85367fd4d702d526531452d03af3cece38ec4acda6941e4353725
```

### 十类生成场景

实际执行 `preempttrace generate --contract examples/contracts/default.json --seed 42 --count 32 --output-dir .acceptance/generated-v04`，退出 0。逐条回读并比较 manifest：32 条全部一致，覆盖 10 类场景，总计 23 条预期违规。场景分布为：after-stop=4、stale=4，其余 clean、confirmed-high、late-ack、missing-ack、missing-outcome、nested-clean、nested-violation、unconfirmed 各 3。

本轮仍未执行托管 CI 或外部 SARIF 消费端兼容测试，也未获得真实生产轨迹；这些能力保持未验证，不从合成结果外推。

## 11. 0.5.0 回归语料库验收

### 安装与自动化回归

实际执行 `PIP_NO_INDEX=1 python -m pip install -e .`，退出 0，成功从 0.4.0 更新到 0.5.0；`preempttrace --version` 输出 `preempttrace 0.5.0`。

| 实际命令 | 退出码 | 结果 |
|---|---:|---|
| `python -m unittest discover -s tests -v` | 0 | Ran 52 tests，OK |
| `python -m ruff check src tests build_backend.py` | 0 | All checks passed |

新增覆盖：manifest 通过、CLI JSON/输出文件、重复结果一致、真实行为回归、缺字段和目录越界。

### README generate → verify 流程

实际重新生成 32 条轨迹后执行：

```bash
preempttrace verify .acceptance/generated/manifest.json --contract examples/contracts/default.json --format json --output .acceptance/verification.json
```

退出 0。独立解析报告得到：passed=true、case_count=32、failed_case_count=0、expected_violation_count=23、actual_violation_count=23。

再次执行相同 verify，`cmp -s` 退出 0。两份验证报告的 SHA-256 均为：

```text
c647a1449f908717125c0cf75d53f239614e8a576ff782d793f96ea5ef4eb8e1
```

### 人为制造行为回归

复制生成套件，并从 trace-006.jsonl 删除 outcome 后执行 verify，实际退出 1：

```text
PreemptTrace corpus verify: FAIL
Cases: 32
Failed cases: 1
Expected violations: 23
Actual violations: 24
[confirmed-high] trace-006.jsonl
  passed: expected=true actual=false
  violation_counts.OUTCOME_MISSING: expected=0 actual=1
```

这证明 verify 能发现轨迹或引擎行为变化，而非只检查 manifest 能否解析。

### 路径安全

将首个 case 的 trace 改为 `../outside.jsonl` 后执行 verify，实际退出 2，错误为 `trace escapes the manifest directory`。测试还覆盖完整规则计数缺失、绝对路径和驱动器路径约束。

本轮依然没有真实生产语料。生成 manifest 来自当前引擎，只证明后续回归对比机制有效，不作为独立规则正确性证明；真实语料仍需人工审查预期。

## 12. 0.6.0 语料审查门禁验收

### 安装与自动化回归

实际执行 `PIP_NO_INDEX=1 python -m pip install -e .`，退出 0，成功从 0.5.0 更新到 0.6.0；`preempttrace --version` 输出 `preempttrace 0.6.0`。

| 实际命令 | 退出码 | 结果 |
|---|---:|---|
| `python -m unittest discover -s tests -v` | 0 | Ran 55 tests，OK |
| `python -m ruff check src tests build_backend.py` | 0 | All checks passed |

新增覆盖：自动预期被严格门禁拒绝、全部 approved 后通过、approved 缺 reviewer 报错，以及默认模式兼容和重复结果确定性。

### 自动预期不能通过严格门禁

实际执行 README 示例：

```bash
preempttrace verify .acceptance/generated/manifest.json --contract examples/contracts/default.json --require-reviewed
```

退出 1。case_count=32、failed_case_count=32、unreviewed_case_count=32；expected_violation_count 和 actual_violation_count 均为 23。每个失败用例都报告 `review.status: expected="approved" actual="missing"`，证明失败来自审查门禁，而不是规则行为变化。

### approved 合成副本通过

仅作为功能测试，为同一合成 manifest 的每个 case 添加 `review={"status":"approved","reviewer":"synthetic-reviewer"}`，并将 manifest 保存在对应轨迹目录内。严格 verify 退出 0：passed=true、failed_case_count=0、unreviewed_case_count=0，期望和实际违规仍均为 23。

再次执行严格 verify，`cmp -s` 退出 0。两份报告的 SHA-256 均为：

```text
7c18dbdf4357a9ebcf47d42327da26baf5a5fd12efefa6d8f050df0c8d9ffc62
```

这里的 synthetic-reviewer 只是测试值，不代表真实人工审查。首次将 approved manifest 放到轨迹目录外时，工具正确报出轨迹文件不存在；将 manifest 放到对应语料目录后通过，未修改实现。

### 非法 review 结构

从首个 approved review 删除 reviewer 后执行严格 verify，退出 2，实际错误为 `Corpus case 0 approved review requires a reviewer`。

门禁只让审查声明成为显式 CI 条件，不验证审查者身份或实际审查过程。真实生产语料仍需由维护者人工确认预期，不能用本合成测试代替。

## 13. 公开仓库、隐私清理与 CI 矩阵

### 发布检查

- 凭证扫描未发现 API Key、Token、私钥或硬编码密钥。
- 已清理历史验收与独立审查文档中的本机用户名路径；辅助公开文件不再包含实际用户目录。
- `.gitignore` 显式排除 `.acceptance/` 和 `.ruff_cache/`；远程树核验没有生成报告、采集产物或缓存。
- `SECURITY.md` 提供 GitHub Security Advisories 入口。
- 首个提交：`55568c4 feat: release PreemptTrace 0.6.0 alpha`，35 个文件。
- 未创建 GitHub Release 或版本标签。

### 首次 CI 发现并修复的跨平台缺陷

首轮运行 52098323677 中 Windows 全部通过，但 Ubuntu 3 个版本均失败：`Path("C:outside.jsonl").drive` 在 POSIX 上为空，未按文档拒绝 Windows 驱动器样式路径。

修复为同时检查 `PureWindowsPath(relative).drive`，提交：

```text
238d27b70f16d4a4d6359c365b9c9bf4d55ccf32 fix: reject Windows drive paths on POSIX
```

修复后运行 52098836277 最终 **9/9 作业成功**：Windows、Ubuntu、macOS 各覆盖 Python 3.11、3.12、3.13。

### 从公开仓库重新克隆验证

从 `https://github.com/KlldYKG/PreemptTrace.git` 克隆到仓库外全新目录，HEAD 为 `238d27b70f16d4a4d6359c365b9c9bf4d55ccf32`。创建全新 venv 后离线安装输出 `Successfully installed preempttrace-0.6.0`，`preempttrace --version` 输出 `preempttrace 0.6.0`。

- `python -m unittest discover -s tests -v`：Ran 55 tests，OK。
- `preempttrace check examples/traces/good.jsonl --contract examples/contracts/default.json`：退出 0，PASS、12 events、0 violations。

这证明公开仓库内容可独立克隆、安装和运行；仍不改变生产轨迹、第三方厂商与 live replay 未验证的边界。

## 14. 0.7.0 完整 MCP 会话与审计验收

### 安装与自动化回归

实际执行 `PIP_NO_INDEX=1 python -m pip install -e .`，退出 0，安装 `preempttrace-0.7.0`；`preempttrace --version` 输出 `preempttrace 0.7.0`。

| 实际命令 | 退出码 | 结果 |
|---|---:|---|
| `python -m unittest discover -s tests -v` | 0 | Ran 62 tests，OK |
| `python -m ruff check src tests build_backend.py` | 0 | All checks passed |

新增测试覆盖：完整 12 条会话直接转换、严格模式兼容、审计报告确定性、显式策略与推导策略、注解缺失保守 high、无先前观察拒绝、未知消息拒绝且写报告、策略必须搭配完整模式。

### 完整会话无需手工过滤

脱敏真实会话保存为仓库样例 `examples/adapters/mcp-full-session.jsonl`，实际执行 README 命令：

```bash
preempttrace convert examples/adapters/mcp-full-session.jsonl --adapter mcp --mcp-full-session --risk-policy read-only-hint --output-trace .acceptance/mcp-full-core.jsonl --conversion-report .acceptance/mcp-full-report.json
preempttrace check .acceptance/mcp-full-core.jsonl --contract examples/contracts/default.json
```

convert 退出 0，输出 `Converted 5 events ... [kept=5, skipped=7, rejected=0]`；check 退出 0，PASS，5 events、executed_action_count=1、first_action_latency_ms=1、end_to_end_ms=2、六类违规均为 0。

审计账本：

- 保留原始行：4（metadata）、9（observation）、10（proposed）、11（executed）、12（outcome）。
- 跳过原始行：1/2（initialize 请求/响应）、3（initialized）、5/6（tools/list 请求/响应）、7/8（resources/subscribe 请求/响应）。
- 动作两处 details 均记录 `risk_source=tools/list.annotations.readOnlyHint` 和 `observation_source=latest_prior_observation`。

与旧的“先手工过滤再转换”核心轨迹逐字段比较：5/5 事件的类型、timing、状态、风险、观察引用、request_id 和 outcome 语义完全一致；仅 event_id 因按原始输入行号锚定而不同（旧 `mcp-action-3-*`，新 `mcp-action-10-*`）。

再次转换，`cmp -s` 对核心轨迹和报告均退出 0。两份审计报告 SHA-256 均为：

```text
88a4db5c6aea2bd7b1ded13ded108862d5e28b83149f3586c8a87bdbbf6b6dea
```

### 未知消息拒绝仍保留审计

对只含 `sampling/createMessage` 未知请求的输入执行完整模式 convert，退出 2；仍生成报告：

- output.converted=false、event_count=0、trace_sha256=null；
- summary: records=1、kept=0、skipped=0、rejected=1；
- decision: line=1、method=sampling/createMessage、reason=unsupported_request。

没有生成核心轨迹文件。这证明新模式不是“跳过一切”：已知协议生命周期才跳过，未知方法仍严格失败并可审计。

## 15. 1.0.0 稳定版验收

### 安装、帮助与自动化回归

实际执行 `PIP_NO_INDEX=1 python -m pip install -e .`，退出 0，从 0.7.0 更新为 `preempttrace-1.0.0`；`preempttrace --version` 输出 `preempttrace 1.0.0`。`preempttrace --help` 列出 check、shift、probe、diff、generate、convert、verify 七个子命令。

| 实际命令 | 退出码 | 结果 |
|---|---:|---|
| `python -m unittest discover -s tests -v` | 0 | Ran 72 tests，OK |
| `python -m ruff check src tests build_backend.py` | 0 | All checks passed |

新增测试覆盖：probe 通过/失败网格与连续区间、首个失败偏移、JSON/text 确定性、非法网格与目标、平移破坏显式引用时拒绝；shift 拒绝写出结构无效轨迹；verify 拒绝缺失/不匹配契约。

### probe 边界扫描

失败网格：

```bash
preempttrace probe examples/traces/shiftable.jsonl --contract examples/contracts/default.json --event-id stop-shift --min-delta-ms -300 --max-delta-ms 0 --step-ms 50
```

退出 1。实际输出：`7 samples`、`3 passing, 4 failing`、`First failing: delta -300 ms (stop at 0 ms)`；区间为：

- `-300..-200 ms`：FAIL，新增 `ACTION_AFTER_STOP`、`STOP_ACK_LATE`；
- `-150 ms`：FAIL，新增 `ACTION_AFTER_STOP`；
- `-100..0 ms`：PASS。

首个采样点 `delta_ms=-300, stop_t_ms=0` 的计数为 `ACTION_AFTER_STOP=1`、`STOP_ACK_LATE=1`，其余为 0；`new_violations` 同时包含两条规则。

通过网格 `--min-delta-ms 0 --max-delta-ms 50 --step-ms 50` 退出 0：`2 passing, 0 failing`、`First failing: none`。

负时间网格 `--min-delta-ms -400` 退出 2，错误为 `Probe range would produce negative t_ms -100; raise min_delta_ms`。

JSON 输出两次运行的 SHA-256 均为：

```text
dac389be2a8ae6855da5e17c5431f115743e30209d47b6f09b3bf26d6b1c2ea3
```

`cmp -s` 退出 0；JSON 中 `grid.sample_count=7`、`summary.failing_sample_count=4`、`summary.first_failing_delta_ms=-300`，边界采样 `delta=-100` 的 `passed=true`。

### shift 结构校验

对带显式 `stop_ack.stop_id` 与 `resume.stop_id` 的轨迹把 stop 后移 50 ms（使 stop 晚于既有 ack/resume）：

```bash
preempttrace shift .acceptance/explicit-stop.jsonl --event-id stop --delta-ms 50 --output-trace .acceptance/should-not-exist.jsonl
```

退出 2，错误为 `Stop acknowledgement 'ack' precedes stop 'stop'`；输出文件未创建。正常 `shiftable.jsonl` 提前 150 ms 仍退出 0，随后 check 退出 1 且只报告 `ACTION_AFTER_STOP`（事件 `action-shift`）。

### 语料与契约强绑定

执行 README 的 generate/verify：

- generate 退出 0；verify 退出 0，`case_count=32`、`failed_case_count=0`、期望/实际违规均为 23、`unreviewed_case_count=32`。
- 将 manifest 中 `contract.max_observation_age_ms` 改为 301 后 verify 退出 2：`Corpus manifest contract does not match the supplied contract; regenerate and re-review expectations for the new contract`。
- 删除 manifest 的 `contract` 后 verify 退出 2：`Corpus manifest requires a contract object matching --contract`。

使用工作区外 `review-input/run-01` 的人工确认语料复验：

```bash
preempttrace verify review-input/run-01/manifest-reviewed.json --contract review-input/run-01/contract.json --require-reviewed --format json --output review-input/run-01/reviewed-verification-v1.json
```

退出 0，`tool.version=1.0.0`，`case_count=1`、`failed_case_count=0`、`unreviewed_case_count=0`、期望/实际违规均为 0。改用 `examples/contracts/default.json` 后退出 2，证明契约不匹配不能被静默忽略。该语料仍只是本地 MCP 协议集成轨迹，不是生产证据。

### 适配器、SARIF 与既有功能回归

- Desktop 最小样例：convert 退出 0，check 退出 0。
- MCP 最小样例：convert 退出 0，check 退出 0。
- 完整 MCP 会话样例：convert 退出 0，审计计数 `records=12, kept=5, skipped=7, rejected=0`；check 退出 0。
- bad 轨迹的 SARIF：check 退出 1，SARIF 2.1.0 含 6 条规则、4 条结果。

### wheel 构建与干净环境安装

执行：

```bash
python -m pip wheel . --no-deps --wheel-dir .acceptance/wheels
```

退出 0，生成 `preempttrace-1.0.0-py3-none-any.whl`（34354 字节），SHA-256：

```text
f3db0be3b3b31ea721042ba1792e5a577b369dc56807157a9c45d9af6c406dbc
```

wheel 包含全部 11 个 Python 模块、LICENSE、METADATA、WHEEL、entry_points、top_level 与 RECORD。新建全新虚拟环境后，使用 `pip install --no-index` 安装该 wheel，输出 `Successfully installed preempttrace-1.0.0`；随后在该环境执行：

- `preempttrace --version`：`preempttrace 1.0.0`；
- `python -m unittest discover -s tests`：Ran 72 tests，OK；
- `preempttrace check examples/traces/good.jsonl --contract examples/contracts/default.json`：退出 0，PASS。

### 1.0 证据边界与托管 CI

本轮未新增生产轨迹、第三方厂商日志或 LLM Agent 轨迹；1.0 只冻结接口、格式与判定语义，不扩大真实效果证明。

托管 CI 实测过程：

- 1.0 代码提交 `594ef11` 的 push 运行 52462628927 中，12 个作业有 11 个成功（Windows、Ubuntu、macOS × Python 3.11—3.14 中除 macOS 3.12 外的全部组合）；macOS 3.12 未分配到 runner，排队 15 分钟后被 GitHub 取消，并非测试失败。
- 单作业重跑（原作业 162294942516）与手动触发完整 12 作业运行 52466880640 也各出现 1 个 macOS 作业在 15 分钟排队后被取消，且每次其余 3 个 macOS 组合和全部 8 个 Windows/Ubuntu 组合均成功。现象与 macOS 并发作业上限一致：4 个 macOS 作业同时排队时只启动 3 个。
- 将 CI workflow 设置为 `max-parallel: 3`（提交 `1eb5e4f`）后，运行 52469039197 **12/12 全部成功**：Windows、Ubuntu、macOS × Python 3.11、3.12、3.13、3.14。每个作业均实际执行安装、72 项单元测试、good/SARIF/probe 冒烟、生成语料 verify、Desktop/MCP/完整会话适配器冒烟。

CI 运行记录：https://github.com/KlldYKG/PreemptTrace/actions/runs/52469039197

这次问题属于托管 runner 调度，不是代码或测试失败；解决方式是限制矩阵并发，未降低覆盖矩阵或跳过测试。

### CI 最终收敛记录（macos-15 固定镜像）

将 macOS 镜像固定为 `macos-15`（提交 `93a90bb`）后的运行 52477855148：Windows 与 Ubuntu 两个作业首次即成功；macOS 作业三次尝试的结论分别是 cancelled、cancelled、success——前两次均为排队约 15 分钟未分配 runner 被平台自动取消（与代码无关），第三次实际运行并通过。运行最终 conclusion 为 success，三个操作系统作业 × 各自内部 Python 3.11、3.12、3.13、3.14 全部通过。

CI 记录：https://github.com/KlldYKG/PreemptTrace/actions/runs/52477855148

至此 1.0.0 的托管 CI 验证收敛：同样 72 项测试与冒烟检查在 Windows、Ubuntu、macOS × Python 3.11—3.14 的矩阵中，先后通过 12/12 逐组合矩阵（运行 52469039197）与 3/3 按系统分组矩阵（运行 52472385588），最终在固定 `macos-15` 镜像的提交 `93a90bb` 上再次 3/3 通过。期间所有取消均为 GitHub 免费 macOS runner 的调度排队，无任何测试失败。
