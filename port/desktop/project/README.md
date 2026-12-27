# WildFire 松散资源工程

在 Windows x64 上双击 `Start.cmd` 进入登录界面，或双击 `Practice.cmd` 查看练习场和角色。启动器只运行本目录的 Win32 客户端，不安装依赖、不编译、不解包。保留整个目录的相对结构，路径中请勿使用分号。需要 Windows 可用的 Direct3D 9 图形环境和相应的 x86 VC 运行库。

## 怎样修改

退出客户端，在下表所列目录直接编辑文件，再启动。启动器不会从旧工程同步文件。脚本按 CPython 2.7 语法编写。新增或重命名原游戏模块时同步更新 `bin/client/win32/x9-modules.tsv` 中的小写导入名和相对源文件路径。

| 目录 | 用途 |
| --- | --- |
| `res/scripts/client` | 客户端脚本，入口为 `tw2.py` |
| `res/scripts/common` | 公共逻辑、数据表、引擎库与本地适配 |
| `res/scripts/entity_defs` | 引擎读取的实体定义，类型列表位于 `res/scripts/entities.xml` |
| `res/entities` | 按原资源路径访问的行为树、界面数据等 |
| `res/gui` | 界面图像，保留 WAP 动画帧和原有 DDS |
| `res/universes/eg/zd_gangtyztest` | 练习场区块及导航 |
| `res/x9scene`、`res/x9actors` | 适配引擎的场景材质、角色、武器及待机动作 |
| `res/system`、`res/shaders` | 渲染配置和着色器 |
| `bin/client/win32` | 本地可执行文件、动态库、模块表、窗口偏好 |

练习场预览中，WASD 平移，Q/E 升降，方向键转动，左 Shift 加速，R 或 Home 重置，Esc 结束预览。预览不连接游戏服务器，未提供正式账号登录和完整对战。

## 自检

在此目录的 PowerShell 里运行以下任一命令。自检会隐藏启动一个客户端，保存报告后自动退出。普通启动不设置时间上限。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start.ps1 -Check
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start.ps1 -Practice -Check
```

报告在 `logs`。项目只包含可验证路径的资源以及实际使用的引擎适配文件。未定位的匿名记录、损坏的原始记录和原始 BAG 不随工程复制。导入时找不到的符号路径见 `project.json`。
