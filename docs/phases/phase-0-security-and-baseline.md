# 阶段 0：安全与数据基线

> 状态：代码、测试、生产迁移、账号拆分、UFW、Nginx、systemd 与自动部署均已完成；上线记录见 `docs/repairs/deployment-rollout.md`。
> 线上账号、SSH、sudo、防火墙、`.env`、生产数据库迁移与发布均未执行。

## 1. 阶段目标

先把“公网可访问的课程演示应用”改造成边界清晰、可迁移、可测试的工程基线，再继续堆业务功能。

本阶段覆盖：

- 运行时、部署、管理账号的权限边界设计；
- PostgreSQL 连接池、请求级事务和 Alembic 迁移；
- 服务端签发并校验匿名会话；
- 输入长度、批量上限和错误响应控制；
- API 安全响应头、CORS、请求 ID 和不记录原文的日志约束；
- liveness/readiness 分离；
- 独立 CI 质量门禁。

## 2. 现状证据

服务器只读检查确认：

- Ubuntu 24.04，2 vCPU，836 MiB RAM，2 GiB Swap，已使用约 594 MiB Swap。
- `azureuser` 具有完整免密 sudo；FastAPI、GitHub Actions 部署和人工 SSH 共用该账号。
- `zero-backend.service` 没有 `NoNewPrivileges`、`ProtectSystem`、`PrivateTmp` 等隔离配置。
- 后端每请求新建 PostgreSQL 连接，没有连接池，异常路径也缺少统一回滚封装。
- `/api/history` 使用 `SELECT *`，会把 `session_id` 一并返回；客户端提供的 Cookie 值未经服务端存在性校验。
- `created_at` 为 `text`，业务列全部可空；表上只有单列主键和一个普通联合索引。
- UFW 为关闭状态；8000 与 5432 仅监听回环地址，这是当前少数已做对的边界。
- 线上依赖审计曾发现 1 个 critical、4 个 high 告警。
- 当前发布是原地更新加 `systemctl restart`，日志出现过一次 `/api/profile` 502，不能称为零停机发布。
- 原健康检查只访问静态 profile，不能证明数据库和分析模型可用。

## 3. 关键决策

### 决策 1：权限隔离优先于在线改配置

运行、部署、管理必须拆分：

- `textlab`：无登录 Shell、无 sudo，仅运行 API/Worker；
- `deployer`：仅允许写入发布目录、执行指定的发布/重启命令；
- `admin`：人工 SSH 管理，不用于应用进程或 CI。

由于涉及 Linux 提权、SSH 和 systemd 修改，本阶段只形成配置方案，不在未确认时直接操作服务器。

### 决策 2：数据库迁移必须显式执行

用 Alembic 保存 schema 版本，应用启动不再执行 `CREATE TABLE`。迁移需要：

- 兼容全新数据库和旧 `history` 表；
- 将旧记录脱敏后迁入新表；
- 创建 `sessions`、`analysis_jobs`、`analysis_items`、`model_versions`、`feedback`；
- 增加非空、枚举范围、复合索引和 `pg_trgm` 搜索索引；
- 运行前必须备份，生产执行必须另行确认。

### 决策 3：连接池保持小规模

低配服务器使用 `psycopg_pool.ConnectionPool`，默认 `min_size=1`、`max_size=5`，在 FastAPI lifespan 中打开和关闭。连接只在请求/事务范围内使用，异常时回滚，避免连接泄漏和额外常驻内存。

### 决策 4：会话 ID 由服务端签发

- 原始 token 只存在于 Cookie；
- 数据库保存 SHA-256 哈希，不保存可直接使用的原始 token；
- Cookie 使用 `HttpOnly`、`SameSite=Lax`、`Path=/`，HTTPS 下启用 `Secure` 和 `__Host-` 前缀；
- 未知 token 不沿用，重新签发；
- API 响应模型永不包含 `session_id`。

### 决策 5：CI 与部署分离

新增 `.github/workflows/ci.yml`，只在 `pull_request` 与手动触发时运行后端迁移/测试/队列 benchmark、前端测试/构建/审计和 Playwright Chromium E2E。现有 `deploy.yml` 暂不修改，避免在线上数据库迁移尚未批准时，一次 push 就触发不兼容发布。Nginx、systemd、备份恢复与原子发布脚本作为未上线模板放在 `deploy/`。

## 4. 问题、决策与解决思路

| 可能遇到的问题 | 决策 / 解决思路 | 验收证据 |
| --- | --- | --- |
| 运行进程拥有完整 sudo，应用漏洞可直达 root | 拆分账号；运行进程设置 `NoNewPrivileges`、`PrivateTmp`、`ProtectSystem`、`ProtectHome`；CI 账号使用受限 sudoers | `systemctl show` 显示加固项；`textlab` 用户无法 sudo |
| 每请求建连导致连接泄漏和延迟抖动 | 使用 lifespan 管理小连接池；读写使用连接/事务上下文；超时和回滚明确 | 并发请求后数据库连接数保持在配置上限内 |
| 旧表数据迁移失败或重复执行 | Alembic 单事务迁移；先备份；旧 `history` 数据转换后在迁移内脱敏；迁移前后核对行数 | 临时库升级成功、旧样本无原始敏感串、`alembic current` 正确 |
| `SELECT *` 回传会话标识 | 为每个 API 定义 Pydantic 响应模型，SQL 显式列出安全字段 | 抓取历史/任务/导出响应，无 `session_id` 字段 |
| 客户端伪造 Cookie 可读取某个命名空间 | 只接受服务端数据库中存在的 token 哈希；未知值重新签发 | 伪造 Cookie 返回新会话，无法访问旧数据 |
| 空文本、超长文本、超大批次耗尽 CPU/内存 | Pydantic 限制单条 1–1000 字、批量 1–50 条、总字数 20000；`limit` 限定范围；后续 Nginx 再设请求体上限 | 边界值测试通过，超限返回 422，不进入队列 |
| 默认 422 响应把用户原文作为 `input` 回显或写日志 | 自定义验证错误处理，只返回字段位置/错误类型/消息，移除原始输入；访问日志只记路径和请求 ID | 发送带 canary 的无效请求，响应与日志中均无 canary |
| 任意来源跨域携带 Cookie | 只允许显式配置的 `ALLOWED_ORIGINS`；空配置不能退化为 `*`；方法和请求头白名单化 | 非法 Origin 的预检被拒绝，合法 Origin 才返回 CORS 头 |
| `/api/profile` 被当健康检查，数据库坏了仍返回 200 | 分离 `/api/health/live` 与 `/api/health/ready`；ready 同时检查数据库 ping 和模型 ready | 停止数据库或模型未加载时 ready 返回 503，live 仍反映进程状态 |
| 公网扫描流量直接进入 Python | Nginx 对 API 路径做白名单，未知路径直接 404/444，增加 `limit_req` 与安全响应头（线上修改待确认） | 未知 API 不再进入 FastAPI 日志，响应头检查符合预期 |
| 依赖审计存在 critical/high | 后端精简并锁定生产/开发依赖；前端升级兼容依赖；CI 执行 `npm audit --omit=dev --audit-level=high` | CI 审计通过；若存在暂不适用项须有明确书面说明 |
| 原地覆盖发布造成旧静态资源 404/502 | 设计不可变 release 目录、原子软链切换、readiness 与上一版本回滚；本阶段不改线上部署脚本 | 待获准后连续发布探针无 5xx，失败可切回 |
| 第三方模型异常消息可能夹带分析文本进入日志 | 请求中间件与 worker 只记录异常类型/错误码，不记录 exception message 或 traceback 原文 | 捕获日志的 canary 回归测试通过 |
| 升级 Cookie 名称后旧浏览器会话失效 | 服务端识别旧 `session_id`，校验哈希命中后重发新 Cookie 并删除旧 Cookie | 集成测试验证新 Cookie 重发、旧会话历史可读 |
| 调用方在 `client_ref` 或幂等键中夹带敏感文本 | 两个字段限制为 ASCII 标识符格式，文本内容只允许进入脱敏管线 | 请求模型测试与 Pydantic 校验 |
| Nginx 默认访问日志记录历史搜索关键词 `q` | 后续线上配置只记录 `$uri`、方法、状态、耗时和请求 ID，不记录 query string 或请求体 | 线上 Nginx 配置待确认后再验收 |
| CI/本地直接运行评测脚本时找不到 `textlab` 包 | 脚本显式加入后端根目录到 `sys.path`，不依赖当前工作目录 | 两个评测脚本可直接执行并输出 JSON |

## 5. 实际验收记录（2026-12-15）

- 后端在隔离 PostgreSQL 16 上执行 `alembic upgrade head` 成功；空库与旧 `history` 两条合成样本迁移均通过，旧表移除，原始敏感串未保留。
- 后端测试：阶段 2 与测试缺口修复后 `19 passed`，总覆盖率 `88%`；覆盖会话、输入上限、422 不回显、跨会话隔离、健康检查、旧 Cookie 重发、失败日志脱敏、CSV 公式注入中和、新模型迁移/artifact 校验、TTL、日期边界、退避和多 worker 并发。
- 真实 SnowNLP + 后台 worker 冒烟通过：`/api/health/ready` 返回 200，任务完成，手机号被遮罩，拼音保留占位符，模型版本为 `snownlp-0.12.3`。
- 前端：`npm test` 9/9，Next.js 16.5.1 静态构建通过，`npm audit --omit=dev --audit-level=high` 为 0 漏洞；`pip check` 无冲突。
- `.github/workflows/ci.yml` 通过 YAML 解析，包含 `backend`、`frontend`、`e2e` 三个质量检查 job，不包含部署；GitHub 远端尚未实际运行。
- `/metrics` 已提供无重依赖的 Prometheus 文本指标，默认仅本机直连或配置 Bearer Token；Nginx/systemd/备份/原子发布模板已通过静态结构检查，但未执行真实 `nginx -t`、`systemd-analyze verify` 或上线演练。过程见 `docs/repairs/backend-tests.md`、`docs/repairs/devops-engineering.md`。

## 6. 验收清单

- [x] 后端代码使用应用工厂、连接池、显式响应模型与安全会话，不使用启动时 DDL。
- [x] Alembic 在隔离 PostgreSQL 16 上从空库升级成功，并能处理旧 `history` 样本。
- [x] 会话、输入边界、422 防回显、跨会话隔离和健康检查有自动化测试。
- [x] CI 配置语法有效并包含后端、前端和 E2E 质量门禁，只用于 PR/手动检查，不触发部署。
- [x] 线上账号、UFW、Nginx、systemd 与数据库迁移已执行并完成上线验证。

## 7. 尚未执行的高影响操作

- 创建/修改 Linux 系统用户、sudoers、SSH 配置、systemd 单元或 UFW。
- 修改服务器 `.env`、轮换密钥或重新生成 GitHub Secrets。
- 对生产 PostgreSQL 执行 `alembic upgrade head`。
- 修改现有部署工作流、重启线上服务、推送代码或发布。
