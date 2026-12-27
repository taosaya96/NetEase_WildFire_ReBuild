# WildFire 原生客户端工程

## 直接运行松散资源工程

已准备好的独立目录在仓库根目录的 `WildFire.Project`。双击 `Start.cmd` 进入登录界面，`Practice.cmd` 打开练习场角色预览。编辑该目录内的 `res` 后退出重启即可。运行不依赖旧工程、外部 Python、BAG、构建工具或 WorldEditor。需要 Windows x64、兼容 Direct3D 9 的显卡及 x86 VC 运行库。

独立目录内的 `README.md` 列出资源位置、预览操作和自检命令。若只需要阅读结构，仓库也保留了[该说明的模板](project/README.md)。本地生成的资源目录已在外层仓库忽略，建议单独保存改动。

### 仅供重新导入的开发工具

以下操作只在从已有构建创建另一份工程时使用。导入器要求目标目录尚不存在，原始输入保持只读。它使用原版路径、脚本引用、已有资源清单及实际启动依赖生成文件。需要完整输入、已构建的客户端、脚本和资源适配工具。已有 WorldEditor 解包清单还能补充其他已知文件名。整个过程不会打包 BAG。

```powershell
python -X utf8 -B port/desktop/import_project.py --output WildFire.Project.Copy
python -X utf8 -B port/desktop/project_checks.py WildFire.Project.Copy
```

`project_dependencies.txt` 来自启动读取记录与 HKX 内的动画引用。导入时每个资源都需通过 BAG 路径与内容校验。诊断开关 `WF_X9_INVENTORY=1` 仅用于原始开发客户端，配合 `probe_client.py --layout --actor` 记录实际路径。用 `import_project.py --inventory port/build/desktop/logs/native.log` 检查新增项。独立启动器移除继承的 WF 变量，原生文件系统也会显式禁用 BAG 挂载。

TODO：新的场景和角色纳入验证后，使用相同流程更新依赖清单，待所有使用路径都有稳定来源再移除导入诊断开关。

## 旧工程与原生编译

在仓库根目录打开 `WildFire.Client.sln`，目标是 `Hybrid | Win32`。先在 Windows 上重建客户端并核对运行行为。该目标不依赖浏览器、Node、Wasm 工具链或网络服务。

工程使用 [BigWorld 14.4.1 源码](https://github.com/v2v3v4/BigWorld-Engine-14.4.1/tree/3d3cc16ae60bb1d71cb014e9b0539e54e6d8c4fb) 和 [对应引擎资源](https://github.com/ngpong/BigWorld-Engine-14.4.1-Full/tree/ebfedfae0245ee259dbf4b7ab7acbae344c465dc/game/res/bigworld)。游戏脚本、模板、实体和资源来自本地 WildFire。尚未取得与发行版 `wf.exe` 精确匹配的网易 X9 C++ 分支。运行结果与证据见 [VERIFICATION.md](VERIFICATION.md)。

## 构建客户端

在仓库根目录运行 PowerShell。已装好依赖的工作树用下列命令构建，无需联网。首次运行会从主工程恢复实体脚本，之后直接编译可编辑副本，保留对副本的修改。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\WildFire.Client.ps1 Build
```

- Python 3.13 x64 负责编排，实体脚本使用引擎源码编译出的 32 位 CPython 2.7.7。当前目录或其上级应包含完整的 `client`、`research`、`viewer-webgpu` 和 `wfsrv`。也可用 `-Root` 或环境变量 `WF_PROJECT_ROOT` 指定。
- 新机器缺少依赖时先执行 `.\WildFire.Client.ps1 Restore -Fetch`，需要 Git 和网络。仅客户端可用基础 VC 工具链。已装 MFC 的环境按另一份完整文件清单校验，两个安装包的摘要也已锁定。
- `Build` 与解决方案的生成命令使用 `restore.py --build`，依次检查依赖、编译 C++、编译脚本、生成资源路径索引并同步运行目录。仅编译原生目标可用 `python -X utf8 -B port/desktop/build_client.py`。
- `Restore` 从研究目录重新生成源码，检测到冲突会停止。`Verify` 检查原始输入及恢复副本摘要，重新编译并装配。修改了恢复源码后应使用 `Build`，原始摘要验证会报告改动。
- 加 `-Isolated` 可将输出从 `port/build` 切换到 `port/build/isolated`，保留既有工程。该目录首次使用时为空，后续会复用。用 Python 入口时设置 `WF_ISOLATED_BUILD=1`。
- `entities-py27.zip` 保存所有恢复模块的标准 CPython 2.7 字节码，文件名为相对路径，时间戳固定。编译器回读并比较代码对象，写包后验证目录和 CRC。编译失败时保留上一次正常的 ZIP。客户端仍从运行目录加载脚本，原始 X9 的 `.o` 不会被覆盖。
- `bag-paths.txt` 列出可枚举的实体、场景和依赖资源。原生读取器和构建索引支持 UTF-8 与 GBK 名称，遇到两种编码命中不同记录时拒绝选取。运行时仍需要完整的原始 BAG。

## 启动与验证

```powershell
.\WildFire.Client.ps1 Build -Isolated
.\WildFire.Client.ps1 Verify -Isolated
.\WildFire.Client.ps1 Probe -Isolated -Seconds 65 -Capture
.\WildFire.Client.ps1 Run -Isolated
```

请使用启动器，它会检查现有客户端进程、指定资源位置并装载本地脚本。`Probe` 隐藏运行并收集证据，`Inspect` 另查脚本导入和登录表单。`Run` 显示窗口，默认上限 1800 秒。启动器不会运行原版 `wf.exe`。

### BigWorld WorldEditor（实验性）

`worldeditor.exe` 使用锁定的 BigWorld 14.4.1 工具源码构建。准备与启动命令如下；首次构建会配置完整 `tools` CMake 树：

```powershell
python -X utf8 -B port/desktop/worldeditor.py --build --prepare-only
python -X utf8 -B port/desktop/worldeditor.py --seconds 30
```

编辑器 UI 资源来自锁定的 BigWorld 工具资源包。WildFire BAG 资源以松散文件形式写入 `port/build/desktop/worldeditor/res`，例如 `universes/eg/zd_gangtyztest/`、场景依赖模型/材质和 `entities/`。可单独重做资源还原：

```powershell
python -X utf8 -B port/desktop/unpack_bag.py --practice --root $env:WF_PROJECT_ROOT --output port/build/desktop/worldeditor/res
```

还原清单写入 `port/build/desktop/worldeditor/unpack-manifests/`，记录源 BAG SHA256、每条记录 key、输出路径和内容 SHA256。全量恢复命令会还原 76 个 BAG 的 144,809 条记录，预估约 18.9 GB：

```powershell
python -X utf8 -B port/desktop/unpack_bag.py --all-bags --root $env:WF_PROJECT_ROOT --output port/build/desktop/worldeditor/res
```

当前清单覆盖 76 个 BAG 的全部 144,809 条索引记录。按 BAG key 校验后，21,971 条恢复出原路径：其中 21,969 条写成命名松散资源，另外 2 条路径已确认但 BAG 记录自身 MD5 校验失败，所以只把原始记录保留在 `__bag_unresolved__/entities/<key>.record`。其余 122,838 条没有可验证的原路径，payload 按 key 保存在 `__bag_unresolved__/<bag>/<key>.bin`；还有 3 条 MD5 校验失败记录以 `.record` 保留（其中 2 条已有路径）。

`way` 的根目录和递归 `__Unknown` 列表、`movie` 的目录 sidecar 已经按 UTF-8/GBK 路径 hash 对上 BAG key。GBK 目录 `way/nav/防御塔编号/` 下 3 个 DDS 和目录索引均已命名；`way` 共 127/128 条、`movie` 共 13/14 条取得路径，剩下各 1 条是 key `00000000` 的空 BAG 记录。21,971 条 path-mapped 记录中有 21,969 条写成命名资源，另 2 条因为记录 MD5 失败仍保留为原始 `.record`。未映射路径的 122,838 条里，122,837 条解码 payload 写成 `.bin`，1 条损坏记录写成 `.record`。manifest 记录路径证据、sidecar 相对位置和 sidecar SHA256。BAG 解码失败的原始记录不作为可加载资源。

实体 BAG 的 `_manifest/entities.csv` 另有 231 条 `kind=dlist` 目录索引。恢复器用每条 CSV 记录的 BAG key、offset 和 size 校验 `__d__` 路径，并从目录直接子项推导 D4DD 的 4 字节循环 XOR mask；只有解码后的完整名称集合与 CSV 子项精确相同且 mask 唯一时，才把明文 `__d__` sidecar 写入隔离资源副本。当前 231/231 条都通过该检查。实体 manifest 因此包含 9,554 条命名记录，BAG 里的 D4DD 原记录仍只读，输出文件是已验证的目录 sidecar。

`.o` 静态恢复清单中 110 个 `same_module_length=false` 模块都能由 CPython 2.7.7 编译器重新编译；109 个涉及去除反编译器生成的模块末尾 `return`，52 个应用过常量列表恢复。该指标比较重建源码编译所得 `co_code` 长度与原 `.o` 模块长度；它既不能证明运行时等价，也不能单独说明原 `.o` 还缺了另一层数据。

仍未定位的资源字节没有丢失，但 key 文件不能替代原始资源路径；因此目前只是包含完整索引记录和部分已命名资源的恢复副本，不是完整可编辑的 WorldEditor 工程。

已知差异：恢复树没有 `jit_compiler.exe`，启动日志记录了 asset-pipeline 子进程无法启动。虽然追踪证明 `system/materials/ashes.mfm` 已解析，当前证据没有证明关卡已进入编辑状态。BigWorld 14.4.1 与网易 X9 的空间/实体约定也尚未验证保存兼容性；不要把此工具当作可安全回写原始游戏场景的编辑器。

## 源文件与产物

| 位置 | 用途 |
| --- | --- |
| `port/desktop/*.py`、`*.ipp` | 引擎源码适配、资源装配、启动器与诊断 |
| `port/desktop/bag`、`ui`、`wire` | 只读资源文件系统、Direct3D 9 绘制和数据类型适配 |
| `port/desktop/scripts` | 32 位 Python 桌面绑定和离线配置 |
| `port/build/desktop/programming/bigworld` | 展开后可在解决方案内编辑的 C++ 工程 |
| `port/build/recovered/ENTITIES_PY` | 还原出的可编辑游戏脚本，包括 `client/tw2.py` |
| `port/build/entities-py27.zip` | 编译后逐项校验的 Python 2.7 字节码 |
| `port/build/bag-paths.txt` | 原生资源读取器的 UTF-8 路径索引 |
| `port/build/desktop/game/res` | 引擎实际加载的脚本副本、实体定义及配置 |
| `port/build/desktop/game/bin/client/win32` | 本地生成的 `bwclient_h.exe`、PDB、DLL 和窗口配置 |
| `port/build/desktop/logs` | 编译、启动、导入报告和抓帧 |

建议将需重复构建的改动保存在 `port/desktop` 或其他受版本控制的源文件。生成目录已忽略，重新恢复之前请单独保存自己在此目录的编辑。普通启动会重新同步脚本。`--staged` 仅供调试桌面绑定时复用已经装配的脚本。`--verify` 会检查生成的游戏源码是否变化，无法代替运行验证。

## 原始输入

- `client/game/tw2.xml` 决定脚本入口和原始配置，`client/res` 提供只读发行资源。
- `research/ENTITIES_PY`、`research/UNPACK3/entities/defs`、`research/SERVER_SPEC/contract.csv` 与原始字节码用于核对脚本、数据和实体契约。
- `viewer-webgpu` 提供本地已有的资源读取辅助模块。运行时由 C++ 文件系统读取原包。
- `.tmp` 缓存锁定的源码与构建依赖，具体来源在 `checkout_engine.py` 和 `tools.lock.json`。未对外发布游戏资源、程序或第三方依赖。

## 兼容边界

离线配置禁止自动登录、自动更新和对外上报。原始 SDK、录像、声音、Havok Behavior、视频解码及部分渲染特性仍有缺口。SDK 依赖返回不可用或明确拒绝请求，未生成登录会话。视频缺失时使用原脚本的静态背景。接口列表见 `api_audit.py`，服务路径见 [offline_services.md](offline_services.md)。
