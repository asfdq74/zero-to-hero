# 测试与工程缺口修复记录：部署、备份、可观测与 CI

日期：2026-12-15
范围：`deploy/**`、`.github/workflows/ci.yml`、本记录。
边界：只创建仓库内可审查模板与 CI 编排；未 SSH、未修改服务器、未修改 `.env`、未执行线上迁移或发布。

## 1. 初始缺口

- 线上依赖原 `azureuser` 完整免密 sudo，运行、部署、管理账号未拆分。
- 原发布工作流在服务器原地更新、重启后只看 `/api/profile`，没有迁移步骤、不可变 release、回滚或 readiness 验证。
- Nginx 只有基础反代与少量拦截规则，没有 API 路由白名单、请求限流、请求体边界、完整安全头和安全的访问日志格式。
- systemd 只有 `User=azureuser` 与 `Restart=always`，没有 `NoNewPrivileges`、文件系统只读、PrivateTmp 等隔离。
- 没有数据库备份脚本、恢复保护、systemd timer 或恢复演练流程。
- CI 只运行后端 pytest 与前端单测/构建，没有队列基准和真实浏览器 E2E。
- 后端已增加 `/metrics`，但需要明确它不能被公网 Nginx 暴露。

## 2. 修复内容与关键决策

### 2.1 Nginx 模板

文件：`deploy/nginx/textlab.conf`

- 只反代明确列出的 API：
  - `/api/profile`
  - `/api/health/live`、`/api/health/ready`
  - `/api/redactions/preview`
  - `/api/jobs`、`/api/jobs/<uuid>`、`/api/jobs/<uuid>/{cancel,retry,export}`
  - `/api/history`、`/api/history/<uuid>`
  - `/api/dashboard`
  - `/api/analyses/<uuid>/feedback`
  - `/api/models`
- 其他 `/api/*` 和 `/api` 直接返回 404，不再进入 Python 并产生应用日志噪声。
- 静态目录固定为 `/opt/textlab/current/out`，哈希资源设置一年缓存，扫描器和脚本扩展名直接断开。
- 增加 HSTS、CSP、`X-Content-Type-Options`、`X-Frame-Options`、`Referrer-Policy`、`Permissions-Policy`。
- CSP 默认假设不加载 GA；启用 `NEXT_PUBLIC_GA_ID` 前必须同步扩展 CSP 与同意流程。
- `client_max_body_size` 设为 128 KiB，高于当前 20,000 字批量 JSON 的 UTF-8 体积并保留开销余量。
- 自定义安全日志格式只记录 `$uri`、方法、状态、耗时、上游耗时、请求 ID 等，不记录 query string、请求体、Cookie 或用户输入。
- `/metrics` 只允许 loopback 和显式管理网段；Nginx 在该 location 清除 `X-Real-IP`/`X-Forwarded-*`，使 FastAPI 默认 loopback 校验生效。若启用 `METRICS_TOKEN`，管理客户端可携带 Bearer token。

审查中修复的两个路由问题：

1. 初稿使用 `location ^~ /api/` 作为兜底，`^~` 会抑制正则 location，导致任务详情、历史删除和反馈等带 UUID 路径被误判 404。已改回普通前缀 `/api/`，让显式正则路由优先，再落到 404。
2. 初稿对 `/api/jobs` 统一施加每分钟 12 次写入限流；但任务中心每 2 秒轮询列表，会被误伤。已用 `map $request_method` 只在 `POST/PUT/PATCH/DELETE` 计入写限流，并同时保留读限流；任务详情轮询处于每分钟 120 次的读预算内。

### 2.2 systemd 隔离

文件：

- `deploy/systemd/textlab-api.service`
- `deploy/systemd/textlab-worker.service`
- `deploy/systemd/textlab-backup.service`
- `deploy/systemd/textlab-backup.timer`

API 与 worker：

- 以无 shell、无 sudo 的 `textlab` 用户运行，环境来自 `/etc/textlab/backend.env`，并在 unit 中强制 `WORKER_INPROCESS=false`。
- 启用 `NoNewPrivileges`、`PrivateTmp`、`ProtectSystem=strict`、`ProtectHome`、内核/控制组保护、`RestrictSUIDSGID`、`RestrictNamespaces`、空 capability 集。
- API 内存预算 `MemoryHigh=256M` / `MemoryMax=384M`；worker `MemoryHigh=512M` / `MemoryMax=640M`。worker 上限为回滚 SnowNLP（约 408 MiB 峰值）留空间，不能只看当前轻量模型 50.8 MiB 就把上限压到 384 MiB，否则回滚会失败。

备份：

- 以 `postgres` 用户运行，只允许写 `/var/backups/textlab`，每日 03:30 UTC 触发，持久化补跑和随机延迟。

### 2.3 备份、恢复与发布脚本

文件：

- `deploy/scripts/backup-postgres.sh`
- `deploy/scripts/restore-postgres.sh`
- `deploy/scripts/activate-release.sh`
- `deploy/README.md`

备份：

- `pg_dump --format=custom --no-owner --no-acl` 写入隐藏临时文件。
- 用 `pg_restore --list` 验证归档可读后再原子改名，并生成 SHA-256。
- 可选远端 hook 只接受绝对可执行路径，不拼命令、不使用 `eval`。
- 默认保留 14 天，只匹配固定备份目录下 `textlab-*.dump*` 文件。
- 日志与命令行都不打印 `DATABASE_URL`。

恢复：

- 强制 `--yes` 与 `TEXT_LAB_RESTORE_DATABASE_URL`。
- 有校验文件时核对 SHA-256；始终先 `pg_restore --list`。
- 默认目标库名必须以 `_restore`、`_test`、`_staging` 结尾；始终拒绝 `postgres` 维护库。
- 恢复后输出四张核心表计数与 active 模型，便于与备份前记录核对。
- 脚本包含 `--clean --if-exists`，只允许在专用恢复库使用，不得直接指向生产库。

原子发布：

- 发布前检查 release 包含可用 venv Python、Alembic 配置、`out/index.html`。
- 带迁移发布必须指定 48 小时内且可通过 `pg_restore --list` 的备份；迁移环境来自 root-only `/etc/textlab/migrate.env`。
- 迁移成功后才原子替换 `/opt/textlab/current`，再重启 API 与 worker。
- readiness 校验同时检查两个 systemd unit active 与 `/api/health/ready`；失败时切回上一 release。
- `--skip-migrations` 必须同时给出 `--confirm-skip-migrations`，用于代码兼容的紧急回滚，防止误跳过迁移。

首次切换特别注意：

- 当前线上旧 release 没有 `/api/health/ready` 且不理解新 schema，**不能**作为本次重写版本的自动回滚目标。
- 首次上线前必须在隔离环境演练备份、迁移、服务和恢复；脚本自动切回只适用于两个兼容 release。若迁移引入破坏性变化，应按备份恢复到升级前状态，不能只切换代码或盲目 downgrade。

### 2.4 CI 编排

文件：`.github/workflows/ci.yml`

- 保留只读权限、仅 `pull_request`/`workflow_dispatch` 触发，不包含部署。
- `backend` job：PostgreSQL 16 服务 → Alembic → pytest coverage → 新建独立 `textlab_benchmark` 库 → 迁移 → 运行 `scripts/benchmark_queue.py`（120 条、2 worker、batch 20）→ 上传 JSON。
- `frontend` job：`npm ci`、`npm test`、`NEXT_PUBLIC_API_BASE_URL=""` 静态构建、生产依赖审计。
- 新增 `e2e` job：PostgreSQL 16 `textlab_e2e` → 安装 Python/Node/Playwright Chromium → `npm run test:e2e`；环境变量与 `playwright.config.mjs` 对齐：
  - `E2E_DATABASE_URL`
  - `E2E_PYTHON=python`
  - `E2E_BACKEND_PORT=8010`
  - `E2E_FRONTEND_PORT=3010`
- E2E 失败时上传 `output/playwright` trace/截图。
- 旧 `deploy.yml` 未修改；在服务器权限、备份与生产迁移获批前，不应推送 `main` 触发旧部署。

## 3. 校验结果

本机为 Windows，未安装 Nginx/systemd，因此没有运行 `nginx -t`、`systemd-analyze verify` 或真实 shell 执行。已运行只读静态检查：

- `ci.yml` PyYAML 解析通过，jobs 为 `backend`、`frontend`、`e2e`；确认存在 `scripts/benchmark_queue.py`、`playwright.config.mjs` 和 `npm run test:e2e` 对应脚本。
- 4 个 systemd unit 均可由 `configparser` 解析；API/worker 必需 hardening 字段齐全。
- Nginx 花括号平衡；所有现有 API 路径与 UUID 正则均有路由；写限流按方法 map；日志格式包含 `$uri` 且不含 `$request_uri`；`/api/` 不再是 `^~` 兜底；无调试占位指令。
- 三个 shell 脚本均以严格模式 shebang 开头、LF 行尾、`case`/`esac` 与 `if`/`fi` 静态结构匹配；完整执行语义仍需 Linux `bash -n` 与隔离演练确认。
- `git diff --check` 无空白错误（仅 Windows Git 的 LF/CRLF 提示）。

## 4. 尚未执行与上线前检查

- 未执行：安装 systemd/Nginx、创建用户或 sudoers、修改 UFW/SSH、改 `.env`、生产备份/迁移、`git push`、线上发布。
- 未执行：真实 `nginx -t`、`systemd-analyze verify`、`bash -n`、备份恢复演练、发布失败回滚演练。
- 未执行：GitHub Actions 远端运行；CI 配置与本地命令已对齐，但必须通过 PR 或人工触发确认。
- 告警平台、外部 uptime 探测、SLO 阈值与值班通知尚未接入；当前只提供 `/metrics` 数据源与 health/readiness。
- 备份远端存储 hook 仅定义接口，未配置具体对象存储、加密与凭据轮换。
