# 阶段 4：看板、模型页面与作品集交付

> 主线调整说明：`/models` 模型评测页面及 `/api/models` 已在阶段 6 移除；本文件保留当时的实施与发布记录。
> 状态：前端页面、浏览器 E2E、GitHub Actions 远端 CI、安全部署与线上发布均已完成（PR #1，main run `49501627969` / deploy run `49501955260`）。

## 1. 阶段目标

把前面的数据能力变成完整、可演示的产品界面，并为简历建立可复现证据：

- 个人看板展示总量、情感分布、趋势和代表文本；
- 模型页展示真实版本、离线指标和用户反馈统计；
- 前端覆盖加载、空态、错误、部分失败、删除确认与无障碍；
- CI 在 PR/手动触发时执行后端迁移测试、前端测试/构建/审计；
- README 与阶段文档准确说明现状、边界和复现方法；
- 后续具备不可变 release、原子切换与回滚方案。

## 2. 现状证据

- 当前前端只有个人主页和单页文字分析，历史只是弹窗，没有任务中心、筛选、看板或模型说明。
- 页面卡片初始 `opacity: 0` 依赖 anime.js；若脚本失败或用户启用 reduced-motion，有内容不可见风险。
- 历史弹窗仅支持 Escape，缺少完整 `dialog` 语义、焦点陷阱和焦点恢复。
- 当前 Google Analytics 在 `layout.jsx` 硬编码并默认加载，不符合“隐私优先”定位。
- 保留的访问日志中约 89.1% 为扫描/非法流量；核心分析接口在日志窗口内没有 200 记录，不能虚构用户量或业务影响。
- 旧 README 仍称 SQLite 和课程项目，部署说明与线上实际（无 Node、GitHub Actions 构建）不一致。
- 现有发布 workflow 在每次 push main 后直接上线；代码改造尚未经过测试门禁，不能立即沿用。

## 3. 关键决策

### 决策 1：看板实时 SQL 聚合，不提前加缓存组件

数据量很小，按当前会话、日期和成功状态直接聚合：

- 总量与三类 label 计数；
- 按 UTC 日期分组的趋势；
- 最高/最低分的代表脱敏文本；
- 当前会话反馈正确数与总数。

只有压测证明 P95 超标后才考虑物化视图、缓存或额外索引。

### 决策 2：轻量可视化，不引入大型图表库

分布用 CSS 条形图，趋势用轻量 CSS/SVG。保持静态导出体积小，不在 836 MiB 服务器增加渲染依赖。

### 决策 3：指标缺失就明确显示缺失

模型页在 `metrics` 为空时显示“尚未完成固定语料评测”；绝不展示占位准确率。用户反馈是自选样本，只显示反馈数量，不换算成模型准确率。

### 决策 4：隐私默认关闭第三方分析脚本

前端不再硬编码 GA。只有显式设置 `NEXT_PUBLIC_GA_ID` 且取得用户同意后才加载脚本；分析事件不携带用户输入。默认静态构建不加载第三方分析。

### 决策 5：CI 只做质量门禁，不自动上线

`ci.yml` 仅 PR/手动触发，现包含后端测试/队列 benchmark、前端单测/构建/审计与 Chromium E2E，并上传队列 JSON 和失败 E2E artifact。旧 `deploy.yml` 暂不删除或改写；部署模板见 `deploy/`，待用户确认服务器账号、数据库迁移、备份、原子发布后，再单独修改部署链路。

### 决策 6：作品集文案与真实性绑定

每个简历数字都必须来自仓库内可复现脚本或 CI 产物，并注明数据集是正式还是 smoke、运行平台、并发和样本量。空日志和 15 条旧记录不能包装成“真实用户规模”。

## 4. 问题、决策与解决思路

| 可能遇到的问题 | 决策 / 解决思路 | 验收证据 |
| --- | --- | --- |
| 看板统计与历史列表口径不一致 | 共用同一组筛选条件：当前 `session_id`、`status='succeeded'`、日期范围；测试用 SQL 复算 | 集成测试：合计等于三类之和，趋势合计等于总量 |
| 按本地时区展示导致日趋势偏移 | 数据库按 UTC `date_trunc` 分组；响应返回日期字符串；前端标注日期口径，必要时按本地转换 | 固定日期边界测试跨日记录唯一归档 |
| 代表文本泄露原文 | 只从已脱敏的 `analysis_items` 查询，响应不提供原文 | canary 测试看板响应不含原文 |
| 空数据时图表除零或布局崩溃 | 前端对 total=0 显示空态；百分比计算保护分母 | 空会话构建与页面逻辑测试 |
| 引入图表库导致包体/依赖增加 | CSS/SVG 实现基本柱形与趋势条，不增加运行时依赖 | `npm run build` 输出路由体积对比 |
| 看板查询随数据增长变慢 | 使用现有复合索引；用合成记录跑基准并 `EXPLAIN`；达到预算再优化 | 基准报告记录样本数、硬件、P50/P95 |
| 模型 metrics 为空被误显示成 0 或 100% | 空对象显示“未评测”；仅展示实际存在的字段 | 页面与 API 集成检查 |
| 用户反馈被误写成准确率 | 字段名 `feedback_correct/feedback_total`；页面写“反馈正确数” | API/页面文案审计 |
| 原有动画和弹窗可访问性不足 | 默认 CSS 保持内容可见，仅在不 reduced-motion 时入场；使用语义化表单/状态；弹窗保留时支持 `dialog`/焦点管理 | 键盘 Tab/Escape/reduced-motion 手工验收 |
| 原有 GA 默认加载与隐私定位冲突 | 移除硬编码测量 ID；改为环境变量+用户同意后再注入 | 默认构建 HTML 不含 GA 脚本 |
| CI 审计发现前端依赖漏洞仍失败 | 升级兼容的 Next/依赖并重锁；无法修复时报告具体 advisory 和静态导出适用性，不放宽门禁掩盖 | CI `npm audit --omit=dev --audit-level=high` 结果 |
| CI 测试库与生产方言不一致 | 后端 CI 使用真实 `postgres:16` service，先 Alembic 再 pytest，不用 SQLite 替代 | Actions 配置和本地临时 PG 验证 |
| 文档命令与实际脚本不一致 | README 以实际文件为准；交付前由主代理核对启动命令、环境变量和脚本路径 | 文档命令逐条干跑/静态核对 |
| 新代码被旧 deploy workflow 自动上线 | CI 不触发部署；旧 workflow 暂不改，明确待确认 | 工作流触发器仅 PR/workflow_dispatch |
| 原地发布难以回滚 | 后续设计 `releases/<sha>`、`current` 原子软链、上一版本保留、readiness 失败切回；当前只文档化不执行 | 获准后在 staging 连续发布/回滚演练 |

## 5. 前端目标页面

| 路由 | 核心内容 |
| --- | --- |
| `/text-lab` | 多行/CSV 输入、脱敏预览、创建任务、轮询结果、反馈 |
| `/jobs` | 任务列表、详情、进度、取消、重试、导出 |
| `/history` | label/日期/关键词筛选、游标加载更多、删除、清空 |
| `/dashboard` | 总量、三类占比、趋势、代表脱敏文本、反馈统计 |
| `/models` | 活跃模型、版本、真实评测指标、用户反馈 |

## 6. 实际验收记录（2026-12-15）

- 前端 `npm test`：9/9 通过；`npm run build`：Next.js 16.5.1，Turbopack 编译成功，导出 `/`、`/text-lab`、`/jobs`、`/history`、`/dashboard`、`/models`、`/_not-found` 7 个静态路由；`npm audit --omit=dev --audit-level=high`：0 vulnerabilities。
- 后端：主代理复验隔离 PostgreSQL 16 上 `alembic upgrade head` 与 `19 passed`，总覆盖率 88%；`pip check` 无依赖冲突。
- 前端：`npm test` 9/9、`npm run test:e2e` 9/9（主代理复跑约 39.3s）、Next.js 16.5.1 静态构建通过；生产与完整依赖审计均 0 漏洞。
- CI：`.github/workflows/ci.yml` 通过 YAML 解析，含 `backend`、`frontend`、`e2e` 三个 job，只在 Pull Request 与手动触发时运行；尚未在 GitHub Runner 实际执行。
- 集成修复：API 客户端读取后端 `code` 字段；JobsView 重试按钮只在存在失败项且任务非 running 时展示；移除了 button 上错误的 `listitem` 角色；本地评测脚本补包路径。
- 前端默认构建不注入 GA，模型页在无 metrics 时显示未评测提示；历史与看板只展示脱敏结果。
- 工程模板：`deploy/` 已包含 Nginx、systemd、备份恢复和原子发布/回滚脚本，但 Windows 上未运行 `nginx -t`、`systemd-analyze verify` 或真实备份恢复演练，线上部署尚未执行。过程记录见 `docs/repairs/README.md`。
- 尚未完成：真机/Firefox/WebKit/屏幕阅读器审计、外部告警平台、故意失败回滚演练与线上 Linux 多进程队列压测；公网单条分析与资源读数已完成。

## 7. 验收清单

- [x] `npm test`、`npm run build`、`npm audit --omit=dev --audit-level=high` 有真实结果记录。
- [x] 后端临时 PostgreSQL 迁移、pytest 与 CI YAML 语法通过验证。
- [x] 五个页面的空态、加载、错误、部分失败、删除/下载状态与 390×844 移动端布局由 Playwright E2E 覆盖；其中 503 与 partial/retry 为明确的 route mock。
- [x] 五页真实分析闭环、移动端无横向溢出、键盘焦点与 reduced-motion 通过浏览器验证。
- [x] README 不再包含课程口径、SQLite 当前存储或错误部署前提。
- [x] 所有简历文案只对应已经实现并测得的证据；smoke/旧数据不进入指标。

## 8. 待用户确认的高影响操作

- 修改服务器用户、sudoers、SSH、UFW、Nginx 或 systemd。
- 修改 `.env`、密钥、GitHub Secrets 或生产数据库结构。
- 更新并启用 `deploy.yml`、原子发布脚本、`git push` 或线上发布。
- 删除旧代码/旧资源文件（例如不再使用的课程文件、遗留构建目录）。
