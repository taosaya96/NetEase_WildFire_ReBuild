# 苏洛近景 · Su Luo portrait

[返回首页](../README.md) · [English](#english)

[![练习场内的苏洛，原生实拍](media/portrait.png)](media/portrait.png)

[Portrait.cmd](../Portrait.cmd) 是独立工程的可选入口。先按首页步骤恢复 `WildFire.Project`，退出其他客户端，再在仓库根目录双击运行。需要 Windows、Python 3.11 或更高版本，以及与 Python 位数相同的系统 DirectX 9 运行库 `D3DX9_43.dll`。此入口无需重新构建引擎或打包 BAG。

- 按 **P** 回到人物近景，按 **R** 恢复练习场全景。WASD 平移，Q / E 升降，方向键转向，Esc 退出。
- 原版角色的模型、待机动作和贴图来自本机恢复工程。临时目录只覆盖角色材质和查看相机。退出时删除临时目录，原来的 `Practice.cmd` 不受影响。
- 新着色器从双通道法线贴图重建第三个分量。方向无效时使用模型本身的法线，避免脸颊明暗断开。身体、头发、脸部和护甲分别读取原有遮罩的光泽、金属度和环境遮蔽信息。补光和边缘光为本工程调校，还未逐像素对齐原版 X9 渲染。

## 截图复核

```powershell
.\Portrait.cmd --check
.\Portrait.cmd --project "D:\Projects\WildFire.Project" --check
```

选择一条与工程位置相符的命令。自动检查在后台启动一个客户端，核对场景、角色和相机，并把 PNG 和 `portrait.json` 保存在工程的 `logs` 目录。截图来自客户端，角色处于实时待机动画中，各次动作可能略有不同。请保留日志在本机。输入文件被改动时，工具会停止并指出文件，避免覆盖本地修改。

## English

[Back to the overview](../README.en.md)

Restore `WildFire.Project`, close other clients and run [Portrait.cmd](../Portrait.cmd) from the repository root. This optional view requires Windows, Python 3.11 or later and the system DirectX 9 runtime (`D3DX9_43.dll`) matching the Python architecture.

Press **P** for the close-up and **R** to reset to the wide view. Move with WASD and Q / E, use the arrow keys to turn and press Esc to close. The regular `Practice.cmd` remains available.

The camera and skin materials load from a temporary overlay. The existing model, idle animation, diffuse textures, two-channel normal maps and four material masks come from your local project. The shader reconstructs the missing normal component, falls back to the mesh normal for invalid samples and uses the original gloss, metalness and occlusion channels. Fill and rim lighting are tuned for this preview. Exact visual parity with the original X9 renderer remains unverified.

Run `.\Portrait.cmd --check` for a hidden native check. For a custom location, add `--project "D:\Projects\WildFire.Project"`. The client saves the PNG and `portrait.json` under the project's `logs` directory. The idle animation may vary between captures. Keep logs private. The tool stops if a required baseline input has changed.
