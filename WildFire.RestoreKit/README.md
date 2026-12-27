# WildFire 一键恢复

把整个 `WildFire.RestoreKit` 文件夹复制到原项目根目录，与 `client` 并列。如果拿到压缩包，请先完整解压。在文件夹内双击 **Restore.cmd**，或者把下面一句话发给能访问该目录的 AI。

> 请按 WildFire.RestoreKit/AGENTS.md 自动检查并补齐环境，从原版 client/res 恢复独立工程，验收登录和练习场预览，保留原项目并告诉我启动路径。

部署前只需准备原版资源和本工具，默认会生成以下目录。

```text
WildFire/
├─ client/res/                 原版资源包（只读）
├─ WildFire.RestoreKit/        本工具，整夹保留
├─ WildFire.Project/           生成的独立工程
│  ├─ Start.cmd                登录界面预览
│  ├─ Practice.cmd             练习场与角色预览
│  ├─ res/scripts/             可编辑 Python 2.7 脚本和实体定义
│  ├─ res/                     松散资源
│  └─ bin/client/win32/        适配后的 Win32 客户端及本地 DLL
└─ .WildFire.Setup/            环境缓存、报告和可选的源码工作目录
```

## 默认部署

需要 Windows 10/11 x64、Windows PowerShell 5.1、可用的 Direct3D 9 图形环境，建议准备至少 5 GiB 可用空间。首次恢复并执行两次启动测试需要几分钟。测试会先检查是否已有客户端，随后依次运行登录和练习场检查并关闭各自进程。请在普通用户桌面上运行。没有可用图形环境时可先用 `-NoLaunch`。

默认模式只从 `client/res` 读取 [清单](data/inputs.json) 中的 26 个 BAG，不需要研究目录、旧工作区、WorldEditor、Visual Studio、系统 Python 或 Git。按索引读取 36,477 个文件，每个记录都校验内容和预期 SHA-256。其余内容来自本地生成的差异包，包含已修复脚本、引擎适配、着色器、场景和预编译的程序。共校验 50,063 个项目文件，其中资源 50,051 个，另随项目放置两个 x86 运行库 DLL。部署完成后，客户端从新工程的松散目录读取资源，无需挂载或再打包 BAG。

工具内含私有 Python、读取组件和 VC141 x86 运行库的离线包。启动前检查文件大小和 SHA-256。缺包时按 [环境清单](data/environment.json) 从固定 HTTPS 地址下载，验证后才解压。依赖只放在工作目录和新工程内，不改系统 PATH、注册表或 Python 包目录。不会下载游戏资源、系统驱动或替换原版客户端。工具的数据文件和脚本也有独立的 [完整性清单](data/checksums.json)。

## 指定位置或只做检查

以下命令在本文件夹里执行。原项目可以是完整工程、`client` 或 `client/res` 目录。省略 `-Root` 时从环境变量 `WF_PROJECT_ROOT`、工具和工作目录的上级查找。需要跨盘或独立命名时指定 `-Output` 和 `-Work`。建议使用较短的本地路径，避免分号和目录联接。

```powershell
# 指定输入和全新输出。可加 -Offline 禁止下载
.\Restore.cmd -Root "D:\WildFire" -Output "D:\Projects\WildFire.Project"

# 只检查输入、工具、依赖包和空间。不会下载、解包、启动或写入
.\Restore.cmd -CheckOnly -Root "D:\WildFire"

# 实际补齐私有依赖并核对原包索引，先不写新工程
.\Restore.cmd -PrepareOnly -Root "D:\WildFire"

# 只恢复和校验文件，先不启动
.\Restore.cmd -NoLaunch -Root "D:\WildFire"

# 仅校验已有独立工程，不需要原包，也不会启动
.\Restore.cmd -VerifyOnly -Output "D:\Projects\WildFire.Project" -Offline
```

**已有目录会保留。** 中断后用原参数再运行。默认模式会复验临时目录中的完整文件并继续。所有文件通过校验后才发布新目录。目标已经存在时会先比对基线，发现用户编辑或丢失文件就停止。需要新副本时换一个 `-Output`。日常修改直接在新工程里进行，之后使用它的两个 `.cmd` 入口，不必重新部署。可用 `-Seconds 100` 延长每次预览的检查时间。

## 从源码重新编译

只有需要重新编译 C++ 客户端或重新恢复实体脚本时才选这个模式。请提供包含 `client`、`research/ENTITIES_PY`、`research/UNPACK3/entities`、`viewer-webgpu` 和 `wfsrv` 的完整原项目。首次编译建议可用空间 20 GiB 以上，并把工作目录放在较短、仅含英文字符的本地路径。开发输入与运行输出分开放置。

```powershell
.\Restore.cmd -FromSource -Root "D:\WildFire" -Work "D:\WFBuild" -Output "D:\WFSource.Project" -Jobs 6
```

- `-FromSource -PrepareOnly` 先准备环境。脚本检查 Git，找不到合适版本时下载便携 MinGit。检出固定版本的两套引擎输入，并按锁文件核验 MSVC、Windows SDK、DirectX、CMake、Ninja 和 Python 依赖。工程的引擎适配、脚本恢复和导出代码在 `data/sources.zip`，展开到 `-Work` 下的 `source`。
- 首次在线获取引擎需要能访问 GitHub，编译工具来自微软、NuGet 和 PyPI。已有缓存时可追加 `-Cache "D:\OldWork\.tmp" -Offline`。这个目录应包含可验证的 `bw14`、`bw-assets` Git 检出目录，以及 `vc`、`sdk` 的原始依赖包和 `cmake-tools` 或 `wheels`。缓存仅供读取。离线模式还需要可用的 Git 或已缓存的 MinGit。
- 源码模式重新编译客户端、恢复并编译脚本，再从原始资源装配独立工程。针对 Git 换行差异，只有转换后与参考摘要完全相同才写入临时资源。旧引擎生成的 55 个着色器缓存随工具提供。场景着色器由构建工具重新生成。新编译的 EXE 和语音 DLL 对照本机实际构建文件核验，摘要保存在 `source-build.json` 和工作目录中。
- 工具不覆盖已有目标或已改过的源码。要从头重新编译，选择新的 `-Work` 和 `-Output`。单独移动源码版后可直接用工程启动器，或用 `-VerifyOnly` 校对搬迁后的文件。自动启动一个已经存在的源码版时需保留与该路径对应的原工作记录。

## 查看结果和排查

每次实际准备、部署或复验都会在工作目录的 `reports/` 生成 JSON。正常完整部署应返回退出码 0，并显示 `DONE verified_and_launched`。仅文件检查的成功状态为 `files_verified`。具体运行结果看新工程 `logs/login.json`、`logs/practice.json`，两者均应有 `passed=true`、`loose=true`、`mountedBag=false`。构建失败看工作目录 `source/port/build/desktop/logs/`，客户端失败看工程 `bin/client/win32/x9-client.log`。同一时刻只允许一个客户端，不要关闭其他用户的进程。

资源版本不一致时，恢复器会显示出错的包或文件。请保留原项目，使用同版本的本地资源重试。自动化不会联网寻找缺失的游戏文件，不会修改原包、登录账号或重置数据库。

**验收范围**为当前这版独立工程，含登录界面、练习场场景和角色预览。它没有恢复原游戏所有未命名资源，也不提供联网服务、完整实战或 WorldEditor 保存兼容性保证。原始清单仍缺少 `gamma/system/battle/multikill/tips_bg.wap`。脚本通过编译不代表运行行为完全等价。详细实测见 [验收记录](VERIFICATION.md)。

此文件夹含本机原项目的适配成果，供持有原项目的用户本地迁移。引擎许可与第三方声明位于 `data/sources.zip` 内的 `notices/`，依赖自身的许可保留在各自的包中。
