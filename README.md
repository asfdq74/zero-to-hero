# 文字实验室 TextLab

隐私优先的中文文本批量分析与模型评测工作台。

> 当前状态：新版已通过 GitHub Actions 质量门禁并自动发布到 https://asdfq.de5.net；生产数据库迁移、备份恢复演练与线上闭环验证已完成。
> 本地验收、远端 CI 与上线过程记录见 `docs/repairs/` 和各阶段文档。

## 项目定位

TextLab 面向需要批量处理中文短文本、又不希望原始敏感信息被持久化的场景：

```text
原始文本（仅浏览器和请求内存）
  → 规则脱敏
  → 只保存脱敏文本
  → 创建异步分析任务
  → 模型推理与版本追踪
  → 历史管理、个人看板与用户反馈
  → 离线模型评测
```

核心原则：

- 原始文本不进入任务表、历史表、错误信息和应用日志。
- worker 只消费已经脱敏的文本。
- 导出、看板和反馈都基于脱敏记录。
- 没有真实评测指标时，页面明确显示“尚未评测”，不展示虚构数字。

## 主要功能

- **分析工作台 `/text-lab`**：单条/批量输入、TXT/CSV 导入、脱敏预览、创建任务、查看结果和反馈。
- **任务中心 `/jobs`**：进度、取消、重试、部分失败处理、CSV/JSON 导出。
- **历史记录 `/history`**：游标分页、情感/日期/关键词筛选、单条删除、清空和 TTL。
- **个人看板 `/dashboard`**：分析总量、情感分布、日期趋势和代表性脱敏文本。
- **模型评测 `/models`**：活跃模型、模型版本、离线指标和用户反馈统计。

## 架构

```text
Next.js 静态前端
  │
Nginx
  ├─ 静态页面 / out
  └─ /api → FastAPI API（小连接池 + 服务端会话校验）
               ├─ 输入限制与同步脱敏
               ├─ 创建任务与历史查询
               └─ 看板、模型与反馈接口
                         │
                   PostgreSQL 16
                   ├─ sessions
                   ├─ analysis_jobs
                   ├─ analysis_items
                   ├─ model_versions
                   └─ feedback
                         │
                 Worker（单模型、单并发）
                   ├─ FOR UPDATE SKIP LOCKED
                   ├─ 租约与有限重试
                   ├─ 取消/恢复
                   └─ 结果写回
```

技术栈：Next.js、React、FastAPI、PostgreSQL、psycopg 连接池、Alembic、字符 N-gram 朴素贝叶斯、pypinyin、GitHub Actions。

服务器内存只有 836 MiB，因此当前阶段不引入 Redis、Celery、Kafka、Kubernetes 或本机浏览器自动化服务。

## 本地开发

### 前置条件

- Node.js 24（与 CI 一致）
- Python 3.12
- PostgreSQL 16

### 1. 初始化数据库

先准备一个**空的本地测试/开发数据库**，然后配置 `backend/.env`。该文件不进入 Git，具体键名见下方环境变量表。

### 2. 启动后端

PowerShell：

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-dev.txt
alembic upgrade head
$env:COOKIE_SECURE = "false"  # 纯 HTTP 本地调试；生产 HTTPS 保持默认 true
fastapi run --host 127.0.0.1 --port 8000
```

Linux/macOS：

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-dev.txt
alembic upgrade head
export COOKIE_SECURE=false  # 仅纯 HTTP 本地调试；生产 HTTPS 不设置
fastapi run --host 127.0.0.1 --port 8000
```

默认 `WORKER_INPROCESS=true`，后端会在单进程内启动单并发 worker。迁移 `0002_char_nb_ccsd_v2` 后，仓库默认活跃模型为 `char-nb-ccsd-v2`；Linux 单进程基准峰值 RSS 为 50.8 MiB。需要拆分 API 与 worker 时，两者都设置 `$env:WORKER_INPROCESS = "false"`，API 继续运行 `fastapi run --host 127.0.0.1 --port 8000`，另开终端在 `backend` 目录执行 `python -m textlab.worker`；线上是否拆分仍需单独确认部署。

### 3. 启动前端

在仓库根目录：

```powershell
npm ci
$env:NEXT_PUBLIC_API_BASE_URL = "http://localhost:8000"
npm run dev
```

Linux/macOS：

```bash
npm ci
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000 npm run dev
```

访问 `http://localhost:3000/text-lab`。

## 环境变量

只提交示例占位值，不提交真实连接串、密钥或 Cookie。

| 键 | 所属 | 默认值/说明 |
| --- | --- | --- |
| `NEXT_PUBLIC_API_BASE_URL` | 前端 | 开发用 `http://localhost:8000`；同源部署留空 |
| `NEXT_PUBLIC_GA_ID` | 前端 | 可选；仅显式设置且用户同意后加载分析脚本 |
| `DATABASE_URL` | 后端 | 必填；PostgreSQL 连接串 |
| `ALLOWED_ORIGINS` | 后端 | 逗号分隔的白名单来源；禁止使用 `*` 携带凭据 |
| `COOKIE_SECURE` | 后端 | 默认 `true`；本地纯 HTTP 调试时可设 `false` |
| `SESSION_TTL_DAYS` | 后端 | 默认 `30` |
| `HISTORY_TTL_DAYS` | 后端 | 默认 `30` |
| `MAX_TEXT_CHARS` | 后端 | 默认 `1000` |
| `MAX_BATCH_ITEMS` | 后端 | 默认 `50` |
| `MAX_BATCH_CHARS` | 后端 | 默认 `20000` |
| `DB_POOL_MIN` / `DB_POOL_MAX` | 后端 | 默认 `1` / `5` |
| `WORKER_INPROCESS` | 后端 | 默认 `true`；单进程低内存运行模式 |
| `WORKER_POLL_SECONDS` | 后端 | 默认 `0.5` |
| `WORKER_LEASE_SECONDS` | 后端 | 默认 `120` |
| `WORKER_MAINTENANCE_SECONDS` | 后端 | 默认 `60` |
| `WORKER_MAX_ATTEMPTS` | 后端 | 默认 `3` |
| `MODEL_VERSION` | 后端 | 可选；指定模型注册版本，默认读取数据库活跃版本 |
| `MODEL_ARTIFACT_DIR` | 后端 | 可选；轻量模型产物目录 |
| `METRICS_TOKEN` | 后端 | 可选；配置后访问 `/metrics` 需 Bearer Token；未配置时仅允许本机直连 |

## API 概览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/profile` | 站点 profile |
| `GET` | `/api/health/live` | 进程存活 |
| `GET` | `/api/health/ready` | 数据库与模型就绪 |
| `GET` | `/metrics` | Prometheus 文本指标，不进入 OpenAPI，仅本机管理访问或 Bearer Token |
| `POST` | `/api/redactions/preview` | 脱敏预览，不写库 |
| `POST` | `/api/jobs` | 同步脱敏并创建批量分析任务 |
| `GET` | `/api/jobs` | 当前会话任务列表 |
| `GET` | `/api/jobs/{id}` | 当前会话任务详情与条目 |
| `POST` | `/api/jobs/{id}/cancel` | 取消任务 |
| `POST` | `/api/jobs/{id}/retry` | 重试失败条目 |
| `GET` | `/api/jobs/{id}/export` | 导出脱敏结果 CSV/JSON |
| `GET` | `/api/history` | 游标分页、label/日期/关键词筛选 |
| `DELETE` | `/api/history/{item_id}` | 删除当前会话单条历史 |
| `DELETE` | `/api/history` | 清空当前会话历史 |
| `GET` | `/api/dashboard` | 当前会话统计看板 |
| `POST` | `/api/analyses/{id}/feedback` | 提交判断正确/错误和修正标签 |
| `GET` | `/api/models` | 模型版本、指标和用户反馈统计 |

所有资源接口都校验当前匿名会话归属；跨会话查询、取消、重试、导出或删除返回 404，不暴露资源是否存在。

## 测试与质量检查

后端测试需要**独立的测试 PostgreSQL 数据库**，不能指向生产库：

```powershell
cd backend
$env:DATABASE_URL = "postgresql://postgres:postgres@127.0.0.1:5432/textlab_test"
$env:TEST_DATABASE_URL = $env:DATABASE_URL
alembic upgrade head
pytest --cov=textlab --cov-report=term-missing
```

前端与依赖审计：

```powershell
npm test
$env:NEXT_PUBLIC_API_BASE_URL = ""
npm run build
npm run test:e2e
npm audit --omit=dev --audit-level=high
npm audit --audit-level=high
```

`npm run test:e2e` 会启动隔离 PostgreSQL、FastAPI `8010` 和 Next.js `3010`，使用 Playwright 执行 9 个真实浏览器场景，并在结束后停止服务、清理临时数据库。失败时在 `output/playwright/` 保留截图与 trace。

队列基准由 `backend/scripts/benchmark_queue.py` 运行，只接受名称包含 `test` 或 `benchmark` 的隔离数据库；本地基准结果见 [reports/queue-eval/report.md](reports/queue-eval/report.md)。

`.github/workflows/ci.yml` 在 Pull Request 和手动触发时执行后端测试与队列 benchmark、前端单测/构建/审计、Playwright Chromium E2E，不触发部署。现有 `.github/workflows/deploy.yml` 在服务器权限、生产迁移和备份方案获批前保持原样。

## 模型评测

评测/训练脚本位于 `backend/scripts/`：

- `prepare_ccsd_dataset.py`：下载并校验固定 commit 的 CCSD v1 与许可证，生成 seed 42 的分层 train/valid/test；
- `train_char_nb.py`：用 JSONL 训练字符 n-gram 模型，支持 n-gram 范围、`alpha` 和校准样本权重；
- `evaluate_models.py`：逐进程评估 SnowNLP 或 `char_nb`，输出宏平均 F1、每类指标、混淆矩阵、load time、P50/P95/max、稳定与峰值 RSS、平台及数据/产物 SHA-256。

首次使用先查看脚本帮助：

```powershell
cd backend
python scripts\train_char_nb.py --help
python scripts\evaluate_models.py --help
```

正式评测记录见 [reports/model-eval/report.md](reports/model-eval/report.md)。在固定 CCSD v1 测试集和线上 2 vCPU / 836 MiB Linux 主机上：

| 指标 | SnowNLP 0.12.3 | `char-nb-ccsd-v2` |
| --- | ---: | ---: |
| Macro F1 | 0.3848 | 0.8647 |
| P95 延迟 | 6.354 ms | 0.185 ms |
| 稳定 RSS / 峰值 RSS | 406.6 / 407.6 MiB | 44.2 / 50.8 MiB |
| Artifact | 依赖安装包 | 2.40 MiB |

`char-nb-ccsd-v2` 经迁移 `0002_char_nb_ccsd_v2` 设为仓库默认活跃模型；SnowNLP 仅作为离线基线。CCSD 是口语扰动三分类语料，结果不代表所有领域；v1 曾通过 CCSD 测试但在通用短句抽查中误判，已否决并记录在报告中。仓库不提交原始数据行。

`backend/tests/data/train_smoke.jsonl` 与 `backend/tests/data/test_smoke.jsonl` 为 18/6 条合成 smoke 数据：本轮仅用于 v2 通用域校准与上线前 sanity gate，**不能作为总体准确率或简历指标**。

## 隐私与安全边界

- **脱敏类别**：手机号、邮箱、身份证（出生日期/校验位）、银行卡（Luhn）、已知格式或带标签的密钥/令牌。
- **能力限制**：规则脱敏只覆盖明确配置的类别，不保证识别所有敏感信息，也不处理自由文本中的姓名或住址。
- **错误响应**：输入验证失败不回显用户原文。
- **日志**：不记录请求体、用户文本或会话 token；只记录请求 ID、路径、状态、耗时和错误码。
- **Nginx 日志**：未来线上配置不得记录含历史搜索关键词的 query string 或请求体，只记录 `$uri`、方法、状态、耗时与请求 ID；当前线上 Nginx 尚未修改，此项待确认后实施。
- **会话**：原始 token 只在 Cookie；数据库保存哈希；生产 HTTPS 使用 `Secure` 与 `__Host-`，不返回 `session_id`。
- **第三方分析**：默认不加载 GA，不使用用户文本作为分析事件参数。

## 目录结构

```text
app/                     Next.js 静态页面路由
components/              页面与交互组件
lib/                     前端 API 客户端与纯函数
css/                     统一样式
backend/textlab/         后端应用包（API、DB、脱敏、会话、模型、worker）
backend/migrations/      Alembic 迁移
backend/scripts/         模型训练与评测脚本
backend/tests/           后端单元/PostgreSQL 集成测试
docs/phases/             各阶段问题、决策、解决思路与验收记录
docs/repairs/            测试与工程缺口修复过程记录
deploy/                  Nginx、systemd、备份恢复与原子发布模板（已应用）
.github/workflows/ci.yml 只读校验工作流，不自动部署
```

## 分阶段改造记录

- [阶段 0：安全与数据基线](docs/phases/phase-0-security-and-baseline.md)
- [阶段 1：隐私脱敏与历史管理](docs/phases/phase-1-privacy-and-history.md)
- [阶段 2：轻量模型与评测体系](docs/phases/phase-2-model-evaluation.md)
- [阶段 3：异步批量任务](docs/phases/phase-3-async-batch-jobs.md)
- [阶段 4：看板、模型页面与作品集交付](docs/phases/phase-4-dashboard-evaluation-and-release.md)

完整规划见 [PROJECT_IMPROVEMENT_PLAN.md](PROJECT_IMPROVEMENT_PLAN.md)。

测试与工程缺口修复记录见 [docs/repairs/README.md](docs/repairs/README.md)，部署模板与上线前检查见 [deploy/README.md](deploy/README.md)。

## 尚未执行的线上变更

以下操作均需要单独确认，本仓库当前改造没有执行它们：

- 修改 `azureuser`、sudoers、SSH、UFW、Nginx 或 systemd。
- 修改服务器 `.env`、密钥或 GitHub Secrets。
- 对线上 PostgreSQL 执行 Alembic 迁移。
- 更新并启用部署 workflow、`git push`、重启线上服务或做原子发布。
- 删除旧文件或遗留构建目录。
