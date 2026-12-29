# ROADMAP

## MVP 0.1（已完成）

- [x] 严格 JSONL 轨迹与版本化 JSON 契约
- [x] 六条确定性规则、结构化证据和指标
- [x] stop schedule-only timing shift
- [x] 新增/已解决违规 baseline diff 与指标变化
- [x] 三条合成轨迹、单元测试和本机验收记录

## 0.2（本轮增量）

- [x] stop_ack 可选 stop_id 精确关联，旧顺序匹配保持兼容
- [x] 首部 metadata：来源、Agent/harness 版本和环境口径
- [x] seeded 八场景生成器、generate CLI 和带实际预期结果的 manifest
- [x] 默认阈值与零阈值回归、manifest 回读和确定性测试

## 0.3（本轮增量）

- [x] Desktop JSONL 参考适配器和可运行合成样例
- [x] MCP JSON-RPC 白名单适配器：tools/call、成功响应、取消、资源更新和 preempttrace/* 控制扩展
- [x] 风险与观察引用显式化；无法证明执行语义的 JSON-RPC error 拒绝转换
- [x] convert CLI、转换后核心复验和字节级确定性测试

## 0.4（本轮增量）

- [x] 嵌套 stop 活动栈；无 stop_id 的 resume 按 LIFO 关闭最近 stop
- [x] resume.stop_id 支持关闭指定活动 stop，其余 stop 继续阻止执行
- [x] 生成器扩展到 10 类场景，覆盖嵌套通过与违规轨迹
- [x] check 支持确定性 SARIF 2.1.0，保留规则、事件位置、证据和 trace 指纹

## 0.5（本轮增量）

- [x] 可长期保存的 manifest 回归语料格式与 verify CLI
- [x] 逐用例比较 passed 和六类违规计数，列出期望/实际差异
- [x] manifest 严格校验、安全相对路径解析和目录越界拒绝
- [x] 通过、行为回归、损坏输入与确定性测试

## 0.6（本轮增量）

- [x] manifest case 可选 review.status/reviewer 结构
- [x] verify --require-reviewed 严格审查门禁
- [x] 未审查用例差异、未审查计数和 approved/reviewer 结构校验
- [x] 默认开发回归兼容及严格门禁确定性测试

## 0.7（本轮增量）

- [x] 完整 MCP 会话转换模式：显式处理 initialize、tools/list、resources/subscribe、标准通知与响应
- [x] 每条输入消息生成 kept/skipped/rejected 决策及原因
- [x] `--risk-policy read-only-hint` 显式策略：按工具注解推导风险，观察序号取最近先前观察
- [x] 拒绝时仍可写出审计报告，未知方法和无法证明执行语义的错误继续拒绝
- [x] 使用真实脱敏的 12 条 stdio 会话作为仓库回归样例，无需手工预过滤

## 下一阶段：真实轨迹适配

1. 用真实桌面 Agent 和 MCP 产品日志校准并扩充参考适配器，保持核心模型中立。
2. 用真实但脱敏的事故轨迹验证规则语义，记录误报与漏报，不把合成指标当作生产效果。
3. 扩展多 session、多 Agent 和分布式时钟语义；嵌套 stop/resume 已在 0.4 落地。

## 后续：性质测试与回放

1. 从十类场景扩展到更通用的事件顺序与时序生成，并实现失败用例自动缩小；当前只支持 seeded 时间扰动和可保存 manifest。
2. 引入轨迹 schema 迁移工具和契约版本迁移测试。
3. 研究 live agent replay：模型配置、工具响应、随机种子、外部状态快照和副作用沙箱缺一不可。
4. 在独立沙箱中探索机器人仿真轨迹，不直接连接真实执行器。

## 明确暂不计划

- 模型排行榜、通用 GUI 任务成功率 benchmark。
- 静态权限/密钥扫描或编码任务回归功能。
- 在未实现完整录制与隔离前宣称支持真实 Agent 行为重放。
