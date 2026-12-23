# TextLab 部署模板与操作说明

> 2026-12-15：本目录模板已按 venv + systemd 运行时应用到线上服务器，实际域名为 `asdfq.de5.net`，运行时目录为 `/opt/textlab/current`，发布账号为受限 `deployer`，服务账号为无 sudo `textlab`。过程记录见 `docs/repairs/deployment-rollout.md`。
> 2026-12-23：部署模板已切换为**后端容器镜像 + compose 运行时**（`deploy/docker/`），并完成首次生产容器发布、公网验证、readiness 失败回滚演练与旧 release/镜像清理，记录见下文“容器化切换记录”。
> 后续修改仍应先审查、备份并在 staging 验证，再执行发布。

## 目标布局

```text
/opt/textlab/
  releases/<release-id>/
    out/                   # Next.js 静态产物
    backend-image.tar.gz   # GitHub Actions 构建的后端镜像归档
    image.env              # root:root 0600，activate-release.sh 写入
  current -> releases/<release-id>

/etc/textlab/
  backend.env       # root:textlab 0640，运行时数据库角色，无 DDL 权限
  migrate.env       # root:root 0600，迁移角色；纯 KEY=VALUE 格式
  backup.env        # root:root 0600，备份角色

/usr/local/lib/textlab/
  activate-release.sh
  backup-postgres.sh
  restore-postgres.sh
  compose.yaml      # root:root 0644，容器运行时模板

/var/backups/textlab/    # postgres:postgres 0700
/var/www/letsencrypt/    # ACME HTTP-01 挑战目录
```

运行时数据库角色只需 `SELECT/INSERT/UPDATE/DELETE`；DDL 只由 `migrate.env` 中的迁移角色执行。迁移角色、运行时角色与备份角色的凭据不得混用，也不得写进仓库。

## 账号与最小权限

目标账号：

- `admin`：人工 SSH 管理，负责安装 Docker、systemd 单元与运行时模板，不运行应用。
- `deployer`：上传 release 镜像归档与前端静态产物；不能使用完整 sudo，也不需要访问 Docker socket。
- `textlab`：应用进程在容器内以 uid/gid `10001` 运行，宿主机账号不再直接运行 API/worker，无 sudo。
- systemd 包装单元以 root 身份仅执行固定的 `docker compose` 启停命令；容器隔离由 compose 模板和 Docker 提供。

`deployer` 的 sudoers 只应允许执行发布脚本，例如：

```sudoers
deployer ALL=(root) NOPASSWD: /usr/local/lib/textlab/activate-release.sh *
```

发布脚本自身负责镜像加载、迁移、软链切换、重启与失败回滚。发布账号不应直接获得 `systemctl`、`docker` 或 shell 的通用 root 权限。安装 Sudoers 前必须执行 `visudo -cf` 校验。

## 后端容器运行时

镜像在 GitHub Actions 中由 `deploy/docker/backend.Dockerfile` 构建，服务器不构建镜像、不安装 Python 或 Node：

- 基础镜像 `python:3.12-slim`，安装 `backend/requirements.txt`；
- 镜像内只复制 `main.py`、`alembic.ini`、`textlab/`、`migrations/`、`artifacts/`；
- 镜像默认用户 `10001:10001`，`WORKER_INPROCESS=false`；
- `.dockerignore` 排除 `.env*`、虚拟环境、测试、脚本、前端与文档，避免把本地数据带入构建上下文。

`deploy/docker/compose.yaml` 定义 API 与 worker 两个容器，共享同一不可变镜像：

- `network_mode: host`：保持只监听 `127.0.0.1:8000` 的 API 与回环 PostgreSQL、Nginx 的现有连接方式，不额外暴露端口；
- 容器内 `read_only: true`、`/tmp` 16 MiB tmpfs、`cap_drop: ALL`、`no-new-privileges:true`、`pids_limit: 128`、`cpus: 1.0`；
- 内存上限 API 256 MiB、worker 192 MiB，`memswap_limit` 与 `mem_limit` 相同以禁用容器 swap；当前轻量模型盲测峰值 RSS 69.2 MiB，上线后按实测再评估；
- API 健康检查访问 `http://127.0.0.1:8000/api/health/ready`；日志走 `json-file`，单文件 10 MiB、保留 3 个；
- 镜像通过 `${TEXT_LAB_IMAGE}` 指定，值来自当前 release 的 `image.env`，因此回滚只需切回软链，无需重新加载旧镜像；
- `db` 仍由宿主机 PostgreSQL 16 提供，`backup-postgres.sh` 与恢复脚本不进入容器。

`compose.yaml` 必须由 root 安装到 `/usr/local/lib/textlab/compose.yaml`，不要放到 `deployer` 可写的 release 目录中。

## Nginx、systemd 与证书

1. 将 `nginx/textlab.conf` 复制为 `/etc/nginx/sites-available/textlab.conf`，替换示例域名、证书路径与 `/metrics` 管理网段。
2. 核对 128 KiB 请求体上限与当前 20,000 字批量限制的关系。
3. 确认静态目录为 `/opt/textlab/current/out`，`www-data` 可穿过 `/opt/textlab` 读取当前 release。
4. 获准后执行 `nginx -t` 再 reload，不要直接覆盖现有生产配置。
5. 安装后端运行时模板、systemd 单元与备份定时器：

```bash
sudo install -d -o root -g root -m 0700 /etc/textlab/docker-config
sudo install -d -m 0755 /usr/local/lib/textlab
sudo install -m 0755 deploy/scripts/*.sh /usr/local/lib/textlab/
sudo install -m 0644 deploy/docker/compose.yaml /usr/local/lib/textlab/compose.yaml
sudo install -m 0644 deploy/systemd/*.service deploy/systemd/*.timer /etc/systemd/system/
sudo systemctl daemon-reload
```

`/etc/textlab/docker-config` 为空目录，通过 `DOCKER_CONFIG` 提供给 root 包装单元，避免 `ProtectHome=true` 隐藏 `/root/.docker/config.json` 后 Docker CLI 无法发现 compose 插件。

`nginx/textlab.conf` 中 `/api/models` 已随阶段 6 移除，未知 `/api/*` 直接由 Nginx 返回 404。

安全约束：

- Nginx 只反代显式列出的 API 路径，未知 `/api/*` 返回 404，不进入 Python。
- 日志格式只记录 `$uri`，不包含 query string、请求体、分析文本或 Cookie。
- `/metrics` 只允许 loopback 和明确的管理网段。
- CSP 默认不启用 Google Analytics；启用 `NEXT_PUBLIC_GA_ID` 前必须先扩展 CSP 并在前端完成显式同意。
- 宿主机 Docker 安装、`docker` 组与 socket 权限需人工确认；除 root 包装单元与发布脚本外，不建议把普通账号加入 `docker` 组。

## 备份与恢复

安装脚本：

```text
/usr/local/lib/textlab/backup-postgres.sh
/usr/local/lib/textlab/restore-postgres.sh
/usr/local/lib/textlab/activate-release.sh
/usr/local/lib/textlab/compose.yaml
```

安装时先准备目录并设置脚本权限：

```bash
sudo install -d -o postgres -g postgres -m 0700 /var/backups/textlab
sudo install -d -m 0755 /usr/local/lib/textlab
sudo install -m 0755 deploy/scripts/*.sh /usr/local/lib/textlab/
sudo install -m 0644 deploy/docker/compose.yaml /usr/local/lib/textlab/compose.yaml
```

`/etc/textlab/backup.env` 至少包含：

```text
DATABASE_URL=postgresql://<backup-role>:<password>@127.0.0.1:5432/<database>
TEXT_LAB_BACKUP_DIR=/var/backups/textlab
TEXT_LAB_BACKUP_RETENTION_DAYS=14
# 可选：远端同步可执行文件，接收 dump 路径和 sha256 路径两个参数
TEXT_LAB_BACKUP_HOOK=/usr/local/lib/textlab/upload-backup.sh
```

备份脚本会生成 custom-format dump、`pg_restore --list` 校验、SHA-256 文件和原子重命名。`TEXT_LAB_BACKUP_HOOK` 只接受绝对路径，不执行 `eval`。

恢复演练必须在独立目标库执行：

```bash
TEXT_LAB_RESTORE_DATABASE_URL=postgresql://<restore-role>:<password>@127.0.0.1:5432/textlab_restore \
  /usr/local/lib/textlab/restore-postgres.sh --yes /var/backups/textlab/<file>.dump
```

- 默认只允许目标库名以 `_restore`、`_test` 或 `_staging` 结尾。
- 永远拒绝 `postgres` 维护库。
- `--allow-non-restore-db` 只用于已人工核对的专用恢复环境。
- 恢复脚本包含 `--clean --if-exists`，只能对隔离恢复库操作，不得直接指向生产库。
- 恢复后校验 `sessions`、`analysis_jobs`、`analysis_items`、`model_versions` 计数和唯一 active 模型。

## 发布与回滚

每个 release 必须在独立目录中准备前端 `out/` 与后端镜像归档 `backend-image.tar.gz`，不能先覆盖 `current` 再替换产物。GitHub Actions 完成构建、测试与镜像打包后，由 `deployer` 上传；迁移与镜像加载由 root 发布脚本执行。

`/etc/textlab/migrate.env` 通过 `docker run --env-file` 传入迁移容器，必须是**纯 `KEY=VALUE` 行**（不要写 `export`，不要给值加引号），至少包含 `DATABASE_URL`。首次切换前需核对现有文件格式。

带迁移发布：

```bash
sudo /usr/local/lib/textlab/activate-release.sh \
  --release "$GITHUB_SHA" \
  --image-tag "textlab-backend:$GITHUB_SHA" \
  --apply-migrations \
  --backup-file /var/backups/textlab/<recent>.dump
```

自动发布可让脚本先生成并验证最新备份（当前 `.github/workflows/deploy.yml` 使用该方式）：

```bash
sudo /usr/local/lib/textlab/activate-release.sh \
  --release "$GITHUB_SHA" \
  --image-tag "textlab-backend:$GITHUB_SHA" \
  --apply-migrations \
  --create-backup
```

脚本会拒绝超过 48 小时的备份或无法通过 `pg_restore --list` 的 dump，随后执行：

1. 校验 `/usr/local/lib/textlab/compose.yaml` 为 root 所有且不可被组/其他用户写入。
2. `docker load` 加载 release 镜像归档，并校验 `--image-tag` 对应镜像存在。
3. 将镜像标签原子写入 `<release>/image.env`。
4. 以只读、无特权、uid `10001` 的临时容器执行 `alembic upgrade head`；失败则不改 `current`。
5. 原子切换 `/opt/textlab/current`。
6. 依次重启 `textlab-api` 与 `textlab-worker`（systemd 包装单元调用 `docker compose up -d --force-recreate`）。
7. 等待两个服务 active、容器运行中且 `/api/health/ready` 返回成功。
8. 失败时切回上一 release（其 `image.env` 与本地镜像标签仍在），重启并检查就绪。

> 首次从 venv 运行时切换到容器运行时时，上一 release 没有 `image.env` 和容器镜像，脚本会提示自动回滚不可用。首次切换需在维护窗口内完成备份、隔离环境演练并准备人工回退步骤；systemd 单元此时已指向容器运行时，旧 venv release 不能直接由新单元拉起。

紧急回滚且确认 schema 向后兼容时：

```bash
sudo /usr/local/lib/textlab/activate-release.sh \
  --release "<previous-container-release-id>" \
  --image-tag "textlab-backend:<previous-container-release-id>" \
  --skip-migrations \
  --confirm-skip-migrations
```

当前 `0001`/`0002` 迁移不能盲目 downgrade；若 schema 已发生破坏性变化，应恢复到升级前备份，而不是仅切换代码。镜像标签会保留在本地 Docker 中，清理旧 release 目录时不要误删仍需回滚的镜像；磁盘空间有限时使用下方清理脚本。

## 旧 release 与镜像清理

脚本 `/usr/local/lib/textlab/prune-releases.sh`（随 `deploy/scripts/*.sh` 安装）默认 dry-run，确认列表后再加 `--apply`：

```bash
sudo /usr/local/lib/textlab/prune-releases.sh --keep-previous 1
sudo /usr/local/lib/textlab/prune-releases.sh --keep-previous 1 --apply
```

保留规则：

- 始终保留 `/opt/textlab/current` 指向的 release；
- 保留最近 `--keep-previous N`（默认 1）个其他容器化 release（含合法 `image.env`），用于人工回滚；
- 保留被运行中容器使用的镜像对应的 release；
- 删除其余 `/opt/textlab/releases/*` 目录（包括无法再被容器单元使用的旧 venv release）；
- 删除未被保留 release 引用、且未被运行容器使用的 `textlab-backend:*` 镜像标签；
- 不触碰 `/var/backups/textlab/`、数据库和非 `textlab-backend` 镜像。

## 容器化切换记录（2026-12-23）

- [x] 在服务器安装 Docker Engine `29.1.3` 与 compose `2.40.3`。
- [x] 安装 root-owned `/usr/local/lib/textlab/compose.yaml`、更新后的 `activate-release.sh`、systemd API/worker 单元与 `/etc/textlab/docker-config`，`systemd-analyze verify` 通过。
- [x] 核对 `/etc/textlab/migrate.env`、`/etc/textlab/backend.env` 为纯 `KEY=VALUE` 格式。
- [x] 首次容器发布前生成并校验生产备份（`pg_restore --list`）。
- [x] 完成首次容器发布（run `51273952839`，release 镜像 `textlab-backend:118078d...`），验证公网 `/api/health/ready`、合成分析任务、worker 日志与容器安全/资源参数。
- [x] 完成一次故意使 readiness 失败的容器自动回滚演练：使用基于当前镜像构建的 `/api/health/ready` 返回 404 的 drill release，激活后 30 次探测失败，脚本输出 `rollback_ok` 并切回当前 release，最终 readiness 返回 200。
- [x] 安装并执行 `prune-releases.sh`：保留当前 `7dbad17` 与上一容器 release `1fd600e`，删除 drill 产物、7 个旧 release 目录与 2 个旧镜像；磁盘可用空间从 49G 增至 51G。
- [ ] 观察一段时间后确认是否调整 compose 的 256 MiB / 192 MiB 上限。

> 首次容器发布曾因 `ProtectHome=true` 隐藏 `/root/.docker/config.json` 导致 Docker CLI 找不到 compose 插件而失败；已通过 `Environment=DOCKER_CONFIG=/etc/textlab/docker-config` 修复并保留全部 systemd 沙箱指令。

## 上线前检查表（2026-12-15 venv 运行时记录）

- [x] 在隔离 PostgreSQL 16 上完成备份、恢复到独立库和计数核对。
- [x] `nginx -t` 通过，并对响应头、限流、API 白名单、日志不含 query string 做外部检查。
- [x] `systemd-analyze verify` 通过；`textlab` 用户无法 sudo。
- [x] UFW 仅放行 22/80/443，8000 与 5432 只监听 loopback。
- [x] production backup 已生成并验证可读，备份年龄小于 48 小时。
- [x] Alembic `upgrade head` 在克隆/快照环境通过，记录迁移前后行数。
- [x] 发布后验证 `/api/health/ready`、`/api/profile`、一次分析任务与 worker RSS。
- [ ] 失败演练：故意使 readiness 失败，确认软链回到上一 release。
