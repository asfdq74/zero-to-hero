# 阶段 2：轻量模型与评测体系

> 状态：本阶段历史成果已完成；2026-12-17 起默认活跃模型由阶段 5 的多领域 v1 取代，详见 [阶段 5](phase-5-multidomain-model-upgrade.md)。
> smoke 合成数据仍不作为总体准确率或简历指标；本轮仅作为 v2 的通用域校准训练来源和进入正式测试前的 sanity gate，并在报告中单独披露。

## 1. 阶段目标

把“调用 SnowNLP 第三方库”升级为可复现、可比较、可追溯的模型工程：

- 明确 SnowNLP 基线的准确率、延迟与内存成本；
- 支持至少一个轻量候选模型；
- 用固定且许可证清晰的测试集比较效果；
- 记录模型版本、产物哈希、指标和硬件条件；
- 线上只加载一个活跃模型；
- 用户反馈只作为候选样本，不自动训练，也不包装成真实准确率。

## 2. 现状证据

- 改造前实现每次分析实例化 `SnowNLP(text).sentiments`；新适配器改为调用 `snownlp.sentiment.classify` 并按 0.6/0.4 映射三类标签。
- 在独立 Python 进程中，仅分析 22 字中文，最大 RSS 即达到 453,524 KiB（约 443 MiB）。
- 线上后端 `VmHWM` 约 441 MiB，`VmSwap` 约 475 MiB，说明模型页已大量换出到 Swap。
- 服务器总内存 836 MiB，不能安全地在线同时加载 SnowNLP 和第二个候选模型。
- 仓库没有标注集、评测脚本、模型版本字段或可复现指标。
- 没有证据证明 SnowNLP 在目标文本分布上的宏平均 F1、P95 或误判类型。

## 3. 关键决策

### 决策 1：先离线评测，再决定替换

先记录验收门槛，再在固定真实测试集与同规格 Linux 环境验证。候选通过后通过新迁移切换默认模型；未获生产迁移批准前，线上仍保持现状。不能因为内存更低就直接切换。

### 决策 2：线上一次只加载一个模型

`ModelRegistry` 启动时只加载当前活跃模型；每条分析项记录请求时的 `model_version`。模型切换通过发布配置或注册表完成，不在线并发加载两个模型。

### 决策 3：模型接口统一为 `predict(text) -> {score, label}`

- SnowNLP 适配器保留分数阈值映射；
- 轻量字符 n-gram 朴素贝叶斯已升级为可配置 n-gram 范围和 alpha 平滑系数的 JSON 产物，使用真实 train/validation 选择参数，并记录 artifact SHA-256；
- 后续可替换为量化 ONNX、FastText 或线性模型，而不改变 worker/API；
- 真实结果表明纯 Python 候选在三类口语扰动词料上同时满足效果、延迟和内存门槛，因此仓库默认模型切换为该候选。

### 决策 4：评测脚本同时测效果、延迟和内存

指标至少包括：

- 三类宏平均 F1、每类 Precision/Recall/F1；
- 混淆矩阵；
- P50、P95 推理延迟；
- Linux 下进程峰值 RSS（Windows 不支持 `resource` 时不伪造数值）；
- 模型产物大小、SHA-256、硬件和数据集版本。

### 决策 5：反馈只做候选数据

用户可标记“正确/错误”并提交修正标签，反馈按会话与条目唯一保存。看板只显示“用户反馈正确数/总数”，这是自选择样本，不能当真实准确率；也不会自动进入训练或测试集。

### 决策 6：smoke 与正式评测的边界

正式效果指标只来自 CCSD v1 固定测试集，不来自 smoke 数据。第一版候选通过 CCSD 测试后仍误判常见积极短句，因此把仓库已有 18 条训练 smoke 作为通用域校准样本加入 v2 训练，并用独立 6 条 smoke 测试集作为上线前 sanity gate。该迭代、权重和 CCSD 测试集复用均在报告中披露。

## 4. 问题、决策与解决思路

| 可能遇到的问题 | 决策 / 解决思路 | 验收证据 |
| --- | --- | --- |
| SnowNLP 首次加载内存约 443 MiB，换页后延迟抖动 | 在线上 836 MiB Linux 主机逐模型独立进程测量 load、P50/P95、稳定与峰值 RSS；候选必须同时通过效果、P95、RSS 门槛 | SnowNLP 峰值 407.6 MiB；v2 候选峰值 50.8 MiB、稳定 44.2 MiB |
| 没有许可证清晰的三分类标注数据 | 采用 CCSD v1（commit 固定、6000 条均衡三类）；记录源码 CSV/LICENSE SHA-256、标签映射与 split；仓库 LICENSE 为 Apache-2.0，README 同时标注 research purposes，因此只用于评测且不提交原始行 | `reports/model-eval/ccsd_v1_manifest.json`、`CCSD-LICENSE.txt`、`prepare_ccsd_dataset.py` |
| 轻量模型内存低但效果差或分布过拟合 | 先注册 F1 不降 0.02、峰值 RSS <=150 MiB、P95 不劣于 SnowNLP 的门槛；v1 通过 CCSD 测试却在通用短句抽查中误判，因此否决；v2 加入既有训练 smoke 校准并按验证集确定权重，再次通过全部门槛 | v1 保留为 superseded 审计报告；v2 CCSD macro F1 0.8647、smoke sanity 0.8222；默认模型只启用 v2 |
| 测试集泄漏或反复调参过拟合 | v1 的 CCSD 测试首次评估后因 OOD 失败被否决；v2 的权重仅用 CCSD 验证集与 smoke 选择，CCSD 测试复用作为 post-hoc re-evaluation 明确披露 | `decision_policy.json` 版本 2 写明时间顺序、候选变更和 reuse 限制 |
| 在线加载多个模型导致 OOM | 每个进程只保留一个活跃模型；评测在离线或 CI 中逐进程运行 | 线上 RSS/数据库 `model_version` 唯一活跃约束 |
| 模型文件被替换或损坏 | 注册表保存 `artifact_sha256`，加载轻量模型时校验；CI/发布阶段重建哈希 | 篡改产物的加载测试抛出 checksum mismatch |
| 模型版本与历史结果无法对应 | `analysis_items.model_version` 记录实际模型版本，响应和导出均带版本 | 数据库/API 结果可按版本汇总与追溯 |
| 不同模型的 label 映射不一致 | 统一 label 常量 `偏积极/中性/偏消极`，评测器按统一映射计算混淆矩阵 | 非法 label 在训练/评测前报错 |
| Windows 与 Linux 的内存结果不一致 | 使用可移植脚本结构，Unix 下用 `resource.getrusage`，Windows 缺失时输出 `null` 并注明未测 | 报告字段包含 platform 与 measurement availability |
| 用户反馈被误当整体准确率 | 页面命名为“用户反馈”，不称“模型准确率”；只统计当前会话反馈 | API 响应明确 `feedback_correct/feedback_total` |
| 新模型引入新依赖破坏低配服务器 | 先用纯 Python 适配器和轻量离线流程验证架构；候选依赖须做体积/许可/CPU 评估 | 依赖清单和离线 benchmark 报告 |

## 5. 脚本与正式产物

- `backend/scripts/prepare_ccsd_dataset.py`：下载 CCSD v1 与 LICENSE、校验固定 SHA-256、映射三类标签并按 seed 42 生成 4200/900/900 分层 JSONL；
- `backend/scripts/train_char_nb.py`：支持 `--alpha`、n-gram 范围、`--extra-input` 和 `--extra-weight`；
- `backend/scripts/evaluate_models.py`：逐进程输出 macro F1、每类指标、混淆矩阵、load time、P50/P95/max latency、稳定 RSS、峰值 RSS、platform、dataset/artifact SHA；
- `backend/artifacts/char-nb-ccsd-v2.json`：正式启用模型，2,513,339 bytes，SHA-256 `3446639528e32eff1e840d06628b0cc2d65bf4d65cced7df201625529933fb7e`；
- `backend/migrations/versions/0002_activate_char_nb_ccsd_v2.py`：将 `char-nb-ccsd-v2` 设为唯一 active，并写入真实指标与 artifact 哈希；
- `reports/model-eval/`：正式数据集 manifest、许可证、policy、SnowNLP/v2 验证与 Linux 测试报告、v1 被否决的审计报告和完整说明 `report.md`。

## 6. 实际验收记录（2026-12-15）

### 数据集与协议

- 数据集为 CCSD v1，固定 commit `f6318214d20f88f8e60636d822abc8107ab5e3a8`；源 CSV 692,546 bytes，SHA-256 `37acf0a58ba04387fdbfac4d6d69244f3757e0635487481953d2a264287f047c`。
- 源数据 6000 条，三类各 2000 条，无精确重复文本；标签映射为 `0=偏积极`、`1=中性`、`2=偏消极`。
- 固定 seed 42，按标签分层：train 4200、valid 900、test 900，各 split 三类均为均衡。原始数据行与 split 文件未提交到仓库，由下载脚本重建。
- 仓库 `LICENSE` 为 Apache-2.0，README 同时写明 research purposes；只做研究与评测使用，不在仓库再分发原始数据，商业用途前需法律复核。

### 模型选择与被否决的 v1

- 仅在 CCSD validation 上比较 n-gram 范围和平滑系数，选定 1–3 gram、`alpha=0.2`；SnowNLP validation macro F1 为 0.3846，候选为 0.8456。
- v1（仅用 CCSD train 训练）在 CCSD 测试集得到 macro F1 0.8591、P95 0.269 ms、峰值 RSS 50.8 MiB，达到预注册门槛。
- 但 v1 在启用前通用抽查中把“服务很好，整体非常满意。”和“非常满意，下次还会再来。”均判为偏消极；训练分布中“服务”主要与负面共现、“非常满意”没有出现，说明 CCSD 扰动数据导致明显分布过拟合。v1 被否决，未启用。
- v2 将仓库已有 18 条训练 smoke 重复 20 次（360 weighted rows）作为通用域校准样本，共 4560 weighted rows；6 条 smoke 测试集仅作为上线前 sanity gate，不作为总体准确率。
- v2 validation macro F1 0.8468，smoke sanity macro F1 0.8222；两项仅在查看 v2 CCSD 测试前确认。
- v1 已使用过 CCSD 测试集，v2 的 CCSD 测试结果属于明确披露的 post-hoc re-evaluation，不包装为首轮 untouched holdout。

### 同规格 Linux 正式测试结果

环境：Ubuntu 24.04、Linux `7.0.0-1017-azure` x86_64、2 vCPU、836 MiB RAM、Python 3.12.3。每个模型独立进程顺序运行，`nice -n 15`，1 次 warm-up 后测量 900 条 warm inference；生产 `zero-backend` 全程保持 active。

| 指标 | SnowNLP 0.12.3 | `char-nb-ccsd-v2` | 变化 |
| --- | ---: | ---: | ---: |
| Macro F1 | 0.3848 | **0.8647** | +0.4799 |
| 偏消极 F1 | 0.4958 | 0.8735 | +0.3777 |
| 中性 F1 | 0.1444 | 0.8530 | +0.7086 |
| 偏积极 F1 | 0.5142 | 0.8675 | +0.3533 |
| P50 延迟 | 4.291 ms | 0.113 ms | 降低 97.4% |
| P95 延迟 | 6.354 ms | **0.185 ms** | 降低 97.1% |
| 模型加载时间 | 1728.707 ms | 72.518 ms | 降低 95.8% |
| load 后 RSS | 406.5 MiB | 44.0 MiB | 降低 89.2% |
| 评测后稳定 RSS | 406.6 MiB | 44.2 MiB | 降低 89.1% |
| 峰值 RSS | 407.6 MiB | **50.8 MiB** | 降低 87.5% |
| Artifact 大小 | 依赖安装包 | 2.40 MiB | — |

预注册门槛全部通过：F1 `0.8647 >= 0.3848 - 0.02`；峰值 RSS `50.8 <= 150 MiB`；P95 `0.185 <= 6.354 ms`；smoke sanity `0.8222 >= 0.80`。因此新迁移启用 v2。

### 集成与测试验证

- 全新隔离 PostgreSQL 16 上 `alembic upgrade head` 通过，依次执行 `0001_textlab_v2` 与 `0002_char_nb_ccsd_v2`；downgrade 到 0001 后再升级往返通过。
- 阶段 2 完成时后端测试 `13 passed`，总覆盖率 86%；后续测试缺口修复后当前全量为 `19 passed`、覆盖率 88%（见 `docs/repairs/README.md`）。新增测试覆盖 artifact 参数持久化、篡改 artifact 抛出 checksum mismatch、迁移后 active 模型与真实 artifact 加载。
- 真实 API + worker 冒烟：`/api/models` active 为 `char-nb-ccsd-v2`、metrics macro F1 0.8647；短句“非常满意，下次还会再来。”判为偏积极，结果 `model_version=char-nb-ccsd-v2`；进程未导入 `snownlp`。
- 模型异常日志只记录异常类型、不输出可能含原文的异常消息；该回归测试仍通过。

### 适用边界

- 结论只适用于本次口语扰动三分类基准，不代表所有领域、所有中文文本的线上准确率。
- 延迟是 warm 进程推理时间，不含 HTTP、数据库、拼音生成与轮询。
- RSS 来自单进程基准，不是并发 API 压测或长期运行内存曲线。
- smoke 仅 6 条且为合成数据，只能作为 sanity gate，不进入简历数字。
- 原始数据条款存在 README 与 LICENSE 的表述差异；不在仓库分发原始行，商业用途前复核许可。

## 7. 验收清单

- [x] `train_char_nb.py` 与 `evaluate_models.py` 可直接运行并输出 F1、每类指标、混淆矩阵、P50/P95、load time、稳定/峰值 RSS、平台与 SHA-256。
- [x] 选定并校验 CCSD v1 数据源、许可证、commit、标签映射和确定性 split，原始数据不提交到仓库。
- [x] 固定验证集选择参数，识别并否决 OOD 失败的 v1，v2 通过效果、RSS、P95 与 sanity gate。
- [x] 在线上同规格 Linux 主机完成逐模型正式基准，且未修改生产服务、数据库或 `.env`。
- [x] 模型 artifact 哈希校验、产品回退、真实 API/worker 幂等与 `model_version` 持久化测试通过。
- [x] 新迁移在全新隔离 PostgreSQL 上升级/降级往返通过，默认 active 模型切换为 `char-nb-ccsd-v2`。
- [x] 模型页、评估报告和文档只展示真实指标，不把 smoke 或用户反馈包装为总体准确率。

## 8. 上线后状态与仍需注意

- `0002_char_nb_ccsd_v2` 已于 2026-12-15 应用到生产并通过公网 API/worker 闭环验证；API 与 worker 分进程运行，worker `VmSwap=0`。
- 首次公网冒烟发现脱敏占位符会干扰模型推理，已在 worker 进入模型前去除占位符、补充回归测试并重新发布；修复后“我对这次服务非常满意”判为偏积极 1.0。
- CCSD 是口语扰动词料，v1 的失败说明还需后续接入更多领域验证集；当前结果不能外推成通用中文准确率。
- v2 复用了 v1 已查看过的 CCSD 测试 split，报告已明确作为 post-hoc re-evaluation；下一轮模型迭代应准备全新的独立测试集。
- CCSD README 与 LICENSE 条款表述存在差异，商业使用前需法律确认；仓库不得重新分发原始数据行。

## 9. 独立外部盲测与后续决策（2026-12-16）

### 9.1 本轮目标与协议

CCSD 测试 split 已被 v1/v2 复用，不能再作为模型迭代的独立留出集。本轮使用固定版本的 Amazon 多语言评论中文测试集，对线上未修改的 `char-nb-ccsd-v2` 和 SnowNLP 0.12.3 做首次外部盲测：

- 数据固定 commit：`0f4d140251eda600db2be6ecd8f92dce454be2b7`；
- 源 CSV：3,000 条，三类各 1,000，547,674 bytes，SHA-256 `5e44c1335c36d5694dc50bff125d0a0c0d4b869968c06fa54ef43606767acce3`；
- 不训练、不选参、不校准、不改阈值，沿用 artifact SHA-256 `3446639528e32eff1e840d06628b0cc2d65bf4d65cced7df201625529933fb7e`；
- 在线上同规格 2 vCPU / 836 MiB Ubuntu 24.04 / Python 3.12.3 主机上，每模型独立新进程顺序执行，1 次 warm-up；数据集通过内存传递，不落盘，不修改生产服务；
- 指标包含 Accuracy、Macro-F1、分层 bootstrap 95% 置信区间、逐类 P/R/F1、混淆矩阵、P50/P95/max、load time、load 后/稳定/峰值 RSS；
- 数据审计发现 2 组重复文本均含“中性/偏积极”冲突标签，涉及 4 行；主口径保留全部 3,000 行，另以剔除 4 行的 2,996 行做敏感性检查。

许可证边界：聚合仓库声明 Apache-2.0，但上游 Amazon Reviews Multi 仅允许学术研究，禁止转售、重新发布和商业使用；上游条款 URL 在 2026-12-16 返回 404，数据集卡与 TensorFlow Datasets 镜像保留同一限制。仓库只保存校验/重建脚本和 manifest，不保存原始评论；结果只作为研究与作品集评测，不作为商业授权。

### 9.2 实际结果

| 指标 | SnowNLP 0.12.3 | `char-nb-ccsd-v2` |
| --- | ---: | ---: |
| Accuracy | **0.5720** [0.5593, 0.5840] | 0.5367 [0.5193, 0.5533] |
| Macro-F1 | 0.4954 [0.4825, 0.5092] | **0.5286** [0.5105, 0.5461] |
| 偏消极 F1 | **0.6664** | 0.6027 |
| 中性 F1 | 0.1316 | **0.4418** |
| 偏积极 F1 | **0.6882** | 0.5412 |
| P50 延迟 | 4.919 ms | **0.110 ms** |
| P95 延迟 | 18.704 ms | **0.421 ms** |
| load 后 / 稳定 / 峰值 RSS | 407.6 / 407.2 / 408.4 MiB | **50.0 / 50.5 / 56.7 MiB** |

敏感性视图（2,996 条）结果：`char-nb-ccsd-v2` Accuracy 0.5374、Macro-F1 0.5293；SnowNLP Accuracy 0.5728、Macro-F1 0.4960。4 条冲突标签不影响结论。

### 9.3 问题、决策与解决思路

| 可能遇到的问题 | 决策 / 解决思路 | 验收证据 |
| --- | --- | --- |
| 继续用 CCSD 测试集会夸大泛化能力 | 换用领域、长度和标签来源不同的独立中文测试集，先记录线上模型的零训练结果 | `reports/model-eval/external-amazon-zh/report.md` |
| 聚合仓库许可证覆盖不了上游数据 | 以更严格的上游学术研究条款为准；原始行不入库，仅保留固定 URL、哈希和校验脚本 | `amazon_multilingual_zh_test_manifest.json`、`prepare_amazon_multilingual_test.py` |
| 官方测试 split 有同文不同标签 | 保留 3,000 行官方视图作为主口径；生成剔除全部冲突行的 2,996 行敏感性视图并对照 | 两套视图 JSONL 哈希与四份指标文件 |
| 类别均衡时 Accuracy 会掩盖中性类失败 | 以 Macro-F1 和逐类 F1 为主，同时保留 Accuracy、混淆矩阵、分层 bootstrap 95% 置信区间与原始计数 | `evaluate_models.py`、`test_external_evaluation.py` |
| SnowNLP 几乎不预测中性导致看似 Accuracy 更高 | 明确区分指标：SnowNLP 正负极性更强，轻量模型中性 F1 与 Macro-F1 更高；不把单一指标包装成全面胜出 | 中性 Recall 0.0760 对 0.4100；Macro-F1 0.4954 对 0.5286 |
| 看到测试结果后继续调参会造成二次污染 | 把本轮冻结为首次 untouched 外部盲测；后续仅用外部 train/valid 或新开发集改进，最终确认用另一套未查看测试集 | 报告日期、固定指标和边界说明 |
| 直接把报告数字写入数据库会让页面冒充验收值 | 本轮只写离线报告，不改数据库、迁移、前端或生产服务；如要让模型页展示外部指标，需另行批准迁移与发布 | `git diff` 不含迁移、数据库或前端改动 |

### 9.4 结论与下一步

- 当前 `char-nb-ccsd-v2` 在 CCSD 上 Macro-F1 0.8647，但在独立 Amazon 中文评论上仅 0.5286；**不能将 CCSD 数字表述为通用中文准确率**。
- 轻量模型相对 SnowNLP 的主要优势仍是内存和延迟，以及中性类 F1；主要短板是极性边界和跨域词汇泛化。
- 下一轮应使用外部 `train/valid` 或新开发集做领域适配和中性类错误分析，保留本轮测试记录不再当作未查看留出集；最终外部确认可改用 22 领域微博人工标注语料或新的固定测试集。
- 本轮新增脚本与测试验证：`test_external_evaluation.py` 6 passed；现有无临时目录依赖的单元测试 5 passed；JSON 与 Python 语法校验通过；未运行数据库集成测试和前端测试，因为本轮未修改数据库、API 或前端。
