# 测试与工程缺口修复总览

日期：2026-12-15
范围：仓库内测试、可观测性、部署模板与 CI 编排；未修改线上服务器、生产数据库、`.env`，未执行 `git push` 或发布。

## 修复记录

- [后端测试与队列工程](backend-tests.md)
- [前端 Playwright E2E](frontend-e2e.md)
- [部署、备份、可观测与 CI](devops-engineering.md)

## 主要修复结果

### 后端

- 修复 TTL 清理可能误删 `queued/processing` 活跃任务的问题，现在只清理过期终态条目。
- 发现并修复多 worker 并发完成同一任务时父任务终态被旧快照覆盖的问题；状态重算前对父任务行加 `FOR UPDATE`。
- 调整取消与完成的锁顺序，避免取消和 worker 完成并发时锁反转。
- 新增 UTC 日期边界、指数退避、多 worker 并发领取、TTL 和多 worker 生命周期回归测试。
- 新增无重依赖的 Prometheus 文本 `/metrics`：HTTP 计数/耗时直方图、数据库状态、队列 gauge、活跃模型信息；默认仅允许本机直连或配置后的 Bearer Token。
- 新增受保护的队列基准脚本，在隔离数据库上完成 1/4 worker 基准；当前数据支持继续使用单 worker，不支持“线程越多吞吐越高”的结论。

### 前端与浏览器 E2E

- 增加 `@playwright/test` 本地开发依赖和 `npm run test:e2e`。
- 自动创建/停止临时 PostgreSQL、FastAPI `8010`、Next.js `3010`；对数据库主机和名称做测试环境保护。
- 9 个 E2E 覆盖首页、真实分析闭环、脱敏、任务详情、CSV/JSON 导出、删除、看板、模型指标、故障/部分失败状态、键盘焦点、reduced-motion 和 390×844 移动端无横向溢出。
- 修复 Playwright 生命周期与迁移顺序、Next.js 路由播报器选择器冲突、hydration 前输入时序 3 个测试问题；真实后端测试与路由模拟测试分开记录。

### 运维与 CI

- 新增 Nginx、systemd API/worker/backup、备份/恢复、不可变 release 原子切换与回滚模板；均未应用到线上。
- Nginx 模板只代理明确 API，未知 `/api/*` 直接 404；读写限流分离；日志只记 `$uri`，不记录 query string、请求体或 Cookie；`/metrics` 不公开代理。
- 服务模板使用无 sudo 的 `textlab` 用户和 systemd 沙箱；备份模板含归档校验、哈希与保留策略；恢复模板限制测试目标库。
- CI 保留只读和非部署边界，新增后端隔离队列 benchmark、Playwright Chromium E2E job 与失败 trace/截图上传。

## 主代理最终复验

- 后端：隔离 PostgreSQL 16 上 `alembic upgrade head` + `pytest --cov=textlab --cov-report=term-missing` → **19 passed，88%**
- 队列基准：120 条；1 worker 102.332 条/秒、P95 1034.211 ms；4 线程 68.888 条/秒、P95 1588.611 ms；均 100% 成功，详见 [queue-eval/report.md](../../reports/queue-eval/report.md)
- 前端单测：**9/9 passed**
- Playwright E2E：**9 passed**，主代理复跑约 39.3 秒
- 静态构建：Next.js 16.5.1，7 个路由通过
- 依赖审计：生产依赖与完整依赖均为 **0 vulnerabilities**
- CI YAML：`backend`、`frontend`、`e2e` 三个 job 解析通过
- 临时 PostgreSQL、E2E 输出、`3000/8000/3010/8010/55432-55439` 测试端口均已清理

## 仍未执行

- 未在 GitHub Actions 远端实际运行；`git push`/PR 需要用户授权。
- Windows 环境无法执行真实 `nginx -t`、`systemd-analyze verify`、`bash -n`；模板尚未在 Linux 隔离环境演练。
- 线上账号拆分、sudoers、SSH、UFW、Nginx、systemd、`.env`、数据库备份/迁移与发布均未执行。
- 未做真实备份恢复演练、发布失败回滚演练、外部告警平台/SLO 通知接入。
- E2E 只跑 Chromium/Chrome 与 `next dev`；未覆盖 Firefox、WebKit、真实移动设备和完整屏幕阅读器审计。
- 队列 benchmark 使用合成 smoke 语料和 Windows 线程模型，不代表线上 Linux 多进程吞吐或真实业务分布。
