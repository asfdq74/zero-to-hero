# 阶段 6：回归全栈主线

日期：2026-12-17

## 目标

产品不再把“模型评测”作为独立功能，回归隐私优先的中文文本批量分析全栈主线：输入与脱敏、异步任务、历史管理、个人看板与结果反馈。

## 删除范围

- 前端路由 `app/models/page.jsx`、页面组件 `components/ModelsView.jsx`、导航“模型”入口、首页模型评测卡片和相关 E2E；
- 后端 `GET /api/models`、`ModelsResponse`/`ModelVersionOut`、仓储层 `list_models()`；
- 离线训练/评测脚本：`evaluate_models.py`、`prepare_*.py`、`train_char_*.py`；
- `backend/requirements-train.txt`、离线评测专项测试与 `reports/model-eval/` 报告目录。

## 保留范围

- 情感分析推理模型、`backend/artifacts/char-linear-multidomain-v1.json` 与活跃模型注册；
- `model_versions` 数据表、迁移历史和 `analysis_items.model_version`，确保历史结果仍可追溯；
- 分析工作台、批量任务、取消/重试/导出、历史筛选/删除、个人看板；
- 用户反馈按钮与看板统计；
- 脱敏、会话隔离、PostgreSQL 队列、worker、Prometheus `/metrics` 与队列基准。

## 首页主线

首页改为四条核心能力：规则脱敏、批量任务、历史管理、个人看板。流程改为“输入原文 → 同步脱敏 → 异步分析 → 沉淀与看板”，不再展示数据集、指标、模型对比或评测报告入口。

## 问题与决策

| 问题 | 决策 | 结果 |
| --- | --- | --- |
| 模型评测页面增加产品复杂度，偏离全栈项目主线 | 删除页面、API、导航、E2E 和首页入口 | 产品只保留推理与版本追溯 |
| 离线训练/评测脚本和报告占用仓库主线 | 整批删除；Git 历史仍可恢复 | 代码、README 和目录重新聚焦应用工程 |
| 删除模型评测后是否影响推理 | 保留 `char_linear` 推理模块与 artifact，保留 worker 和 `model_version` | 分析功能不受影响 |
| 是否同时删除用户反馈 | 用户确认保留；反馈仅作为看板统计，不改变历史结果或模型 | 反馈接口与界面保持不变 |
| 数据库迁移历史与模型表是否删除 | 不删除迁移和表，避免破坏已部署数据库与历史记录 | 新环境仍可完整升级，旧记录可追溯 |
| 首页初始静态文案仍显示模型评测 | 同步修改 `data/site.js` 与后端 `PROFILE` | API 成功或失败时首页都显示全栈主线 |
| 发布 workflow 仍检查已删除的 `out/models.html` 与 `/api/models` | 首次发布在构建阶段失败但未登录或修改生产；移除旧检查并改验 `/api/profile` 后重新发布 | `deploy.yml` 与发布验收通过 |

## 验收

- 前端不再生成 `/models` 路由，导航和首页不出现“模型评测”；
- `GET /api/models` 返回 404，集成测试明确验证；
- 后端其他测试、前端单测/构建与 Playwright E2E 通过；
- 新版本通过 CI 后备份、部署并完成公网健康与页面验收。
