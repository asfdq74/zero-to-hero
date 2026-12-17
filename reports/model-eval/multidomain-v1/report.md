# 多领域字符哈希逻辑回归 v1 评测报告

日期：2026-12-16

结论：**`char-linear-multidomain-v1` 通过冻结的全部效果、性能与稳定性门槛，`char-nb-ccsd-v2` 仍保留为 inactive 回退版本。**

## 1. 数据与训练口径

### 训练数据

| 数据集 | 来源与权限 | 原始规模 | 处理后的切分 |
| --- | --- | ---: | --- |
| Amazon 中文评论 | commit `0f4d140...`；上游仅限学术研究、禁止再分发 | 120,000 train / 3,000 valid / 3,000 test | train 去除冲突与重复后 117,434；valid 去除冲突和 train 重叠后 2,902；test 保留官方 3,000 条 |
| 中药电商评论 | HF revision `6b2b55d...`；README 声明 MIT 但无独立 LICENSE 文件，按非商业研究使用 | 234,879 行、259 个商品 | 排除 453 个冲突文本（11,775 行），相同文本去重为 187,314 条；按商品分组切成 train 127,166 / valid 30,051 / test 30,097 |
| CCSD | commit `f631821...`；Apache-2.0 与 research purposes 并存 | 6,000 行 | 既有 seed 42 切分：train 4,200 / valid 900 / test 900，仅作小比例回归锚点 |

中药数据的切分按 `product_id` 分组，三份集合之间没有相同文本；类别分布保持接近原始分布。原始文本、商品 ID、用户名、用户 ID、时间和来源文件字段均不进入仓库或模型 artifact。

### 模型与训练

- 后端：`char_linear`，模型类型 `char_hashed_logistic`。
- 特征：1–3 字符 n-gram，用 CRC32 哈希到 131,072 维，按唯一 bucket 数的平方根进行归一化。
- 输出：三分类 softmax，标签顺序为偏消极、中性、偏积极。
- 每轮采样 180,000 条：Amazon 45%、TCM 45%、CCSD 10%，每个域内三类等量采样。
- 学习率 0.45，按 `1/sqrt(epoch)` 衰减；seed 42；共训练 4 轮，仅用验证集选择权重。
- 选择公式：`0.4 * Amazon Macro-F1 + 0.4 * TCM Macro-F1 + 0.2 * CCSD Macro-F1`。
- 最佳 epoch：第 3 轮，验证集 Macro-F1 为 Amazon 0.7338、TCM 0.7526、CCSD 0.8059，综合分 0.75574。
- 正式 artifact：2,099,795 bytes，SHA-256 `12ba48a1e5bb77dd146ae927fab2982137e3ef0187b0670e7ebe860899ceefa7`。
- 训练和最终测试均未查看 CCSD test、Amazon test 或 TCM test 来决定权重；决策门槛在最终测试前写入 `decision_policy.json`。

## 2. 冻结门槛与结果

| 门槛 | 要求 | 实际 | 结果 |
| --- | --- | --- | --- |
| TCM 主盲测 Macro-F1 | >= 0.70 且比最佳基线高至少 0.05 | 0.7649；最佳基线 SnowNLP 0.5518，高 0.2131 | 通过 |
| TCM 主盲测 Accuracy | 不低于最佳基线 0.01 以上 | 0.8767；最佳基线 0.7467，高 0.1300 | 通过 |
| Amazon post-hoc Macro-F1 | >= 0.68，且比旧模型/SnowNLP 高至少 0.10 | 0.7466；旧模型 0.5286，SnowNLP 0.4954 | 通过 |
| Amazon Accuracy | >= 0.62 | 0.7470 | 通过 |
| CCSD 回归 Macro-F1 | >= 0.78 | 0.8423 | 通过 |
| smoke sanity | >= 0.80 | 0.8222（6 条） | 通过 |
| P95 延迟 | <= 5 ms | 0.141 ms（TCM 30,097 条） | 通过 |
| 峰值 RSS | <= 150 MiB | 69.2 MiB | 通过 |
| 加载时间 | <= 2,000 ms | 30.142 ms | 通过 |
| artifact 大小 | <= 25 MiB | 约 2.00 MiB | 通过 |

## 3. 主盲测：TCM 30,097 条

TCM test 是按商品分组、去冲突文本后的未查看留出集，行标签分布为偏消极 4,286、中性 4,515、偏积极 21,296。

| 指标 | SnowNLP 0.12.3 | `char-nb-ccsd-v2` | `char-linear-multidomain-v1` |
| --- | ---: | ---: | ---: |
| Accuracy | 0.7467 | 0.4747 | **0.8767** |
| Macro-F1 | 0.5518 | 0.4249 | **0.7649** |
| 偏消极 F1 | 0.5690 | 0.3845 | **0.7085** |
| 中性 F1 | 0.2026 | 0.3016 | **0.6219** |
| 偏积极 F1 | 0.8837 | 0.5887 | **0.9642** |
| P50 延迟 | 3.819 ms | 0.082 ms | **0.046 ms** |
| P95 延迟 | 13.877 ms | 0.267 ms | **0.141 ms** |
| 峰值 RSS | 424.5 MiB | 79.9 MiB | **69.2 MiB** |

新模型 95% 分层 bootstrap 置信区间：Accuracy `[0.8735, 0.8800]`，Macro-F1 `[0.7587, 0.7711]`。

### 新模型逐类指标

| 类别 | Precision | Recall | F1 | Support |
| --- | ---: | ---: | ---: | ---: |
| 偏消极 | 0.7317 | 0.6867 | 0.7085 | 4,286 |
| 中性 | 0.6119 | 0.6321 | 0.6219 | 4,515 |
| 偏积极 | 0.9617 | 0.9668 | 0.9642 | 21,296 |

混淆矩阵（行真实、列预测）：

| 真实 \ 预测 | 偏消极 | 中性 | 偏积极 |
| --- | ---: | ---: | ---: |
| 偏消极 | 2,943 | 1,205 | 138 |
| 中性 | 978 | 2,854 | 683 |
| 偏积极 | 101 | 605 | 20,590 |

积极类样本占比高，因此 Accuracy 会被积极类拉高；上线验收重点仍是 Macro-F1 与三类 F1。新模型相较旧模型三类均有明显提升，其中中性 F1 从 0.3016 提升到 0.6219。

## 4. Amazon post-hoc 对照

Amazon test 曾在 `char-nb-ccsd-v2` 外部盲测中查看过，本轮只作为 post-hoc 对照，不参与训练或选择。

| 指标 | SnowNLP 0.12.3 | `char-nb-ccsd-v2` | `char-linear-multidomain-v1` |
| --- | ---: | ---: | ---: |
| Accuracy | 0.5720 | 0.5367 | **0.7470** |
| Macro-F1 | 0.4954 | 0.5286 | **0.7466** |
| 偏消极 F1 | 0.6664 | 0.6027 | **0.7706** |
| 中性 F1 | 0.1316 | 0.4418 | **0.6518** |
| 偏积极 F1 | 0.6882 | 0.5412 | **0.8173** |

新模型 95% 置信区间：Accuracy `[0.7317, 0.7623]`，Macro-F1 `[0.7309, 0.7618]`。相比上一版盲测的 0.5286 Macro-F1，提升 0.2180。

## 5. CCSD 回归与 smoke sanity

| 数据集 | 指标 | SnowNLP | 旧 `char-nb-ccsd-v2` | 新 `char-linear-multidomain-v1` |
| --- | --- | ---: | ---: | ---: |
| CCSD test 900 | Macro-F1 | 0.3848 | **0.8647** | 0.8423 |
| smoke test 6 | Macro-F1 | — | 0.8222 | 0.8222 |

新模型在 CCSD 回归集上比专门训练的旧模型低 0.0224，但仍高于 0.78 的回归门槛，且三类 F1 均高于 0.82；smoke 6 条保持 0.8222，仅作为明显短句未整体失真的 sanity gate，不作为总体指标。

## 6. 性能与环境

- 主机：Ubuntu 24.04.4 LTS，Linux `7.0.0-1017-azure` x86_64，2 vCPU，836 MiB RAM，Python 3.12.3。
- 每个评测数据集启动独立进程，模型加载后预热 1 次，再顺序评测；生产服务未修改。
- TCM 30,097 条：load 30.142 ms，P50 0.046 ms，P95 0.141 ms，load 后 RSS 60.4 MiB，稳定 RSS 64.7 MiB，峰值 69.2 MiB。
- Amazon 3,000 条：load 34.585 ms，P95 0.194 ms，峰值 39.1 MiB。
- CCSD 900 条：load 29.631 ms，P95 0.076 ms，峰值 37.7 MiB。

## 7. 问题、决策与解决思路

| 问题 | 决策 / 解决思路 | 证据 |
| --- | --- | --- |
| 22 领域微博 RAR 加密且 Zenodo 要求联系作者 | 经用户确认改用公开可下载的中药三分类数据；不尝试破解密码 | 方案 B 确认；数据来源与哈希见 `training_data_manifest.json` |
| 中药数据同文不同标签、相同文本跨商品重复 | 先排除 453 个冲突文本（11,775 行），再按唯一文本去重，最后按商品分组做 70/15/15 切分 | TCM 原始 234,879 → 去重 187,314；三集合文本无重叠 |
| Amazon 训练集和验证集也含冲突标签与重叠文本 | 训练集排除冲突并去重；验证集额外移除与训练集重叠文本；官方测试集保持原样用于对照 | Amazon train 120,000 → 117,434；valid 3,000 → 2,902 |
| 新模型可能偏向高频积极类 | 每轮按域和类别均衡采样；主指标使用 Macro-F1，并同时报告 Accuracy 和三类 F1 | TCM test 积极类占 70.8%，Macro-F1 0.7649 |
| 旧模型在外部域只有 0.4249/0.5286 Macro-F1 | 用 1–3 字符 n-gram 哈希逻辑回归替代朴素贝叶斯，不引入线上新依赖 | Amazon Macro-F1 提升到 0.7466；TCM 提升到 0.7649 |
| 最终测试被调参污染 | 训练配置只由验证集选择，`decision_policy.json` 在最终测试前冻结；Amazon 明确标为 post-hoc | `decision_policy.json`、`evaluation_summary.json` |
| 大模型或第三方依赖撑爆 836 MiB 主机 | 使用纯 Python 流式哈希推理，artifact 约 2 MB；实测峰值 RSS 69.2 MiB、P95 0.141 ms | Linux 原始指标 |
| 旧版本回退 | 保留 `char-nb-ccsd-v2` artifact 与数据库记录为 inactive；迁移提供 downgrade | `0003_activate_char_linear_multidomain_v1.py` |

## 8. 适用边界

- 中药评论标签来自平台好评/中评/差评，并非人工语义金标准；数据领域窄，许可证只有 README/元数据声明 MIT，没有独立 LICENSE 文件，因此按非商业研究与作品集评测使用，不能宣称商业使用许可。
- Amazon 上游数据仅允许学术研究、禁止重新分发；仓库不保存原始评论。
- TCM 主盲测在最终评测前未查看，但从本轮之后已成为已查看基准；后续再调参时需要用新的独立留出集确认。
- CCSD 回归较旧模型略降，说明混合域训练优化了跨域泛化，但不再专门拟合口语扰动分布。
- 延迟与 RSS 来自单进程 warm inference，不含 HTTP、数据库、脱敏和并发流量。

## 9. 复现与证据

- `decision_policy.json`：最终测试前冻结的模型、数据与门槛；
- `training_data_manifest.json`：三套数据切分的行数、标签分布和 SHA-256；
- `evaluation_summary.json`：本次最终评测的机器可读指标；
- `backend/scripts/prepare_model_training_data.py`、`backend/scripts/train_char_linear.py`、`backend/scripts/evaluate_models.py`：数据准备、训练与评测；
- `backend/artifacts/char-linear-multidomain-v1.json`：正式模型 artifact；
- `backend/migrations/versions/0003_activate_char_linear_multidomain_v1.py`：数据库激活与回退。
