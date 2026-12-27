# 本机验收记录

2026-12-27，Windows x64。默认恢复和完整源码重建分别在独立的工作目录与输出目录执行。下列相对路径从仓库根目录起算，示例省略了本机绝对路径。

## 默认部署

```powershell
.\WildFire.RestoreKit\Restore.cmd -Root ..\..\client\res -Output port\build\kit-preview\WildFire.Project -Offline -Seconds 60
```

从空目录完成恢复和两次预览。随后补入输入事件兼容修复，在移除系统 Python 和 Git 搜索路径的进程里，使用相同目标与 `-Seconds 55` 复验。结果为 `DONE verified_and_launched`。主工程和独立副本另用 `-VerifyOnly -Offline` 复验，均为 `DONE files_verified`。没有向原始包写入数据。

## 自动补环境

把工具复制到带空格的新路径，去掉整个 `packages` 目录。执行 `-CheckOnly -Offline`，返回 1 并准确报告缺少 3 包。执行 `-PrepareOnly` 下载 Python 3.13.14、lzokay 2.1.0 和 VC141 x86 运行库，大小和 SHA-256 均符合清单。再次使用 `-PrepareOnly -Offline`，输出 `3/3`、`PREPARE_ONLY OK`。

在没有系统 Git 和 Python 的进程里执行 `-FromSource -PrepareOnly`，补下载便携 MinGit，检查两套引擎检出目录和编译工具，输出 `PREPARE_ONLY OK`。另用私有解释器在空工具目录运行 `fetch_tools.py --dest <新目录>`，在线获取编译器、SDK、CMake、Ninja，输出 `OK: 10685 installed files, 14 verified archives, 5 groups installed`。

## 源码重建

```powershell
.\WildFire.RestoreKit\Restore.cmd -Root ..\.. -FromSource -Cache .tmp -Offline -Work port\build\kit-lab -Output port\build\kit-lab-native -NoLaunch -Jobs 6
```

引擎来源为已校验的本机缓存。两个 GitHub 远端的 `git ls-remote` 均返回锁定提交。未从互联网完整重克隆两个大型仓库。检出 35,302 和 3,480 个锁定文件，完成 `[1203/1203] Linking CXX executable`，CPython 2.7.7 32 位编译器完成 7,638 份脚本，静态恢复阶段 `executed_game_scripts=0`。其中 110 份模块重编译后字节码长度不同，未据此假定语义完全一致。

首轮校验拒绝了含换行和着色器差异的输出。按参考摘要统一 2,609 份文件的换行并补齐 55 个引擎缓存后，重新生成着色器与场景、导出工程并续跑验收。新编译的客户端和语音 DLL 使用本机链接输出的摘要。源码恢复采用分阶段构建和复验，修正后没有再从空缓存重做一次完整编译。

## 启动与回归

在源码版练习场发现原脚本三个参数与 GUI 的事件对象接口不匹配。修复后，两版启动检查都在原生 GUI 上实际调用鼠标和键盘处理接口。下表来自 [脱敏的实际运行结果](data/verification.json)。运行时产生的缓存单独记录。

| 输出 | 登录帧数 | 练习场帧数 | 脚本导入 | 鼠标和键盘 | BAG 挂载 |
| --- | ---: | ---: | --- | --- | --- |
| 默认部署 | 1860 | 1920 | 60/60 | 通过 | 无 |
| 源码重建 | 1920 | 1980 | 60/60 | 通过 | 无 |

两版各 50,051 个资源，7,446 个模块，20,099 个 WAP，1,001 个 HKX，1,292 个行为树。两个预览均退出码 0，界面绘制错误为 0，练习场射线命中 3 条，角色验证、引用释放和相机检查通过。

在仓库根目录执行桌面回归，结果 `Ran 131 tests`、`OK`。其中包含故意提交非法 Python 脚本、缺包、原始字节不匹配、校验中断后续跑等负向测试。

```powershell
$env:WF_PROJECT_ROOT = (Resolve-Path ..\..).ProviderPath
$tests = @(Get-ChildItem .\port\desktop -Filter 'test_*.py' | ForEach-Object { 'port.desktop.' + $_.BaseName })
python -X utf8 -B -m unittest $tests port.desktop.ui.test_bindings
```

验证范围限于当前松散工程和预览流程。未登录账户，未启动服务端或 WorldEditor，未验收完整对战、装备、AI 伤害和存档兼容性。此包保留原工程已有的未覆盖资源和兼容性限制，详见 README。
