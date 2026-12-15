# 队列基准报告

日期：2026-12-15

## 范围

在隔离的本地 PostgreSQL 16.16 数据库 `textlab_queue_benchmark` 上运行真实仓储层与默认轻量模型 `char-nb-ccsd-v2`，验证批量任务在并发 worker 下的正确性并记录队列指标。

- 语料：仓库内 24 条合成 smoke 文本循环到 120 条；
- 批次：6 个任务，每任务 20 条；
- 执行方式：每 worker 独立连接池，模型从正式 artifact 加载；
- 环境：Windows 10 x64、8 逻辑 CPU、Python 3.12.10、PostgreSQL 16.16；
- 计时口径：
  - `wall_time` 从提交第一个任务开始到全部任务进入终态；
  - `job_latency` 使用数据库 `created_at` 到 `finished_at`；
  - `queue_wait` 使用条目 `created_at` 到首次 `started_at`；
  - `processing` 使用条目 `started_at` 到 `finished_at`。

## 结果

| 指标 | 1 worker | 4 workers |
| --- | ---: | ---: |
| 成功条目 / 总条目 | 120 / 120 | 120 / 120 |
| 成功率 | 100% | 100% |
| 重试次数 | 0 | 0 |
| 总耗时 | 1.173 s | 1.742 s |
| 吞吐 | 102.332 条/秒 | 68.888 条/秒 |
| 任务端到端平均 | 785.649 ms | 1464.328 ms |
| 任务端到端 P50 | 784.628 ms | 1461.292 ms |
| 任务端到端 P95 | 1034.211 ms | 1588.611 ms |
| 条目排队等待 P50 | 719.713 ms | 1420.076 ms |
| 条目排队等待 P95 | 1020.113 ms | 1573.079 ms |
| 条目处理耗时 P50 | 3.763 ms | 8.344 ms |
| 条目处理耗时 P95 | 5.065 ms | 11.882 ms |

机器可读结果：

- `queue_windows_1worker.json`
- `queue_windows_4workers.json`

## 结论

1. 4 个并发 worker 下 120 条任务全部成功，每个条目恰好被领取一次，父任务状态全部正确进入 `succeeded`。
2. 在本次 Windows + 同进程线程配置下，4 worker 吞吐低于 1 worker（68.888 对 102.332 条/秒）。主要限制是 Python 线程受 GIL 影响，以及同一任务条目完成时对父任务状态更新的数据库锁竞争；该结果不支持“增加线程即可提升吞吐”的结论。
3. 当前低配服务器继续采用默认单 worker/单并发配置。若要验证多进程水平扩展，应在目标 Linux 主机上用独立进程和受控并发重新测试，不能把本报告当作线上吞吐承诺。
4. 语料是 24 条合成 smoke 文本的循环，不代表真实业务分布；本报告只评估队列正确性、调度和本地性能基线。

## 复现命令

先准备名称包含 `test` 或 `benchmark` 的隔离 PostgreSQL 并执行 `alembic upgrade head`，然后：

```powershell
cd backend
python scripts\benchmark_queue.py `
  --database-url postgresql://postgres@127.0.0.1:55434/textlab_queue_benchmark `
  --items 120 --batch-size 20 --workers 1 `
  --output ..\reports\queue-eval\queue_windows_1worker.json

python scripts\benchmark_queue.py `
  --database-url postgresql://postgres@127.0.0.1:55434/textlab_queue_benchmark `
  --items 120 --batch-size 20 --workers 4 `
  --output ..\reports\queue-eval\queue_windows_4workers.json
```

脚本会拒绝名称不含 `test`/`benchmark` 的数据库，也会拒绝已有 `queued`/`processing` 条目的数据库，避免误消费其他任务。
