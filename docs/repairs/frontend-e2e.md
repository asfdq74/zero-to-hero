# 前端 E2E 修复记录（2026-12-15）

## 初始缺口

- 只有 `lib/text-utils.mjs` 的 9 个纯函数测试，没有真实浏览器回归。
- 未自动覆盖分析、脱敏预览、任务轮询、历史、看板、模型页、下载、删除等页面闭环。
- 未验证 Next.js 16 的 hydration、路由播报器、移动端横向溢出、键盘焦点和 `prefers-reduced-motion`。

## 环境与配置

- 浏览器：本机检测到 Chrome 与 Edge，本地使用 `channel: "chrome"`，未下载额外浏览器。
- 依赖：项目内安装 `@playwright/test@1.66.0` 作为 devDependency，未安装全局依赖。
- 测试服务：
  - 临时 PostgreSQL：`127.0.0.1` 随机空闲端口，由 `tests/e2e/run-e2e.mjs` 创建、停止和删除；
  - 测试数据库：`textlab_e2e`；
  - FastAPI：`127.0.0.1:8010`；
  - Next.js：`127.0.0.1:3010`。
- 数据库保护：`global-setup.mjs` 只接受本机且数据库名包含 `test` 或 `e2e` 的连接串，拒绝生产库。
- 迁移顺序：后端 `webServer` 命令先执行 `python -m alembic upgrade head`，再启动 uvicorn。
- CI 兼容：Linux 上不指定 Chrome channel，使用 Playwright Chromium。`.github/workflows/ci.yml` 的 `e2e` job 已配置 PostgreSQL 16、隔离 `E2E_DATABASE_URL`、`npx playwright install --with-deps chromium` 与失败产物上传；GitHub 远端 Actions 尚未实际运行。
- 产物策略：`output/playwright` + `preserveOutput: "failures-only"`；失败保留截图和 trace，成功自动删除 `.last-run.json` 与空输出目录。

## 首次失败与修复

### 1. WebServer 先于 globalSetup 启动

- 现象：`npm run test:e2e` 首次运行，FastAPI 启动时报 `UndefinedTable: relation "model_versions" does not exist`，Playwright 判定 webServer 启动失败。
- 根因：当前 Playwright 生命周期中，配置的 `webServer` 在 `globalSetup` 前就启动，迁移尚未执行。
- 修复：在 `playwright.config.mjs` 的 backend `webServer.command` 前置 `alembic upgrade head`；`globalSetup` 保留为幂等迁移与测试库保护。
- 结果：后端先迁移 `0001_textlab_v2`、`0002_char_nb_ccsd_v2`，`/api/health/ready` 就绪，测试开始执行。

### 2. Next.js 路由播报器也是 `role="alert"`

- 现象：第二次运行 7 passed、2 failed。错误态测试使用 `getByRole("alert")` 时严格模式命中两个元素。
- 根因：Next.js 16 自带 `#__next-route-announcer__` 也是 `role="alert"`，与应用错误 `<p class="lab-error" role="alert">` 同时存在。
- 修复：测试断言限定为 `p.lab-error[role="alert"]`，没有放宽应用错误提示。
- 结果：模型页 503 与工作台提交 503 的错误文案正确展示。

### 3. React hydration 前调用输入

- 现象：第三次运行 8 passed、1 failed；工作台错误态测试中，输入被拼接为“输入失败时保留这段文本今天的风很轻……”。
- 根因：测试在 Next.js 开发服务的 React hydration 完成前调用 `fill()`，随后受控 textarea 的初始 React 状态与 DOM 值叠加。该问题只在极早的自动化输入时序出现，正常界面文案/错误处理正确。
- 修复：工作台测试改为 `page.goto("/text-lab", { waitUntil: "networkidle" })`，等待客户端脚本水合后再输入；未添加固定 sleep。
- 结果：错误时原输入保持不变，错误提示为“分析服务暂时不可用”。

## 测试场景清单

| 文件 | 场景 | 类型 |
| --- | --- | --- |
| `home.spec.mjs` | 首页产品文案、旧“关于我”消失、核心 CTA、导航 `aria-current` | 真实服务 |
| `workflow.spec.mjs` | 两段批量文本：手机号/邮箱脱敏预览 → 提交 → 轮询成功 → 脱敏结果/模型版本/情感标签 → 反馈 | 真实服务 |
| `workflow.spec.mjs` | 任务列表/详情 → CSV/JSON 下载 → 无原始敏感值、CSV 公式前缀安全、模型版本持久化 | 真实服务 |
| `workflow.spec.mjs` | 看板总数/分布/代表文本/日期筛选；历史关键词与标签筛选、单条删除、清空；清空后任务中心空态 | 真实服务 |
| `workflow.spec.mjs` | CSV 文件导入、条数与字数校验、编辑器回填 | 真实前端 |
| `workflow.spec.mjs` | 模型页展示 `char-nb-ccsd-v2` 0.8647 与 SnowNLP 0.3848，无虚假“尚未评测” | 真实服务 |
| `states.spec.mjs` | 模型页延迟加载 → 503 错误态 | 路由模拟 |
| `states.spec.mjs` | 工作台提交 503 时保留输入并显示错误 | 路由模拟 |
| `states.spec.mjs` | 任务 `partial` 详情、错误码、重试失败项、成功后 `queued` 状态 | 路由模拟 |
| `accessibility.spec.mjs` | 首页 reduced-motion 卡片保持可见；Tab 顺序、focus-visible 轮廓、键盘 Enter 导航 | 真实服务 |
| `accessibility.spec.mjs` | 390×844 移动端六个主要路由无横向溢出 | 真实服务 |

说明：真实后端场景使用隔离 PostgreSQL 与真实轻量模型；仅“503 错误态”和“partial/retry”使用 Playwright 路由模拟，以满足故障注入而不修改生产代码。

## 最终验证

在仓库根目录执行：

```powershell
npm run test:e2e
npm test
npm run build
npm audit --omit=dev --audit-level=high
npm audit --audit-level=high
```

实际结果：

- 完整 E2E：**9 passed**（Chromium/Chrome，43s 左右，单 worker）
- 主代理独立复跑：**9 passed**（39.3s），随后自动清理成功运行的输出目录与临时 PostgreSQL
- 状态子集回归：**3 passed**（25.5s），并确认成功后自动清理 `output/`、临时 PostgreSQL 与 3010/8010 端口
- 原有单测：**9/9 passed**
- Next.js 16.5.1 静态构建：通过，7 个路由
- 生产依赖审计：**0 vulnerabilities**
- 含 devDependencies 审计：**0 vulnerabilities**
- `git diff --check`：无空白错误

## 清理结果

- `tests/e2e/run-e2e.mjs` 的 `finally` 始终停止并删除本次 `textlab-e2e-pg-*` 临时目录，删除前校验绝对路径位于系统临时目录且名称前缀匹配。
- Playwright `webServer` 自动停止 FastAPI 与 Next.js；测试结束后 `3010/8010` 无监听。
- 成功运行后自动删除 `output/playwright/.last-run.json` 与空目录；失败时保留截图、error context 和 trace 供排查。

## 剩余限制

- 当前 E2E 针对 `next dev`，未直接测试静态导出经 Nginx 托管的最终生产拓扑。
- 只运行 Chromium/Chrome；Firefox、WebKit 与真实移动设备未覆盖。
- 键盘焦点测试覆盖了首页导航与 reduced-motion，不等价于完整屏幕阅读器审计。
- 路由模拟只验证前端状态机；真实部分失败、重试与租约恢复仍由后端 PostgreSQL 集成测试负责。
- CI 模板已补齐 Playwright Chromium 与隔离数据库配置，但尚未在 GitHub Runner 上实际执行。
- 失败运行会保留 `output/playwright` 下的 trace/截图，问题解决后需清理或由 CI 作为失败附件上传。
