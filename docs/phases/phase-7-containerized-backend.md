# 阶段 7：后端容器化部署

日期：2026-12-23

## 目标

将 API 与 worker 的运行时从“release 目录内 venv + systemd 直接执行”迁移为“CI 构建不可变镜像 + 服务器按 release 标签加载 + 容器运行时”，在 836 MiB 内存与受限部署账号约束下继续满足原子切换、备份迁移和回滚要求。

## 改造内容

- 新增 `deploy/docker/backend.Dockerfile`：基于 `python:3.12-slim`，只复制后端运行所需文件，默认非 root 用户 `10001:10001`，`WORKER_INPROCESS=false`。
- 新增 `deploy/docker/compose.yaml`：定义 `api` / `worker` 两个容器（host 网络、只读根文件系统、16 MiB tmpfs、`cap_drop: ALL`、`no-new-privileges`、pids/cpu/内存限制、日志轮转、API healthcheck），镜像由 `${TEXT_LAB_IMAGE}` 选择。
- 新增 `.dockerignore`：排除密钥环境文件、虚拟环境、测试、脚本、前端、文档与本地临时目录。
- CI 新增 `backend-image` 任务：校验 compose 配置、构建镜像，并在只读无网络容器内加载 artifact 执行一次真实推理自检。
- 发布工作流改为在 Actions 构建镜像并打包上传，服务器不再安装 Python 依赖。
- `activate-release.sh` 改为加载镜像、校验 `--image-tag`、写入 release 的 `image.env`、用临时只读非 root 容器执行 Alembic 迁移，并在就绪失败时切回上一容器化 release。
- systemd API/worker 单元改为 root 包装单元，仅调用固定路径的 root-owned compose 模板；容器状态与配置不再由 `deployer` 可写文件决定。单元通过 `DOCKER_CONFIG=/etc/textlab/docker-config` 解决 `ProtectHome=true` 下 Docker CLI 找不到 compose 插件的问题，同时保留原有沙箱指令。
- Nginx 模板移除阶段 6 已删除的 `/api/models` 代理块，未知 API 统一由 Nginx 404。
- README 与 `deploy/README.md` 同步更新运行时布局、备份迁移说明、回滚边界与人工切换清单。

## 关键决策

| 问题 | 决策 | 原因 |
| --- | --- | --- |
| 容器如何访问 PostgreSQL 与 Nginx | `network_mode: host`，API 继续只监听 `127.0.0.1:8000` | 不改变现有回环数据库与只代理本机上游的边界，也不暴露端口 |
| 每个 release 如何选择镜像 | 镜像使用 `textlab-backend:<release-id>` 标签，激活时写入 `image.env` | 保留旧镜像即可回滚，避免覆写 `current` 标签 |
| 迁移如何执行 | 用新镜像启动一次性只读非 root 容器执行 `alembic upgrade head` | 迁移与运行时版本一致，避免 root 执行应用代码 |
| compose 文件放哪里 | 固定安装到 `/usr/local/lib/textlab/compose.yaml`，root 所有 | 防止部署账号通过可写 release 目录修改容器权限配置 |
| 首次切换如何回滚 | 明确提示上一 venv release 无容器镜像，自动回滚不可用 | 新旧运行时单元不兼容，需维护窗口与人工回退步骤 |
| 容器日志与内存 | Docker `json-file` 轮转（10 MiB × 3），API 256 MiB / worker 192 MiB 且禁用 swap | 适配小内存主机，当前轻量模型实测峰值 RSS 69.2 MiB |

## 验收与上线记录

2026-12-23 首次容器化发布完成：

- 服务器安装 `docker.io 29.1.3` 与 `docker-compose-v2 2.40.3`，安装 root-owned compose 模板、新版 `activate-release.sh`、systemd 单元与 `/etc/textlab/docker-config`，旧 venv 服务在切换前保持运行。
- 首次发布（`d9600dd`，run `51271900051`）在重启 API 时失败：`ProtectHome=true` 隐藏了 `/root/.docker/config.json`，Docker CLI 无法正常发现 compose 插件并报 `unknown flag: --env-file`。单元保留全部沙箱指令，新增空目录 `DOCKER_CONFIG=/etc/textlab/docker-config` 后恢复。
- 修复后发布（`118078d`，run `51273952839`）成功：镜像加载、备份、迁移、软链切换、容器就绪与公网验收全部通过；当前 release 镜像标签与 `image.env` 一致。
- 容器验收：`textlab-api` 与 `textlab-worker` 均以 `10001:10001`、只读根文件系统、`cap_drop=ALL`、`no-new-privileges`、host 网络运行；API 健康检查 healthy，实测内存 API ≈123.3 MiB / 256 MiB、worker ≈87.05 MiB / 192 MiB。
- 合成闭环：通过公网创建单条分析任务返回 202，worker 处理成功并写入 `model_version=char-linear-multidomain-v1`，随后删除该历史记录返回 200。
- CI 的 `backend-image`、后端测试、前端测试与浏览器 E2E 均通过；备份在发布前生成并通过 `pg_restore --list` 校验。
- 回滚演练：基于当前镜像构建临时 drill release，使 `/api/health/ready` 返回 404；激活后 readiness 连续 30 次失败，脚本自动输出 `rollback_ok` 切回 `7dbad17`，容器恢复 healthy 且本机 readiness 返回 200。
- 清理策略：新增 `deploy/scripts/prune-releases.sh`（默认 dry-run，`--apply` 删除），保留当前 release、最近一个其他容器化 release 以及运行中镜像；已安装到 `/usr/local/lib/textlab/prune-releases.sh` 并清理 drill 产物、7 个旧 release（含 5 个旧 venv release）与 2 个旧镜像，磁盘可用空间从 49G 增至 51G。

尚未执行：

- 远端对象存储备份 hook 与外部 uptime/SLO 告警；
- 后续按维护窗口定期执行 `prune-releases.sh` 并观察内存上限是否需要调整。
