# Win32 客户端构建验收

2026-12-27 在 Windows x64 本机使用已缓存的引擎源码、私有 MSVC 工具链和完整 WildFire 输入目录执行。未下载新的引擎版本。

## 独立目录验收

在本机从 `WildFire.Project` 的相对目录启动。启动前故意给父进程设置不可用的 `WF_X9_RES` 和 `WF_PROJECT_ROOT`，在 CMD 测试中也传入了无效的 `WF_X9_PATHS`。子进程清除这些变量，使用 `--res` 指向新工程自己的 `res`。原生挂载代码在独立模式下明确拒绝 BAG。

| 命令 | 实测结果 |
| --- | --- |
| `WildFire.Project\Start.cmd -Check -Seconds 55` | `passed=true`，登录界面可见，1,920 帧，60 个导入检查全部通过 |
| `powershell -NoProfile -ExecutionPolicy Bypass -File WildFire.Project\Start.ps1 -Practice -Check -Seconds 62` | `loose=true`，`mountedBag=false`，`rays=3`，`actor=verified`，`camera=true`，`released=true`，退出码 0 |
| `python -X utf8 -B port/desktop/import_project.py --inventory port/build/desktop/logs/project-import.log` | 启动记录中 3,036 条去重后的文件依赖全部匹配，额外缺口为 0 |
| `python -X utf8 -B port/desktop/bag/tests.py` | 原先的开发模式兼容性测试中 1,045 项资源逐字节对照通过 |
| `python -X utf8 -B port/desktop/ui/tests.py` | D3D9、D3D9Ex、WAP 帧、布局、设备重置及像素检查通过 |

相机、界面、英雄技能的模块枚举改为从项目的 `scripts` 目录查找可编辑 Python 文件。启动探针初次发现 52 个模块依赖未解析，随后从 HKX 引用补齐公共动画，最终实测导入失败为 0。首次截图因硬编码旧工程路径失败，调整后只允许写到独立目录中的 `logs`。直接启动测试最初漏传物理内存参数，修正测试环境后关闭导入诊断、跟踪和截图，仍检测到 `LogonPanel`，180 帧，绘制缺失和错误均为 0，退出码 0。

独立导入后，`python -X utf8 -B port/desktop/project_checks.py` 输出 50,051 个资源文件、3,852,119,783 字节、7,446 条模块映射、20,099 个 WAP、1,001 个 HKX、1,292 个行为树、0 个 BAG。标记为缓存的文件不计入资源数量。

第一次对比发现角色缓存 `body.anca` 有 4 字节差异。导入器现排除运行时生成的 ANCA 和 Python 缓存。将交付目录产生的 121 个缓存移至开发目录后冷启动，练习场第 2,640 帧仍有 `passed=true` 和 `mountedBag=false`。重新导入空目录，按 SHA-256 对比其中除窗口偏好以外的 50,062 个文件，差异数 0。冷启动后缓存已由引擎重建。

冷启动可运行 `WildFire.Project\Start.cmd -Practice -Check -Seconds 65`。当前报告在新目录中的 `logs/login.json` 和 `logs/practice.json`，后续自检会更新相应报告。

未登录正式账号。该场景用于地图、相机和角色预览。尚未验证完整游戏对战，资源清单仍缺少 `gamma/system/battle/multikill/tips_bg.wap`。未用其他图片补位。旧工程的退出资源警告仍存在。开发模式下仍可使用原始资源，独立目录无须启动该模式。

## 原生开发工程复现

在工作树根目录执行。若主项目不在当前目录或其上级，先设置 `WF_PROJECT_ROOT`。下面的测试命令假设主项目位于当前工作树上两级。

```powershell
$env:WF_PROJECT_ROOT = (Resolve-Path ..\..).Path
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\WildFire.Client.ps1 Build
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\WildFire.Client.ps1 Build -Isolated
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\WildFire.Client.ps1 Verify -Isolated
python -X utf8 -B port/desktop/bag/tests.py
python -X utf8 -B -c "import pathlib, subprocess, sys; mods = sorted('.'.join(p.with_suffix('').parts) for p in pathlib.Path('port/desktop').rglob('test_*.py')); sys.exit(subprocess.call([sys.executable, '-X', 'utf8', '-B', '-m', 'unittest', '-v', *mods]))"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\WildFire.Client.ps1 Probe -Isolated -Seconds 65 -Capture
```

也验证了本机 .NET Framework 的 MSBuild 入口。机器缺少 Visual C++ 集成文件，首次运行报 MSB4019。解决方案现可通过 `Standalone.targets` 调用同一套构建命令。下列命令重跑退出码为 0，输出 `ninja: no work to do.`、`compiled: 7638` 和 `Editable X9 modules: 7446`。未在 Visual Studio 图形界面测试。

```powershell
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\MSBuild.exe" .\WildFire.Client.sln /t:Build /p:Configuration=Hybrid /p:Platform=Win32 /v:minimal /nologo
```

## 实测结果

1. `python -X utf8 -B port/desktop/restore.py --jobs 8` 在设置 `WF_ISOLATED_BUILD=1` 后从空输出目录开始。初次编译发现客户端 GUI 跟踪使用编辑器专用函数，报 C2039、C3861。修复生成逻辑后重跑，日志包含 `[3/3] Linking CXX executable` 和 `bwclient_h.exe`。默认工作树的 `Build` 和隔离目录的 `Verify` 均以 0 退出。工具校验输出 `11689 installed files, 12 verified archives`。
2. 恢复清单输出 `compiled_ok=7638`，包含客户端 5,905、公共 1,726、编辑器 7。两份 `entities-py27.zip` 均为 67,623,336 字节，SHA-256 为 `8e9eeb969a4f634772c10cc75a656abab1c227f26445937cf4296afeca3faab4`。运行目录映射 7,446 个模块，另有 185 个与引擎标准库重名的模块和 7 个编辑器模块只进入字节码包。两次构建的脚本清单和资源索引一致。不同路径构建出的 EXE 摘要不同。
3. 客户端输出 `Indexed BAG paths: 10370`。单独的 BAG 探针使用基础场景集合，输出 `10219 named resources. 0 unmatched paths skipped.`，包含 8 个非 ASCII 实体路径。C++ 读取器与 Python 样本对照为 `byte_equal=1045`，共 47,762,760 字节。两者使用的额外场景依赖集合不同。
4. 在默认环境以及 `WF_ISOLATED_BUILD=1` 下分别以完整包名运行 20 个测试模块，均输出 `Ran 156 tests` 和 `OK`。覆盖 EXE/DLL 的 PE32 标头、脚本包、运行目录源码逐字节比较、修改后重编、错误源码保留上次产物、场景和地形。日志在两个输出目录的 `desktop/logs/desktop-suite.log`。
5. 隐藏启动隔离目录的客户端，未启动原版客户端或 WorldEditor。记录 `X9: parsed 139 entity definitions`、`startup_ok=true`、`LogonPanel`、第 1,680 帧、1600×900、绘制错误和缺失项均为 0、`exit=0`、`forced_stop=false`。日志和首帧见 `port/build/isolated/desktop/logs/startup.json`、`native.log` 及同目录的 BMP。

## 限制

- 这是 BigWorld 14.4.1 的适配工程。缺少发行版 X9 专用 C++ 分支。110 个恢复模块的顶层字节码长度仍有差异。标准 CPython 字节码包不作为 X9 原生封包交付。
- 客户端按需读取原始 BAG，尚未还原所有松散资源名。实体 BAG 中 3 条原始记录未通过 MD5 验证。登录界面的两个相关脚本从研究目录恢复编译，未修改原包内的异常记录。
- 首次启动时显存检测给出警告，退出日志记录 6 条纹理释放警告和 1 个 DeviceCallback 未释放。客户端仍正常退出。未登录账号，未测试联网、完整战斗或关卡保存。
