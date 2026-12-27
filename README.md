<p align="center"><strong>简体中文</strong> &nbsp; · &nbsp; <a href="./README.en.md">English</a></p>

# WildFire Rebuild · 无尽战区本地工程重建

将自己持有的《无尽战区》客户端资源整理成一个独立的 Windows 工程。脚本、界面与场景按目录存放。修改脚本、退出并重新打开预览即可查看效果，运行时不挂载 BAG，也无需重新封包。

**[快速开始](#快速开始)**　·　[工程目录](port/desktop/project/README.md)　·　[部署手册](WildFire.RestoreKit/README.md)　·　[验收记录](docs/verification.md)

| 登录界面 · `Start.cmd` | 苏洛近景 · [`Portrait.cmd`](Portrait.cmd) |
| --- | --- |
| [![本地登录界面预览](docs/media/login.jpg)](docs/media/login.jpg) | [![苏洛在练习场的实时近景](docs/media/portrait.png)](docs/media/portrait.png) |
| 检查布局、输入框和按钮。无需登录账号。 | P 切到近景，R 恢复全景。WASD 移动，Q / E 升降，方向键转向，Esc 退出。 |

> **当前版本为本地预览。** 登录界面、场景、角色与自由相机均已实测。完整战斗玩法、未还原资源及 WorldEditor 保存兼容性仍未完成验收。原版客户端的对战记录不能代替独立工程的实测。

## 快速开始

克隆后即可浏览代码和预览截图。双击 [docs/index.html](docs/index.html) 可离线查看中英文介绍页。读者可通过顶部的 **English** 切换语言。

```powershell
git clone https://github.com/taosaya96/NetEase_WildFire_ReBuild.git
cd NetEase_WildFire_ReBuild
```

运行预览需要 Windows 10/11 x64、Windows PowerShell 5.1、支持 Direct3D 9 的图形环境和至少 5 GiB 可用空间。请先准备版本匹配的原版 `client/res` 和配套的私有恢复包。**这两项均需自备，仓库不包含完整游戏或私有差异包。**

```text
工作目录/
├── NetEase_WildFire_ReBuild/     当前仓库
├── WildFire.RestoreKit.zip       配套工具包，或同名的完整解压目录
└── client/res/                   原版资源，只读
```

在仓库根目录按顺序执行。每一步通过后再继续。

```powershell
.\Import-Kit.cmd -CheckOnly
.\Import-Kit.cmd
.\WildFire.RestoreKit\Restore.cmd -Root "..\client\res" -CheckOnly
.\WildFire.RestoreKit\Restore.cmd -Root "..\client\res"
```

- **指定输入**　如果恢复包放在其他位置，给前两条命令加 `-Kit "D:\Archive\WildFire.RestoreKit.zip"`。将 `-Root` 后的路径换成你的原版资源目录。
- **检查环境**　导入器核对差异包和依赖的 SHA-256。默认部署可以自动下载并验证缺少的运行依赖。`-Offline` 禁止下载，`-NoLaunch` 只恢复并校验文件。
- **运行工程**　打开 `WildFire.Project\Start.cmd` 或 `WildFire.Project\Practice.cmd`，每次只开一个客户端。启动报告见 `WildFire.Project\logs`。
- **复现首页近景**　工程恢复后，在仓库根目录双击 `Portrait.cmd`。它使用原模型与贴图，临时加载角色专用光照和相机，退出后自动移除。需 Python 3.11+ 和系统 DirectX 9 运行库。`Practice.cmd` 保留原预览。详见[近景说明](docs/portrait.md)。
- **从源码构建**　另需完整研究资料、引擎输入和编译环境。按[源码重建说明](WildFire.RestoreKit/README.md#从源码重新编译)使用 `-FromSource`，默认部署复用本机配套程序。

### 交给 AI 的一句话

> 请在 NetEase_WildFire_ReBuild 根目录按 AGENTS.md 检查并导入本地配套恢复包，从我提供的 client/res 恢复独立工程，自动补齐依赖，依次验收登录界面和练习场预览，保留原文件并报告启动路径和两份验收结果。

## 已验证的范围

| 对象 | 本次结果 |
| --- | --- |
| 独立工程 | [基线](WildFire.RestoreKit/data/inputs.json)中的 50,063 个文件通过校验，其中有 50,051 份松散资源、7,446 个脚本模块、20,099 个 WAP 界面文件。 |
| 运行时 | 登录和练习场两份[预览报告](WildFire.RestoreKit/data/verification.json)均为 `passed=true`、`loose=true`、`mountedBag=false`。 |
| 原版资源 | 预览首次导入使用 26 个包。另对 76 个原包做的完整索引核对中，仍有 122,838 条记录未验证原路径。 |
| 战斗与编辑 | 原版隔离客户端已测到 AI 伤害和装备购买。第二局[两端日志](docs/verification.md#战斗验收)逐笔对上 15 次正伤害，共 1,409 点。独立工程仅提供预览。WorldEditor 保存和重开场景仍待验证。 |

## 源码导航

| 位置 | 用途 |
| --- | --- |
| [port/desktop](port/desktop/) | 原生客户端适配、场景、角色、界面及相关测试 |
| [port/recover_scripts.py](port/recover_scripts.py) | 实体脚本恢复与静态编译验证 |
| [WildFire.RestoreKit/tools](WildFire.RestoreKit/tools/) | 本地资源导入、输出校验和源码重建 |
| [tools](tools/) | 校验仓库、已导出的资源和本地练习场日志 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 开发环境、源码快照和测试依赖 |

用 Python 3.11 或更高版本运行 `python -B tools/check_repo.py`，无需游戏包即可校验源码快照、清单与双语首页。`port/` 提供展开的源码，源码构建入口使用受摘要保护的 `WildFire.RestoreKit/data/sources.zip`。

## 使用范围

这是非官方本地研究项目。请仅使用有权访问的原版材料。游戏名称、画面和原版资源归相关权利方所有。本仓库不授予原版资源的再分发权。引擎许可与第三方声明见 [BigWorld 许可](notices/BigWorld-LICENSE) 和 [第三方声明](notices/BigWorld-THIRD-PARTY-NOTICES)。
