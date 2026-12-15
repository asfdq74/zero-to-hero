# 阶段 3：异步批量任务

> 状态：任务队列、worker、API、任务中心、本地集成测试与生产部署均已完成；线上 API 与 worker 分进程运行。

## 1. 阶段目标

将单条同步分析升级为可恢复的异步批量处理：

- API 入口同步脱敏并创建任务，返回 `202`；
- PostgreSQL 持久化任务和条目，不引入 Redis/Celery；
- worker 使用 `FOR UPDATE SKIP LOCKED` 领取任务；
- 支持幂等提交、租约恢复、有限重试、取消、状态查询；
- 支持 CSV/JSON 导出脱敏结果；
- 前端任务中心展示进度并控制取消、重试、导出。

## 2. 现状证据

- 改造前 `/api/analyze` 在请求内同步执行，输入无上限，重复点击会产生重复历史；新实现已改走 `/api/jobs`，不再提供同步写入入口。
- 没有任务、进度、失败重试、取消或批量导入导出。
- 服务器只有 2 vCPU、836 MiB RAM，SnowNLP 单进程峰值约 443 MiB。
- 引入 Redis/Celery 会新增常驻进程和内存开销，当前规模不划算。
- 当前数据库仅 15 条记录，PostgreSQL 16 完全可以先承担小规模持久化队列。

## 3. 任务状态机与数据模型

任务状态：

```text
queued → running → succeeded
                 ├→ partial
                 └→ failed
queued/running → canceled
failed items → retry → queued
```

条目状态：

```text
queued → processing → succeeded
                    ├→ queued（可重试，later）
                    ├→ failed（达到最大重试）
                    └→ canceled
```

关键表：

- `analysis_jobs`：会话、幂等键、状态、创建/开始/完成/取消时间；
- `analysis_items`：任务项、脱敏文本、PII 摘要、状态、尝试次数、可用时间、租约到期时间、结果和模型版本；
- 唯一约束 `(session_id, idempotency_key)`。

## 4. 关键决策

### 决策 1：PostgreSQL 作为持久化队列

使用 `FOR UPDATE SKIP LOCKED` 保证多个领取者不会重复拿同一条。1000 字级文本、低并发工具场景不需要 Redis；减少一个常驻服务对 836 MiB 主机更重要。

### 决策 2：先脱敏，再入队

任务父表与条目表只存脱敏文本。重试使用同一脱敏文本，不会为了恢复任务而保留原文。

### 决策 3：幂等键避免重复任务

前端在输入未变时复用 `crypto.randomUUID()` 生成的 `idempotency_key`；后端使用唯一约束和 `ON CONFLICT DO NOTHING`，网络超时后重试不会重复计费/重复入队。

### 决策 4：两阶段领取 + 租约

1. 短事务内领取条目，设置为 `processing`、增加 `attempts`、写入租约；
2. 在事务外执行模型推理；
3. 完成后短事务写结果并重算任务状态；
4. 每轮领取前回收过期租约：未达上限重新排队，达到上限标记失败。

### 决策 5：有限重试与退避

默认最多 3 次尝试，重试延迟随次数增长并封顶，错误码只保存异常类别，不保存输入文本或完整堆栈到业务表。

### 决策 6：取消语义优先于结果

取消事务将任务标记 `canceled` 并把排队/处理中条目取消。worker 完成推理后用 `WHERE status='processing'` 更新，若已取消则更新 0 行并丢弃结果。

### 决策 7：当前部署使用单并发进程内 worker

- 默认 `WORKER_INPROCESS=true`，一个 FastAPI 进程内启动单线程 worker，复用同一个活跃模型实例；阶段 2 完成后仓库默认模型为 `char-nb-ccsd-v2`，Linux 峰值 RSS 50.8 MiB，拆分独立 worker 的内存条件已改善，但线上拆分仍待发布确认；
- 提供独立 worker 启动模块，供模型换轻量后拆分 `textlab-worker.service`；
- 同一套 repository 领取逻辑支持单进程和多 worker，但本服务器在完成模型替换前不启用多进程。

独立 worker 命令：在 `backend` 目录设置 `WORKER_INPROCESS=false` 后执行 `python -m textlab.worker`；同时 API 进程也应设 `WORKER_INPROCESS=false`，避免重复启动内嵌 worker。

### 决策 8：前端轮询而非 WebSocket

任务最多 50 条，轮询间隔 1 秒并在终态停止即可。避免额外长连接、代理和前端状态复杂度；未来有实时需求再考虑 SSE。

## 5. 问题、决策与解决思路

| 可能遇到的问题 | 决策 / 解决思路 | 验收证据 |
| --- | --- | --- |
| 重试需要原文，但原文不允许落库 | 提交 API 先同步脱敏；队列只保存 `text_redacted` 和 `pii_summary` | canary 原文不在任何表/错误字段中 |
| 用户双击或超时重试创建重复任务 | 前端稳定复用幂等键；数据库唯一约束；冲突时返回已有任务 | 相同键并发提交仅一个 job，条目数不翻倍 |
| worker 被杀后条目永久停在 processing | 每轮恢复过期租约；未达上限重新 queued，达到上限 failed | 人工使租约过期后 `run_once` 能重新领取并完成 |
| 某条持续失败拖垮整个任务 | 每项独立状态和 attempts；终态聚合为 `partial/failed` | 一项失败不影响其他项成功，任务正确标记 partial |
| 用户取消正在推理的任务 | 取消更新条目状态；worker 写成功时检查 `status='processing'`，否则丢弃 | 取消后即使 worker 稍后返回也不写结果 |
| 多 worker 重复领取 | 事务内 `FOR UPDATE SKIP LOCKED` | 并发领取集成测试无重复 item id |
| 任务计数字段漂移 | 状态变更后在同一事务重算子项计数并更新父任务；详情实时查询 | 完成/失败/取消/删除后计数与条目一致 |
| 队列前缀条件不使用索引 | 已建部分索引覆盖状态、可用时间和创建时间；尚未做真实数据量下的执行计划验证 | `EXPLAIN` 基准待补 |
| 导出跨会话数据 | 导出 SQL 同时限定 `job_id` 与 `session_id`；只导成功项；使用响应模型 | 其他会话访问返回 404 |
| CSV 公式注入 | 导出前对以 `= + - @` 开头的文本单元格添加单引号前缀，阻止表格软件执行为公式 | 集成测试验证 `=SUM(1,1)` 导出为 `'=SUM(1,1)` |
| 轮询泄漏定时器或打爆后端 | `useEffect` 清理 timer；仅在非终态轮询；页面隐藏时减少请求 | 前端测试/代码检查；日志无持续轮询终态任务 |
| 高并发批任务挤占 API 内存/CPU | 单并发 worker；每任务 50 条/20000 字上限；连接池小上限；慢则先降低并发而非加进程 | Windows 隔离 PG 固定 smoke 语料基准 1/4 worker 均 100% 成功；单 worker 102.332 条/秒，P95 1034.211 ms；不代表线上 Linux 多进程吞吐 |
| 清理过期历史破坏进行中任务 | 删除条件限定为过期且 `succeeded/failed/canceled` 终态；`queued/processing` 不受历史 TTL 影响，过期 session 单独级联清理 | TTL 集成测试覆盖有效/过期与七类状态样本 |
| 元数据字段夹带原文 | `client_ref` 与 `idempotency_key` 限制为 ASCII 标识符，正文只进入脱敏字段 | 输入模型校验 |
| 模型异常消息写入任务错误/日志 | 任务表只存异常类名错误码，日志只记类型；通用 500 只返回 request id | canary 日志回归测试通过 |

## 6. 当前接口

- `POST /api/jobs`
- `GET /api/jobs?limit=20`
- `GET /api/jobs/{id}`
- `POST /api/jobs/{id}/cancel`
- `POST /api/jobs/{id}/retry`
- `GET /api/jobs/{id}/export?format=csv|json`

## 7. 实际验收记录（2026-12-15）

- 后端在隔离 PostgreSQL 16 上运行 `19 passed`，覆盖率 88%；新增 TTL、UTC 日期边界、2/4 秒指数退避、4 worker×40 条目并发领取及 `/metrics` 权限测试。并发测试发现并修复父任务终态丢失与取消/完成锁顺序问题；状态重算现对父任务行加锁。详见 `docs/repairs/backend-tests.md`。
- 真实 SnowNLP + 默认进程内 worker 冒烟通过：任务从 `queued` 进入终态 `succeeded`，结果写入历史，拼音保留 `[手机号#1]` 占位符；另启动独立 `python -m textlab.worker` 子进程再次完成任务，随后仅终止该测试进程。
- 前端 `npm test` 9/9、Next.js 16.5.1 构建和 9 个 Playwright E2E 通过；E2E 覆盖真实任务轮询、详情、导出和路由模拟的 partial/retry。
- 集成修复包括：worker 日志不输出第三方异常消息；前端只对存在失败项的未运行任务显示重试按钮；移除按钮上错误的 `listitem` ARIA 角色。
- 固定 smoke 语料基准已完成并记录 `reports/queue-eval/report.md`：4 线程受 GIL/锁竞争慢于单 worker，因此当前继续使用单 worker，不宣称水平扩展能力。

## 8. 验收清单

- [x] 临时 PostgreSQL 上的幂等、领取、完成、失败重试、租约回收、取消与跨会话测试通过；指数退避与到期领取时序已有独立断言。
- [x] 批量任务的大小限制和原文不落库测试通过。
- [x] 前端工作台与任务中心支持进度、取消、重试、导出并通过真实浏览器 E2E；partial/retry 使用明确的 route mock 验证前端状态。
- [x] 独立 worker 启动入口已实际验证；生产是否拆分仍需等模型内存替换后决定。
- [x] 已在隔离 PostgreSQL 上用固定 smoke 语料记录成功率、P95、排队等待和吞吐；内存与线上 Linux 压测仍需发布后单独验证。
- [x] CSV 公式注入防护已实现并有集成测试。
- [x] TTL 独立回归测试通过，并验证活跃任务不会被历史清理误删。

## 9. 尚未执行

- 线上队列表与 `textlab-worker.service` 已启用，旧 `zero-backend` 已停止并禁用。
- 尚未在目标 Linux 主机做多进程队列吞吐压测（本地 Windows benchmark 不能代表线上多进程扩展）。
- 将任务队列称为“高并发/高吞吐”，除非压测报告支持对应结论。
