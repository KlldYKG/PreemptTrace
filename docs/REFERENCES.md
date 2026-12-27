# 参考项目与借鉴机制

## 查阅范围与日期说明

- **机制摘要实际查阅日期：2026-12-27。** 查阅对象是本次任务中提供的项目背景与参考机制摘要。
- 本次实现遵守“不访问网络”约束，**没有联网打开或实时核验下列仓库**，因此不填写 star 数，不宣称核验其最新功能。
- 下列仓库链接用于后续人工核验；表中只记录本项目实际采用的思想，不复制这些项目的代码。

| 项目 | 仓库链接 | 借鉴机制及在 PreemptTrace 中的落地 |
|---|---|---|
| Hypothesis | https://github.com/HypothesisWorks/hypothesis | 性质测试思想：0.2 已实现受控场景的 seeded 时序扰动和可保存 manifest；通用事件序列生成与自动缩小仍属后续 |
| Schemathesis | https://github.com/schemathesis/schemathesis | 契约配置、可复现失败、基线和 CI 报告；落地为版本化 JSON 契约、事件证据和 baseline diff |
| OpenTelemetry | https://github.com/open-telemetry/opentelemetry-specification | 统一事件 ID、时间戳、结构化字段与可移植轨迹；落地为 JSONL 通用字段和稳定报告 |
| Temporal | https://github.com/temporalio/temporal | 确定性回放边界与不重复真实副作用；MVP 只重排记录时间，不执行真实动作 |
| OSWorld | https://github.com/xlang-ai/OSWorld | 程序化 outcome 校验与完整运行口径；落地为 outcome 事件及分开的延迟/成功率指标，不复制桌面任务 |

这些参考不代表上述项目为 PreemptTrace 背书，也不代表已完成逐项功能对比。创新性仍按 `DESIGN.zh-CN.md` 中的可验证假设表述。
