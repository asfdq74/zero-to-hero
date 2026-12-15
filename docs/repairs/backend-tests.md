# 后端测试与队列工程修复记录

日期：2026-12-15
范围：`backend/**`、队列基准与轻量观测；未修改线上服务器、生产数据库或 `.env`。

## 初始缺口

1. TTL 清理没有独立回归测试，且只验证了“删除旧数据”的常规路径。
2. 日期筛选只测了普通查询，未验证 UTC 日界线左闭右开语义。
3. 队列重试没有明确验证指数退避时间与未到期不可领取。
4. 多 worker 并发测试缺失，无法证明 `FOR UPDATE SKIP LOCKED` 与父任务状态在并发下的正确性。
5. 缺少可复现的队列吞吐/延迟基准脚本。
6. 只有 liveness/readiness，没有供 Prometheus 格式采集的最小运行时指标。

## 发现的问题与决策

### 1. TTL 清理会误删活跃任务

**问题**：`cleanup_expired` 原先按 `created_at` 删除所有超过 TTL 的 `analysis_items`，未限制状态。排队较久或处理中超过 TTL 的任务会被维护任务删除，父任务随后被错误重算或清理。

**决策**：TTL 只作用于终态条目 `succeeded`、`failed`、`canceled`；`queued`、`processing` 条目不受历史 TTL 影响。过期 session 仍按既有语义整会话级联删除。

**验证**：`test_cleanup_expired_preserves_active_items_and_removes_expired_sessions` 同时构造旧成功、旧失败、旧取消、旧排队、旧处理中、29 天前成功和过期会话七类样本，确认仅应清理的条目被删除。

### 2. 多 worker 完成同一任务时丢失终态更新

**问题**：首次运行并发测试时，同一任务的 40 个条目全部 `succeeded`，但父任务停在 `running`。两个最后完成的事务都读取到“仍有一条 processing”的旧快照，最终都写入 `running`，导致终态丢失。

**决策**：`_recalculate_job_status` 先对 `analysis_jobs` 对应行执行 `SELECT ... FOR UPDATE`，再读取子项聚合计数。这样同一任务的最后一次完成事务一定能在前一个完成事务提交后读取最新计数并写入 `succeeded`。

**附带修复**：`cancel_job` 改为先更新条目、再条件更新父任务，使锁顺序与 worker 的“条目 → 父任务”顺序一致，避免取消与完成并发时的锁反转。父任务只允许从非终态进入 `canceled`，不会覆盖并发已完成的终态。

**验证**：`test_multiple_workers_claim_each_item_exactly_once` 使用 4 个独立连接池 worker、40 个条目和人工延迟模型并发执行，断言无异常、40 个条目各领取一次、最小/最大 `attempts` 都为 1、最终任务 `succeeded`。

### 3. 退避时间缺少可观测断言

**决策**：不真实等待数秒；在第一次失败后断言 `available_at - now()` 约为 2 秒且立即领取返回空，再把 `available_at` 快进到过去验证第二次领取；第二次失败断言约 4 秒，第三次达到最大重试次数后转为 `failed`。该测试锁定当前 `2 ** attempts`（上限 60 秒）实现。

### 4. 日期边界依赖隐式理解

**决策**：保留 API 的日期参数 `from`/`to`，按 UTC 自然日转换，内部语义为 `[from 00:00:00, to+1day 00:00:00)`。测试覆盖前一天末尾、当天零点、当天末尾、次日零点四个时间点和非法反向范围。

### 5. 缺少轻量观测

**决策**：不引入 Prometheus 客户端依赖，新增 `observability.py` 生成 Prometheus text 0.0.4：

- `textlab_http_requests_total`：方法、已匹配路由模板、状态码；
- `textlab_http_request_duration_seconds`：直方图 `_bucket/_sum/_count`；
- `textlab_database_up`；
- `textlab_queue_items{status}` 与 `textlab_queue_jobs{status}`：来自 PostgreSQL 当前计数；
- `textlab_active_model_info{version,backend}`。

**安全边界**：

- 未匹配路由统一归为 `unmatched`，避免把任务/条目 ID 写入指标标签；不记录 query string、用户文本或 session；
- `/metrics` 不进入 OpenAPI；
- 未配置 `METRICS_TOKEN` 时仅允许直连本机回环（`TestClient` 视为本机），带代理转发头的请求返回 404；
- 配置 `METRICS_TOKEN` 后必须提供 `Authorization: Bearer <token>`；
- 仍需在部署 Nginx 时不要公开代理 `/metrics`，由本机采集器直连 FastAPI。

### 6. 队列基准的安全与可复现性

**决策**：新增 `backend/scripts/benchmark_queue.py`：

- 只允许数据库名包含 `test` 或 `benchmark`；
- 要求已执行迁移，且当前不存在 `queued`/`processing` 条目，避免消费其他工作；
- 只读取命令行传入的连接串，不加载 `.env`；
- 使用仓库内固定 smoke 语料与正式轻量模型 artifact；
- 输出成功率、重试、任务端到端、排队等待、处理耗时、吞吐、worker 分布和环境信息。

## 新增/修改文件

- `backend/textlab/repository.py`：TTL 状态限制、父任务状态串行锁、取消任务锁顺序、`get_metrics_snapshot()`。
- `backend/textlab/observability.py`：新增无外部依赖的 Prometheus 指标收集与渲染。
- `backend/textlab/config.py`：增加可选 `METRICS_TOKEN`。
- `backend/textlab/app.py`：中间件记录指标、新增受控 `/metrics`。
- `backend/tests/test_queue_lifecycle.py`：新增 6 项集成/并发/指标测试。
- `backend/scripts/benchmark_queue.py`：新增队列基准脚本。
- `reports/queue-eval/`：1 worker 与 4 worker 的 JSON 报告及中文摘要。

## 验证命令与结果

隔离环境：一次性 PostgreSQL 16 实例，端口 `55434`，测试库 `textlab_backend_test`，基准库 `textlab_queue_benchmark`。

```powershell
cd backend
$env:DATABASE_URL = "postgresql://postgres@127.0.0.1:55434/textlab_backend_test"
$env:TEST_DATABASE_URL = $env:DATABASE_URL
alembic upgrade head
pytest --cov=textlab --cov-report=term-missing
```

最终结果：**19 passed**，总覆盖率 **88%**。新增 `observability.py` 覆盖率 99%，`repository.py` 覆盖率 92%。

队列基准摘要（完整数据见 `reports/queue-eval/report.md`）：

| 指标 | 1 worker | 4 workers |
| --- | ---: | ---: |
| 成功 / 总数 | 120 / 120 | 120 / 120 |
| 吞吐 | 102.332 条/秒 | 68.888 条/秒 |
| 任务端到端 P95 | 1034.211 ms | 1588.611 ms |
| 排队等待 P95 | 1020.113 ms | 1573.079 ms |
| 处理耗时 P95 | 5.065 ms | 11.882 ms |

基准安全拒绝也已实测：

- 非 `test/benchmark` 数据库返回退出码 1；
- 已有 `queued/processing` 的测试库返回退出码 1。

## 尚未覆盖 / 限制

- 基准运行在 Windows 10、Python 线程和本地 PostgreSQL 上；4 worker 因 GIL 与父任务锁竞争慢于 1 worker，不能据此声称多进程扩展能力。
- 队列基准使用 24 条 smoke 文本循环，不代表真实生产文本分布；未在线上 Linux 主机压测。
- `/metrics` 是进程内 HTTP 指标加数据库全局队列 gauge；若未来拆独立 worker 进程，worker 内部计数不在 API 进程 `/metrics` 中，数据库队列 gauge 仍全局可见。
- 线上 Nginx 访问控制、采集器和告警尚未部署。
