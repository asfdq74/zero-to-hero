# TextLab 部署模板与操作说明

> 2026-12-15：本目录模板已应用到线上服务器，实际域名为 `asdfq.de5.net`，运行时目录为 `/opt/textlab/current`，发布账号为受限 `deployer`，服务账号为无 sudo `textlab`。过程记录见 `docs/repairs/deployment-rollout.md`。
> 后续修改仍应先审查、备份并在 staging 验证，再执行发布。

## 目标布局

```text
/opt/textlab/
  releases/<release-id>/
    backend/
      .venv/
      alembic.ini
      migrations/
      textlab/
      artifacts/
    out/
  current -> releases/<release-id>

/etc/textlab/
  backend.env       # root:textlab 0640，运行时数据库角色，无 DDL 权限
  migrate.env       # root:root 0600，迁移角色
  backup.env        # root:root 0600，备份角色

/usr/local/lib/textlab/
  activate-release.sh
  backup-postgres.sh
  restore-postgres.sh

/var/backups/textlab/    # postgres:postgres 0700
/var/www/letsencrypt/    # ACME HTTP-01 挑战目录
```

运行时数据库角色只需 `SELECT/INSERT/UPDATE/DELETE`；DDL 只由 `migrate.env` 中的迁移角色执行。迁移角色、运行时角色与备份角色的凭据不得混用，也不得写进仓库。

## 账号与最小权限

目标账号：

- `admin`：人工 SSH 管理，不运行应用。
- `deployer`：上传并解压不可变 release；不能使用完整 sudo。
- `textlab`：`/usr/sbin/nologin`，只运行 API 与 worker，无 sudo。

`deployer` 的 sudoers 只应允许执行发布脚本，例如：

```sudoers
deployer ALL=(root) NOPASSWD: /usr/local/lib/textlab/activate-release.sh *
```

发布脚本自身负责迁移、软链切换、重启与失败回滚。发布账号不应直接获得 `systemctl` 或 shell 的通用 root 权限。安装 Sudoers 前必须执行 `visudo -cf` 校验。

## Nginx、systemd 与证书

1. 将 `nginx/textlab.conf` 复制为 `/etc/nginx/sites-available/textlab.conf`，替换示例域名、证书路径与 `/metrics` 管理网段。
2. 核对 128 KiB 请求体上限与当前 20,000 字批量限制的关系。
3. 确认静态目录为 `/opt/textlab/current/out`，`www-data` 可穿过 `/opt/textlab` 读取当前 release。
4. 获准后执行 `nginx -t` 再 reload，不要直接覆盖现有生产配置。
5. 将 `systemd/*.service` 与 `textlab-backup.timer` 安装到 `/etc/systemd/system/`，执行 `systemctl daemon-reload`。

安全约束：

- Nginx 只反代显式列出的 API 路径，未知 `/api/*` 返回 404，不进入 Python。
- 日志格式只记录 `$uri`，不包含 query string、请求体、分析文本或 Cookie。
- `/metrics` 只允许 loopback 和明确的管理网段。
- CSP 默认不启用 Google Analytics；启用 `NEXT_PUBLIC_GA_ID` 前必须先扩展 CSP 并在前端完成显式同意。
- API 与 worker 默认预算分别为 384 MiB / 640 MiB；worker 上限保留 SnowNLP 回滚空间，当前轻量模型实测峰值 50.8 MiB。

## 备份与恢复

安装脚本：

```text
/usr/local/lib/textlab/backup-postgres.sh
/usr/local/lib/textlab/restore-postgres.sh
/usr/local/lib/textlab/activate-release.sh
```

安装时先准备目录并设置脚本权限：

```bash
sudo install -d -o postgres -g postgres -m 0700 /var/backups/textlab
sudo install -d -m 0755 /usr/local/lib/textlab
sudo install -m 0755 deploy/scripts/*.sh /usr/local/lib/textlab/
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

每个 release 必须在独立目录中准备完整后端虚拟环境、模型 artifact 与前端 `out/`，不能先覆盖 `current` 再安装依赖。

带迁移发布：

```bash
sudo /usr/local/lib/textlab/activate-release.sh \
  --release "$GITHUB_SHA" \
  --apply-migrations \
  --backup-file /var/backups/textlab/<recent>.dump
```

自动发布可让脚本先生成并验证最新备份：

```bash
sudo /usr/local/lib/textlab/activate-release.sh \
  --release "$GITHUB_SHA" \
  --apply-migrations \
  --create-backup
```

脚本会拒绝超过 48 小时的备份或无法通过 `pg_restore --list` 的dump，随后执行：

1. Alembic `upgrade head`，失败则不改 `current`。
2. 原子切换 `/opt/textlab/current`。
3. 重启 `textlab-api` 与 `textlab-worker`。
4. 等待两个服务 active 且 `/api/health/ready` 返回成功。
5. 失败时切回上一 release 并重启，报告回滚状态。

> 首次切换到本次重写版本时，现有线上旧 release 没有 `/api/health/ready`，且
> 不认识新 schema，不能把它当作自动回滚目标。首次切换前必须在隔离环境完成
> 备份、迁移、故障演练和恢复演练；脚本的代码回滚仅适用于两个兼容 release。

紧急回滚且确认 schema 向后兼容时：

```bash
sudo /usr/local/lib/textlab/activate-release.sh \
  --release "<previous-release-id>" \
  --skip-migrations \
  --confirm-skip-migrations
```

当前 `0001`/`0002` 迁移不能盲目 downgrade；若 schema 已发生破坏性变化，应恢复到升级前备份，而不是仅切换代码。

## 上线前检查表

- [x] 在隔离 PostgreSQL 16 上完成备份、恢复到独立库和计数核对。
- [x] `nginx -t` 通过，并对响应头、限流、API 白名单、日志不含 query string 做外部检查。
- [x] `systemd-analyze verify` 通过；`textlab` 用户无法 sudo。
- [x] UFW 仅放行 22/80/443，8000 与 5432 只监听 loopback。
- [x] production backup 已生成并验证可读，备份年龄小于 48 小时。
- [x] Alembic `upgrade head` 在克隆/快照环境通过，记录迁移前后行数。
- [x] 发布后验证 `/api/health/ready`、`/api/profile`、一次分析任务与 worker RSS。
- [ ] 失败演练：故意使 readiness 失败，确认软链回到上一 release。
