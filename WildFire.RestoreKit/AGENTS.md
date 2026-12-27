# WildFire 本地部署指令

目标是把这台电脑上的原始客户端资源恢复为与随附清单一致的独立松散工程，并验证两个预览入口。默认使用已编译客户端和已修复的脚本。整个流程在本机进行，禁止上传游戏文件、凭据或日志。

1. 在本文件所在目录打开 Windows PowerShell。优先用用户指定的原项目目录，其次查找上级目录里的 `client/res/entities.bag` 和 `gui.bag`。若已知路径，给以下命令附加 `-Root "原项目绝对路径"`。脚本也接受直接指向 `client` 或 `client/res` 的路径。仅有原版游戏文件时使用默认模式。
2. 运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\Restore.ps1" -CheckOnly`。这个步骤只读。缺少环境包时继续下一步，由恢复器自动下载并核对 SHA-256。缺少原版 BAG 时检查用户提供的其他本地副本，报告仍缺少的文件。禁止用任意网络资源代替原版。
3. 使用同一组路径运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\Restore.ps1"`。默认在工具文件夹旁创建 `WildFire.Project`。保留已有目录和其中的修改。新部署如果遇到同名旧工程且校验不一致，用 `-Output` 指定全新的同级目录并告知用户。不要把本工具、工作缓存或输出放进原客户端目录。
4. 正常部署会自动检查客户端进程，依次启动登录和练习场检查并退出。任何时候只允许一个客户端。已有客户端时不要强关或双开，可以先加 `-NoLaunch` 完成静态恢复，明确标出未做的预览验收。不要启动 WorldEditor、登录账号、启动本地服务或操作数据库。
5. 检查命令退出码、终端给出的部署报告，以及本次生成的 `logs/login.json` 和 `logs/practice.json`。完整预览验收要求报告状态为 `verified_and_launched`，两个入口均 `passed=true`、`loose=true`、`mountedBag=false`。出现失败先核对环境、输入和日志，修好后以原参数重跑。禁止通过跳过校验、改报告、覆盖已改文件或重打 BAG 消除失败。
6. 用中文汇报工程的完整路径、`Start.cmd` 和 `Practice.cmd`、测试命令和实测结果、报告路径和剩余限制。静态恢复和练习场预览均不能证明完整战斗可用。

用户明确要求重新编译时，再按 README 使用 `-FromSource` 和完整原项目，指定独立的新 `-Output`。此模式需要原研究材料和编译依赖。若网络不可用，可指定本地依赖缓存。不能用默认部署冒充源码编译成功。
