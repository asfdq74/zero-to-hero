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

## 验收与未执行项

仓库侧已完成：

- `bash -n deploy/scripts/*.sh` 语法检查通过；
- compose、workflow YAML 解析通过（本地环境无 Docker，未本地构建镜像）；
- `deploy/README.md` 与阶段文档已记录操作边界与人工切换清单。

尚未执行（需人工确认的高影响操作）：

- 在 GitHub Actions 远端运行 `backend-image` 任务；
- 在生产服务器安装 Docker Engine/compose 插件、安装新单元与 compose 模板；
- 首次容器发布、容器内真实分析闭环验收与容器回滚演练。
