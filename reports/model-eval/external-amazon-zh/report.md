# 独立外部盲测：Amazon 多语言评论中文测试集

日期：2026-12-16

结论：**CCSD 内部 Macro-F1 0.8647 不能外推到电商评论域。** 当前 `char-nb-ccsd-v2` 在首次独立外部盲测中取得 Accuracy 0.5367、Macro-F1 0.5286；SnowNLP 0.12.3 为 Accuracy 0.5720、Macro-F1 0.4954。轻量模型的 Macro-F1 高 0.0332，但 Accuracy 低 0.0353，且两类模型都未达到可直接作为通用情感服务宣传的效果水平。

## 1. 数据集与盲测协议

- 数据集：`Multilingual Sentiment Datasets` 中文测试集，派生自 `amazon_reviews_multi` 中文评论。
- 固定版本：仓库 commit `0f4d140251eda600db2be6ecd8f92dce454be2b7`。
- 源 CSV：3,000 条，三类各 1,000 条，547,674 bytes，SHA-256 `5e44c1335c36d5694dc50bff125d0a0c0d4b869968c06fa54ef43606767acce3`。
- 标签映射：`negative -> 偏消极`、`neutral -> 中性`、`positive -> 偏积极`。
- 文本长度：最短 18、最长 833、平均 51.95、P95 132 个字符。
- 数据质量审计：3,000 条中有 2,998 个唯一文本；2 组重复文本均为“中性/偏积极”冲突标签，涉及 4 行。官方结果保留全部 3,000 行，另用剔除这 4 行的 2,996 条做敏感性检查。
- 模型状态：沿用线上 `char-nb-ccsd-v2` 产物，SHA-256 `3446639528e32eff1e840d06628b0cc2d65bf4d65cced7df201625529933fb7e`；没有使用该测试集训练、选参、校准或修改阈值。
- 运行方式：在线上 2 vCPU / 836 MiB、Ubuntu 24.04.4、Python 3.12.3 Linux 主机上，每个模型单独启动新进程，顺序执行，1 次 warm-up 后测量全部样本；数据集通过内存传入，未在服务器落盘，未重启或修改生产服务。
- 不确定性：按真实标签分层 bootstrap，2,000 次重采样，seed 42，报告 95% 百分位置信区间。

许可边界：聚合仓库的 `LICENSE` 为 Apache-2.0（11,357 bytes，SHA-256 `c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4`），但上游 Amazon Reviews Multi 条款仅限学术研究，禁止转售、重新发布和商业使用。记录的 Amazon 条款 URL 在 2026-12-16 返回 HTTP 404，Hugging Face 数据集卡与 TensorFlow Datasets 镜像保留了同一限制。因此结果仅用于研究和作品集评测，原始评论行不提交到仓库，也不构成商业使用授权。

## 2. 官方 3,000 条测试结果

| 指标 | SnowNLP 0.12.3 | `char-nb-ccsd-v2` | 观察 |
| --- | ---: | ---: | --- |
| Accuracy | **0.5720** [0.5593, 0.5840] | 0.5367 [0.5193, 0.5533] | SnowNLP 高 0.0353 |
| Macro-F1 | 0.4954 [0.4825, 0.5092] | **0.5286** [0.5105, 0.5461] | 轻量模型高 0.0332 |
| 偏消极 F1 | **0.6664** | 0.6027 | SnowNLP 更高 |
| 中性 F1 | 0.1316 | **0.4418** | 轻量模型明显更高 |
| 偏积极 F1 | **0.6882** | 0.5412 | SnowNLP 更高 |
| P50 延迟 | 4.919 ms | **0.110 ms** | 轻量模型快约 44.7 倍 |
| P95 延迟 | 18.704 ms | **0.421 ms** | 轻量模型低约 97.7% |
| 模型加载时间 | 2,573.941 ms | **75.702 ms** | 轻量模型低约 97.1% |
| load 后 RSS | 407.6 MiB | **50.0 MiB** | 轻量模型低约 87.7% |
| 评测后稳定 RSS | 407.2 MiB | **50.5 MiB** | 轻量模型低约 87.6% |
| 峰值 RSS | 408.4 MiB | **56.7 MiB** | 轻量模型低约 86.1% |

### 分类别指标

| 类别 | SnowNLP Precision | SnowNLP Recall | SnowNLP F1 | 轻量模型 Precision | 轻量模型 Recall | 轻量模型 F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 偏消极 | 0.5558 | 0.8320 | 0.6664 | 0.4952 | 0.7700 | 0.6027 |
| 中性 | 0.4903 | 0.0760 | 0.1316 | 0.4790 | 0.4100 | 0.4418 |
| 偏积极 | 0.5994 | 0.8080 | 0.6882 | 0.7301 | 0.4300 | 0.5412 |

### 混淆矩阵

`char-nb-ccsd-v2`，行是真实标签，列是预测标签：

| 真实 \ 预测 | 偏消极 | 中性 | 偏积极 |
| --- | ---: | ---: | ---: |
| 偏消极 | 770 | 178 | 52 |
| 中性 | 483 | 410 | 107 |
| 偏积极 | 302 | 268 | 430 |

SnowNLP 0.12.3：

| 真实 \ 预测 | 偏消极 | 中性 | 偏积极 |
| --- | ---: | ---: | ---: |
| 偏消极 | 832 | 32 | 136 |
| 中性 | 520 | 76 | 404 |
| 偏积极 | 145 | 47 | 808 |

## 3. 解读

- SnowNLP 的分数阈值天然偏向二分类，中性 Recall 只有 0.0760；它在偏消极和偏积极上更好，但不能可靠识别中性。
- `char-nb-ccsd-v2` 让中性 Recall 提升到 0.4100，因此 Macro-F1 更高；代价是三类边界仍不稳定。真实中性评论有 48.3% 被判成偏消极，真实积极评论有 30.2% 被判成偏消极。
- 从跨类错误看，`char-nb-ccsd-v2` 更适合需要中性类的宏平均任务，SnowNLP 更适合只关心明显正负极性且允许放弃中性的二分类流程；两者都不能直接当作通用中文商品评论准确率。
- 轻量模型的速度和内存优势在更长文本分布上仍然成立，峰值 RSS 仍不到服务器内存的 7%，但效果差距才是当前主要瓶颈。

## 4. 去冲突敏感性检查

| 视图 | 行数 | `char-nb-ccsd-v2` Accuracy | `char-nb-ccsd-v2` Macro-F1 | SnowNLP Accuracy | SnowNLP Macro-F1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 官方视图 | 3,000 | 0.5367 | 0.5286 | 0.5720 | 0.4954 |
| 去冲突敏感性视图 | 2,996 | 0.5374 | 0.5293 | 0.5728 | 0.4960 |

两组结论几乎一致，说明 4 条冲突标签没有驱动总体结果；官方视图仍然是主报告口径。

## 5. 问题、决策与解决思路

| 问题 | 决策 / 解决思路 | 证据 |
| --- | --- | --- |
| CCSD 测试集已被 v1/v2 复用，不能继续作为独立留出集 | 选择领域、长度和标注来源都不同的电商评论中文测试集；不训练、不调参、不改阈值，直接评测线上产物 | 固定 commit 与源 CSV SHA-256；模型 artifact 哈希未变化 |
| 上游许可证比聚合仓库更严格 | 不把原始评论提交到仓库；脚本只从固定 URL 校验并重建临时 JSONL，报告明确研究/非商用边界 | `amazon_multilingual_zh_test_manifest.json` |
| 测试集存在同文不同标签 | 主指标保留官方 3,000 行；额外生成剔除全部 4 条冲突行的敏感性视图并比较结论 | `test.jsonl` 与 `test_clean.jsonl` 的确定性哈希和两份指标 |
| 三类样本均衡，Accuracy 会掩盖中性类失败 | 同时报告 Accuracy、Macro-F1、逐类 P/R/F1、混淆矩阵与分层 bootstrap 95% 置信区间 | 四份 `*_test*_linux.json` |
| 只看 CCSD 容易把同分布提升误当通用能力 | 明确披露外部盲测的明显回落，并把当前结果定位为泛化缺口证据，不写进“通用准确率”宣传 | CCSD Macro-F1 0.8647 对 Amazon 中文 Macro-F1 0.5286 |
| 看到测试结果后继续调参会造成二次污染 | 本次先保留为首次外部盲测记录；后续改进只用外部 train/valid 或新的开发集，最终确认使用尚未查看的新测试集 | 本报告日期与固定指标作为时间边界 |
| 共享主机单次延迟可能受负载影响 | 每个模型独立新进程顺序执行并预热 1 次，同时记录 load、P50/P95/max 和 RSS；不把单次延迟当成并发容量 | 平台、负载和原始 JSON 一并留存 |

## 6. 适用边界与后续工作

- 标签来自 Amazon 1/3/5 星映射，不等同于人工语义标注；评分与文本情绪存在固有噪声。
- 数据是电商评论且包含最长 833 字符的长文本，不能外推到微博、金融、医疗或所有中文短文本。
- 本轮是首次外部盲测，测试集从本轮后已不再是未查看的留出集；不能在同一测试集上调参后仍称为 untouched holdout。
- 延迟和内存来自单进程 warm inference，未覆盖并发 API、数据库、脱敏和网络开销。
- 现有前端与数据库中的模型指标仍是 CCSD 内部结果；本轮没有修改数据库结构、迁移、生产服务或线上展示，避免把外部指标写成已发布的在线验收值。
- 下一步应使用外部 `train/valid` 或新的开发集处理中性类与极性混淆，再以另一套未查看的独立测试集（例如 22 领域微博人工标注数据）做确认。

## 7. 复现

仅校验且不写文件：

```powershell
cd backend
python scripts\prepare_amazon_multilingual_test.py --verify-only
```

生成本地临时评测文件（不要提交原始评论）：

```powershell
python scripts\prepare_amazon_multilingual_test.py --output-dir $env:TEMP\textlab-amazon-zh-eval
python scripts\evaluate_models.py `
  --dataset $env:TEMP\textlab-amazon-zh-eval\test.jsonl `
  --backend char_nb `
  --artifact artifacts\char-nb-ccsd-v2.json `
  --version char-nb-ccsd-v2 `
  --output $env:TEMP\textlab-amazon-zh-eval\char_nb.json
python scripts\evaluate_models.py `
  --dataset $env:TEMP\textlab-amazon-zh-eval\test.jsonl `
  --backend snownlp `
  --output $env:TEMP\textlab-amazon-zh-eval\snownlp.json
```

敏感性视图将 `test.jsonl` 替换为 `test_clean.jsonl`。本次正式指标在 Linux 上以等价的内存校验与评测流程执行，结果保存在本目录四份 JSON 中。

## 8. 证据文件

- `amazon_multilingual_zh_test_manifest.json`：数据版本、许可证边界、源 CSV 哈希、重复审计和视图哈希；
- `char_nb_ccsd_v2_test_linux.json`、`snownlp_0_12_3_test_linux.json`：官方 3,000 条指标、置信区间、延迟与 RSS；
- `char_nb_ccsd_v2_test_clean_linux.json`、`snownlp_0_12_3_test_clean_linux.json`：2,996 条敏感性视图；
- `backend/scripts/prepare_amazon_multilingual_test.py`、`backend/scripts/evaluate_models.py`：复现与评测实现；
- `backend/tests/test_external_evaluation.py`：标签映射、冲突审计、哈希校验、指标和 bootstrap 测试。
