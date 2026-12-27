# WildFire Rebuild 使用约定

此目录只存放可审阅源码、恢复清单、双语介绍和截图。阅读、测试或修改代码时无须启动客户端。

如果用户要求部署，在本目录运行 `.\Import-Kit.cmd -CheckOnly`。使用用户提供的私有恢复包，或在上一级寻找 `WildFire.RestoreKit.zip` 及完整同名目录。指定位置时使用 `-Kit`。确认通过后以同一参数去掉 `-CheckOnly` 导入。禁止联网寻找游戏资源或上传本地文件。

接着按 [部署指令](WildFire.RestoreKit/AGENTS.md) 进行。恢复器只读原版 `client/res`，缺少环境包时可在本地自动补齐。保持单客户端，启动前检查 `Get-Process wf,bwclient_h -ErrorAction SilentlyContinue`。只验证登录布局与练习场预览，无需登录、启动服务器或 WorldEditor。不要改动原版文件、覆盖已有修改或触碰账号数据库。

验收需报告使用的命令、退出状态、生成位置以及两份 JSON 的 `passed`、`loose`、`mountedBag`。把文件校验、预览、完整战斗和编辑器保存分别报告。项目仍有未还原资源。仅在用户明确要求时另行验证战斗或编辑器。

用户可见的变更和版本发布按 [版本维护流程](CONTRIBUTING.md#release-workflow) 更新中英文记录。版本与更新摘要以 [docs/releases.json](docs/releases.json) 为准，使用 `python -B tools/sync_release.py` 检查同步状态。

修改前先运行 `python -B tools/check_repo.py`。引擎源码快照和工具受字节级校验保护，调整步骤见 [CONTRIBUTING.md](CONTRIBUTING.md)。提交前确认未跟踪任何原版资源、私有差异、依赖、账号、绝对用户路径和本机报告。
