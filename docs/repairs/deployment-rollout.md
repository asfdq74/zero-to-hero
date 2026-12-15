# 生产发布与上线闭环记录

日期：2026-12-15

## 发布结果

- 新版地址：https://asdfq.de5.net
- 仓库：https://github.com/asfdq74/zero-to-hero
- PR：https://github.com/asfdq74/zero-to-hero/pull/1
- 合并提交：`3b1a2c53fe88f1a885abe2f3b8e2769dcd002453`
- main 质量检查：run `49501627969`，backend、frontend、e2e 全部成功
- 自动发布：run `49501955260`，workflow_run 触发并成功
- 当前运行模式：`textlab-api.service` 与 `textlab-worker.service` 分别运行，`WORKER_INPROCESS=false`
- 备份 timer：`textlab-backup.timer` active，计划每日 UTC 03:30 执行

## 发布前完成的修复

1. **模型 artifact 跨平台校验**：Windows Git 归档换行差异导致首次 PR 远端 CI 校验失败；移除 artifact 末尾误加换行后恢复已审计 SHA-256，CI 重跑通过。
2. **Nginx UUID 正则语法**：`nginx -t` 发现未加引号的 `{36}` 被解析为块起始符；改为带引号的正则后语法通过。
3. **旧 schema 恢复报告**：恢复脚本改为条件检查新旧表，既能恢复旧 `history` 备份，也能核对新表计数。
4. **占位符推理干扰**：生产首次合成冒烟发现 `[手机号#1]` 被直接送入模型，把“我对这次服务非常满意”误判为偏消极；worker 现于推理前移除占位符，展示与拼音仍保留占位符，新增单元/集成回归测试并重新发布。
5. **自动备份发布**：`activate-release.sh` 增加 `--create-backup`，自动执行备份服务并选取最新可读 dump。
6. **CI/部署拆分**：main 质量检查成功后由 `workflow_run` 触发部署；部署账号为受限 `deployer`，只可免密执行发布脚本。

## 服务器实施

- 创建无 sudo 的 `textlab` 系统用户运行 API/worker。
- 创建受限 `deployer` 用户和独立 SSH 密钥，sudoers 仅允许 `/usr/local/lib/textlab/activate-release.sh *`。
- 数据库拆分 `textlab_runtime`（DML）、`textlab_backup`（只读）与既有 `textlab_backend`（迁移）角色；密码仅在 root-only 配置文件中，不进入仓库或日志。
- 运行 `textlab-backup.service` 成功生成并校验 custom-format 备份；在 `textlab_restore_staging` 恢复旧库并演练 `0001/0002` 迁移，确认 `legacy_history=15`、迁移后 `analysis_items=15`、`sessions=7`、active model 与 macro-F1 正确。
- 停止并禁用旧 `zero-backend.service`；启用新 API、worker 与备份 timer。
- 切换 Nginx 至新站点配置；公网验证首页、五个子页面、readiness、模型接口均返回 200；未知 `/api/*` 返回 404；公网 `/metrics` 返回 403，本机经 Nginx 返回 200。
- 启用 UFW，仅放行 22/80/443；SSH 禁 X11、root 登录、密码与键盘交互认证。

## 上线后验证

- 活跃模型：`char-nb-ccsd-v2`；SnowNLP 保留离线指标 0.3848。
- 真实 HTTPS 合成闭环：手机号替换为 `[手机号#1]`，拼音保留占位符，`model_version=char-nb-ccsd-v2`，文本“我对这次服务非常满意”在修复后判为偏积极、分数 1.0；测试记录已从历史删除。
- 旧 15 条记录迁移后由 worker 按 30 天 TTL 清理 12 条过期终态记录，保留 3 条近期记录；旧 `history` 表移除。
- 进程内存：API `VmRSS≈154.8 MiB`，worker `VmRSS≈113.1 MiB`、`VmSwap=0`；主机可用内存约 363 MiB。
- `systemd-analyze verify` 通过；`textlab` 用户不可使用 sudo；API/worker 均启用 `NoNewPrivileges`、`PrivateTmp`、`ProtectHome`、`ProtectSystem=strict`。
- GitHub 仓库描述与主页链接已更新为正式项目地址。

## 尚未执行

- 尚未配置远端对象存储备份 hook、外部 uptime/SLO 告警平台。
- 尚未执行故意令 readiness 失败的发布回滚演练。
- 尚未对公网接口做持续并发压测；生产只验证了单条真实闭环与资源读数。
