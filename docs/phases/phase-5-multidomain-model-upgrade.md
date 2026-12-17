# 阶段 5：多领域模型升级与上线

> 归档说明：模型评测页面、离线训练/评测脚本与评测报告已按要求从产品主线移除；本文件仅保留历史模型选择与上线记录。
> 状态：训练、冻结评测、代码与迁移已完成；正式结果见 [多领域评测报告](../../reports/model-eval/multidomain-v1/report.md)。

## 1. 背景与目标

上一版 `char-nb-ccsd-v2` 在 CCSD 内部测试上 Macro-F1 为 0.8647，但在首次 Amazon 中文外部盲测中只有 0.5286。本阶段目标是利用可合法获取的外部训练数据训练新模型，在不增加线上重型依赖的前提下提高跨域泛化，并保留旧模型作为回退。

原计划的 22 领域微博数据经核验为加密 RAR5，Zenodo 说明需联系作者，公开仓库无快照。经用户确认改为方案 B：使用 Amazon 中文评论与中药电商评论作为主要训练数据，加小比例 CCSD train 作为回归锚点。

## 2. 数据与防泄漏处理

| 数据集 | 原始规模 | 处理与切分 | 权限边界 |
| --- | ---: | --- | --- |
| Amazon 中文评论 | 120,000 train / 3,000 valid / 3,000 test | train 去冲突与重复后 117,434；valid 去冲突和 train 重叠后 2,902；test 保留官方 3,000 条 | 上游仅限学术研究，禁止再分发和商用 |
| 中药电商评论 | 234,879 行，259 个商品 | 排除 453 个冲突文本（11,775 行），相同文本去重为 187,314 条；按商品分组切分为 127,166 / 30,051 / 30,097 | README 声明 MIT 但无独立 LICENSE 文件，按非商业研究使用 |
| CCSD | 6,000 行 | seed 42 分层切分为 4,200 / 900 / 900 | Apache-2.0 与 research purposes 并存，原始行不入库 |

中药数据处理只保留评论文本与标签。用户名、用户 ID、商品 ID、时间、来源文件不进入训练 JSONL 或模型 artifact。所有源文件固定字节数与 SHA-256，详细切分与标签分布见 `training_data_manifest.json`。

## 3. 模型与选择

- 新后端：`char_linear`，类型 `char_hashed_logistic`。
- 特征：1–3 字符 n-gram，CRC32 哈希到 131,072 维，按唯一 bucket 数平方根归一化。
- 训练：每轮 180,000 条，Amazon 45% / TCM 45% / CCSD 10%，域内三类均衡采样。
- 训练参数：初始学习率 0.45，按 `1/sqrt(epoch)` 衰减，seed 42，共 4 轮。
- 选择指标只来自验证集：`0.4*Amazon Macro-F1 + 0.4*TCM Macro-F1 + 0.2*CCSD Macro-F1`。
- 最佳权重为第 3 轮：验证集 Macro-F1 Amazon 0.7338、TCM 0.7526、CCSD 0.8059，综合分 0.75574。
- 正式 artifact：2,099,795 bytes，SHA-256 `12ba48a1e5bb77dd146ae927fab2982137e3ef0187b0670e7ebe860899ceefa7`。

## 4. 预注册门槛与实际结果

所有门槛在最终测试前写入 `decision_policy.json`。

| 项目 | 门槛 | 实际结果 | 结论 |
| --- | --- | --- | --- |
| TCM 主盲测 Macro-F1 | >= 0.70 且高于最佳基线 0.05 | 0.7649；最佳基线 0.5518 | 通过 |
| TCM 主盲测 Accuracy | 不低于最佳基线 0.01 以上 | 0.8767；最佳基线 0.7467 | 通过 |
| Amazon post-hoc Macro-F1 | >= 0.68 且高于旧模型/SnowNLP 0.10 | 0.7466 | 通过 |
| Amazon Accuracy | >= 0.62 | 0.7470 | 通过 |
| CCSD 回归 Macro-F1 | >= 0.78 | 0.8423 | 通过 |
| smoke sanity | >= 0.80 | 0.8222 | 通过 |
| P95 延迟 | <= 5 ms | 0.141 ms | 通过 |
| 峰值 RSS | <= 150 MiB | 69.2 MiB | 通过 |
| 加载时间 | <= 2,000 ms | 30.142 ms | 通过 |
| artifact 大小 | <= 25 MiB | 2.00 MiB | 通过 |

TCM 主盲测三类 F1：偏消极 0.7085、中性 0.6219、偏积极 0.9642；95% 置信区间 Accuracy `[0.8735, 0.8800]`、Macro-F1 `[0.7587, 0.7711]`。Amazon post-hoc Macro-F1 从上一版 0.5286 提升到 0.7466；CCSD 回归较专门训练的上一版低 0.0224，但高于门槛。

## 5. 问题、决策与解决思路

| 问题 | 决策 / 解决思路 | 验收证据 |
| --- | --- | --- |
| 22 领域微博 RAR 加密且需联系作者 | 不破解，经用户确认切换到可公开下载的中药三分类数据 | 方案 B 确认与数据 manifest |
| 中药评论同文不同标签、重复文本跨商品 | 先排除全部冲突文本，再按唯一文本去重，最后按商品分组切分 | 234,879 → 187,314；三个 split 文本无重叠 |
| Amazon 训练/验证数据存在冲突、重复和 split 重叠 | train 排除冲突并去重；valid 额外移除与 train 重叠文本；官方 test 保持原样用于 post-hoc | Amazon 120,000 → 117,434；valid 3,000 → 2,902 |
| 类别不均衡与领域数据量不同 | 按域和类别均衡采样，主指标用 Macro-F1，同时保留 Accuracy、逐类 F1、混淆矩阵 | TCM 积极类占 70.8%，新模型 Macro-F1 0.7649 |
| 旧模型跨域效果差 | 用哈希字符逻辑回归替代朴素贝叶斯，线上保持纯 Python 推理 | Amazon 0.5286 → 0.7466；TCM 0.4249 → 0.7649 |
| 大依赖挤占 836 MiB 主机 | 训练器只在离线使用标准库；Parquet 解析放在 `requirements-train.txt`，线上不安装 PyArrow | 峰值 RSS 69.2 MiB，P95 0.141 ms |
| 直接在最终测试上调参 | 配置仅用验证集选择；先写 `decision_policy.json` 再运行最终测试；Amazon 明示为 post-hoc | `decision_policy.json`、`evaluation_summary.json` |
| 新后端不在数据库 CHECK 约束内 | 新迁移扩展 `model_versions_backend_check` 允许 `char_linear`，不新建或删除表字段 | `0003_activate_char_linear_multidomain_v1.py` |
| 新模型异常时需要回退 | 保留旧 artifact 和模型记录为 inactive；downgrade 恢复旧活跃模型、默认版本和数据库约束 | 迁移 downgrade 与集成测试 |
| 评测器读取含 Unicode 行分隔符的 JSONL | 改为只按文件换行迭代，避免一条 JSON 被拆成多行 | 新增回归测试 |

## 6. 上线内容

- 新增 `backend/textlab/features.py`、`backend/textlab/models/char_linear.py`，并注册 `char_linear` 后端。
- 新增数据准备、训练与兼容评测脚本，以及 14 项相关单元测试。
- 新 artifact 纳入 Git；原始评论和训练中间文件不提交。
- 新增迁移 `0003_activate_char_linear_multidomain_v1`：
  - 扩展 `model_versions.filter backend` 约束；
  - 将 SnowNLP 指标更新为同一 TCM 留出集基线；
  - 写入并激活 `char-linear-multidomain-v1`；
  - 将 `analysis_items.model_version` 默认值更新为新版本；
  - 保留 `char-nb-ccsd-v2` 为 inactive，downgrade 可恢复。
- 前端模型页增加 `char_linear` 后端标签，E2E 和集成测试更新为新活跃模型。

## 7. 边界

- TCM 标签来自平台好评/中评/差评，且数据许可证只有声明，结果限定为非商业研究与作品集展示。
- TCM 留出集在最终评测后已查看；以后调参必须使用新的未查看数据做最终确认。
- 延迟和 RSS 来自单进程 warm inference，不代表并发 API 吞吐。
- smoke 仅 6 条，只用于 sanity gate，不作为总体准确率。
