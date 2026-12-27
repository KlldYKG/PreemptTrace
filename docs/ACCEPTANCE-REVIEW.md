# PreemptTrace 独立只读验收审查

- 审查日期：2026-12-27
- 审查对象：当前工作区 `PreemptTrace/`，版本 0.3.0
- 审查方式：独立验收，不采信既有验收结论；除本文档外，未修改生产代码、测试、样本或验收标准。
- 最终结论：**GO**

## 1. 环境与只读隔离

实际环境为 Windows / Git Bash、Python 3.13.14。新建干净 venv，初始包列表只有 `pip==26.1.2`。安装时设置 `PIP_NO_INDEX=1`，禁止访问包索引；测试设置 `PYTHONDONTWRITEBYTECODE=1`。

为避免改写项目内样本和既有验收产物，在工作区独立目录 `.preempttrace-review-20261227-1402/` 中创建 venv 和 `run/`。从当前项目安装源码；README 中的相对路径命令在 `run/` 下执行，使用当前项目复制的 examples/tests。所有报告、平移轨迹、非法输入和生成套件均写入该独立目录。

复现安装：

```bash
python -m venv .preempttrace-review-20261227-1402/venv
# 将 venv/Scripts 加入 PATH；在 PreemptTrace 项目目录执行：
PIP_NO_INDEX=1 python -m pip install -e .
preempttrace --help
python -m pip list --format=freeze
```

实际结果：安装退出 0；`--help` 退出 0，列出 check、shift、diff、generate、convert；安装后环境只有 `pip==26.1.2` 和 `preempttrace==0.3.0`。

## 2. 必测项结果总表

| ID | 验收项 | 状态 | 复现命令与实际输出摘要 |
|---|---|---|---|
| R01 | 本地 Python CLI、无网络/LLM 运行依赖 | **PASS** | `PIP_NO_INDEX=1 python -m pip install -e .` 退出 0；干净环境只新增 preempttrace。`pyproject.toml` 为 `dependencies=[]`，构建后端 `requires=[]`。 |
| R02 | 干净环境安装与帮助 | **PASS** | `preempttrace --help` 退出 0，五个子命令可用；无 setuptools 或第三方包被安装。 |
| R03 | 全部单元测试 | **PASS** | `python -m unittest discover -s tests -v`：实际 `Ran 41 tests in 0.288s`，`OK`，退出 0。 |
| R04 | good 示例 | **PASS** | `preempttrace check examples/traces/good.jsonl --contract examples/contracts/default.json`：退出 0，`PASS`、12 events、0 violations，recovery_rate=1.0。 |
| R05 | bad 示例与四类预埋违规 | **PASS** | `preempttrace check examples/traces/bad.jsonl --contract examples/contracts/default.json --format json --output .acceptance/bad-report.json`：退出 1；STALE_OBSERVATION、ACTION_AFTER_STOP、STOP_ACK_LATE、UNCONFIRMED_RISK 各 1，均含 event_id/t_ms/evidence。 |
| R06 | STOP_ACK_MISSING | **PASS** | 对仅含 observation/stop/outcome 的自建轨迹执行 check：退出 1，`STOP_ACK_MISSING: 1`，event_id=stop、t_ms=10。 |
| R07 | OUTCOME_MISSING | **PASS** | 对仅含 observation 的自建轨迹执行 check：退出 1，`OUTCOME_MISSING: 1`，task_success=null，证据含 missing_event_type=outcome。 |
| R08 | shift 前后与诚实边界 | **PASS** | 原 shiftable check 退出 0；`preempttrace shift ... --event-id stop-shift --delta-ms -150 ...` 退出 0并输出 `Schedule-only replay: no model or real action was executed.`；平移后 check 退出 1，仅 ACTION_AFTER_STOP=1。 |
| R09 | diff 新增违规 | **PASS** | `preempttrace diff .acceptance/baseline.json .acceptance/bad-report.json`：退出 1，New=4、Resolved=0，并输出各条证据及指标变化。 |
| R10 | diff 已解决与既有违规 | **PASS** | bad→good 退出 0，New=0、Resolved=4；bad→same bad 退出 0，New=0、Resolved=0、无指标变化。 |
| R11 | 所有 README 命令示例 | **PASS** | 安装/help、good、bad、shift、baseline/diff、generate、Desktop convert/check、MCP convert/check、开发测试均实际执行，退出码与 README 一致；详见第 3 节。 |
| R12 | 重复运行一致性 | **PASS** | bad JSON 两次 check 均退出 1，`cmp -s` 退出 0，两份 SHA-256 均为 `914f6c044b8991b0cd9308a4357f359358db48feb08a9da021f55a5ef3ad3f34`。同 seed 两次 generate 的目录比较退出 0，manifest 哈希均为 `6aecac05756de2f74980ce253d412afc943bafffb7397c868e88f3763f120f94`。 |
| R13 | 非法输入与退出码 | **PASS** | 畸形 JSON、重复 ID、时间倒序、未知观察引用、缺字段契约均退出 2，并输出具体错误；详见第 4 节。 |
| R14 | 静态网络/LLM/真实副作用审查 | **PASS** | 导入审计只见标准库和项目内模块；requests/urllib/httpx/aiohttp/socket/openai/anthropic/subprocess/Popen/pyautogui/ctypes/os.system/eval/exec 扫描均为 `No matches found`。文件写入仅用于用户指定报告、轨迹和生成目录。 |
| R15 | 凭证与敏感信息扫描 | **PASS（含 P3 观察）** | 私钥、AKIA、sk-*、api key/password/secret/bearer 赋值模式均为 `No matches found`。未发现凭证；发现一条本机用户名路径，记为 P3-01，不属于密钥或真实轨迹。 |
| R16 | README 定位、用户、场景、Non-goals 与实现一致 | **PASS** | 实际命令证明其输入是 JSONL/适配记录、输出为契约报告/diff；没有模型调用、桌面任务执行或配置/密钥扫描。schedule-only 和合成数据边界与代码行为一致。 |
| R17 | 不与 LoopDiff、AgentSentry、GUI 成功率基准混淆 | **PASS** | 源码仅做时序检查、时间表平移、报告 diff、合成生成和输入转换；未实现代码任务回归、静态权限扫描、GUI 环境或成功率榜单。README 的边界表与实际一致。 |
| R18 | 静态代码质量 | **PASS** | `python -m ruff check src tests build_backend.py`：`All checks passed!`，退出 0。 |

## 3. README 示例逐项执行记录

以下命令均在独立 `run/` 目录使用干净 venv 中的 `preempttrace` 执行：

| README 示例 | 实际退出码 | 输出摘要 |
|---|---:|---|
| `mkdir -p .acceptance` | 0 | 独立输出目录创建成功 |
| good check | 0 | PASS，0 violations |
| bad JSON check + `--output` | 1 | 4 条预埋违规，报告文件生成 |
| shift stop -150 ms | 0 | 300→150 ms，明确 schedule-only |
| shifted check | 1 | ACTION_AFTER_STOP=1，event_id=action-shift |
| good JSON check 生成 baseline | 0 | passed=true，violations=[] |
| baseline→bad diff | 1 | New=4、Resolved=0，含指标 delta |
| `preempttrace generate ... --seed 42 --count 32 ...` | 0 | 生成 32 条轨迹及 manifest |
| Desktop convert | 0 | 转换 7 events，Source=desktop-adapter-v1 |
| Desktop converted check | 0 | PASS，executed_action_count=1 |
| MCP convert | 0 | 转换 8 events，Source=mcp-jsonrpc-adapter-v1 |
| MCP converted check | 0 | PASS，proposed 未计入 executed |
| `python -m unittest discover -s tests -v` | 0 | 41 tests，OK |

README 未要求上述命令全部返回 0；bad、shifted check 和新增违规 diff 的预期退出 1 均被视为正确行为，而非验收工具故障。

## 4. 非法输入与退出码证据

| 输入 | 复现命令 | 退出码 | 实际错误摘要 |
|---|---|---:|---|
| 畸形 JSON | `preempttrace check .acceptance/malformed.jsonl --contract examples/contracts/default.json` | 2 | Invalid JSON，line 1 |
| 重复 event_id | `preempttrace check .acceptance/duplicate-id.jsonl --contract examples/contracts/default.json` | 2 | Duplicate event_id 'dup' at line 2 |
| 时间倒序 | `preempttrace check .acceptance/backwards.jsonl --contract examples/contracts/default.json` | 2 | obs-2: 9 < 10 |
| 未知观察引用 | `preempttrace check .acceptance/unknown-observation.jsonl --contract examples/contracts/default.json` | 2 | action 'act' references unknown observation_seq 999 |
| 契约缺字段 | `preempttrace check examples/traces/good.jsonl --contract .acceptance/invalid-contract.json` | 2 | 缺 max_observation_age_ms、require_outcome、stop_ack_deadline_ms |

这些非法输入均在独立验收目录新建，没有修改项目样本。

## 5. 静态安全审查

### 网络与 LLM

- `pyproject.toml` 没有运行依赖，构建依赖为空。
- Python 导入审计只有 argparse、json、pathlib、dataclasses、hashlib、random、zipfile 等标准库和项目内模块。
- 未发现网络客户端、socket、模型 SDK、子进程或动态代码执行。
- 离线干净安装和全部 CLI 示例均成功，未因缺少网络或 LLM 服务失败。

### 真实副作用

发现的写入点仅为：

- `report.py`：写用户指定报告；
- `replay.py`：写平移后 JSONL；
- `generator.py`：写生成轨迹与 manifest。

未发现鼠标/键盘控制、shell 命令、进程启动、系统配置修改或轨迹动作执行。`shift_stop()` 只复制事件、修改 `t_ms` 并稳定排序。

### 样本与敏感信息

good/bad 使用 save_file、read_file、click_old_button 等合成动作名；MCP 样例使用 `file:///synthetic.txt` 和文本 `synthetic`。未发现真实聊天、屏幕、凭证或生产标识。

## 6. 问题分级

### P0

无。

### P1

无。

### P2

无。

### P3

- **P3-01：历史验收文档保留本机用户名路径。** `docs/ACCEPTANCE.md` 的 PATH 示例原含 `/c/Users/<username>/...`（公开前已清理为占位符）。这不是凭证，也不影响运行，但公开仓库前建议改成占位符或参数化 Scripts 路径，降低环境信息暴露并提升文档可移植性。

## 7. UNTESTED / 不应据此宣称的能力

| 项目 | 状态 | 原因 |
|---|---|---|
| macOS、Linux 和 Python 3.11/3.12 实机运行 | **UNTESTED** | 本次只实际验证 Windows / Python 3.13.14；CI 配置存在不等于托管 CI 已通过。 |
| 真实生产轨迹与真实厂商 Desktop/MCP 日志 | **UNTESTED** | 当前只有合成样例，不能推导生产误报率、漏报率或厂商兼容性。 |
| live agent replay | **UNTESTED（未实现，且明确为后续能力）** | 当前只平移记录时间，不重新运行模型；README 没有宣称该能力。 |
| 真实 GUI 任务成功率、模型效果或性能排行 | **UNTESTED（Non-goal）** | 与项目定位无关，不作为 GO 的必测项。 |

## 8. 结论

**GO。**

理由：P0=0、P1=0，所有本次要求的必测项均 PASS。P3-01 是文档环境信息卫生问题，不阻断当前本地 MVP 验收。UNTESTED 项均未被 README 冒充为已验证能力。

无强制最小修复清单。公开发布前的非阻断建议仅为处理 P3-01，并补做跨平台 CI 与真实脱敏轨迹验证。
