# 练习场旧地形的只读检查

在项目根目录运行以下命令。需要完整原包和已生成的 OSE 资源。命令只读本地文件，报告写到标准输出。

```powershell
python -B -m port.desktop.terrain --root D:\WildFire
python -B -m port.desktop.terrain.test_terrain --root D:\WildFire -v
```

## 原包实测

`universes/eg/zd_gangtyztest/` 的 16 组 `.chunk` 与 `.cdata` 都可读取。每个 `terrain` 节为 34,167 字节，7 个头标记为 `0x101`，9 个为 `0x10000`。每块 53×53 个采样点含边缘，内部 50×50 个格子，间距 2 米。共 44,944 个高度样本，非零高度和空洞数量均为 0。64 个纹理槽中有 36 个空字符串，28 个为原包内的 `system/maps/notfound.dds`。

`parse_terrain(section)` 按 [旧版头定义](https://github.com/v2v3v4/BigWorld-Engine-2.0.1/blob/master/src/lib/terrain/terrain_data.hpp#L113-L123)、[分层偏移](https://github.com/v2v3v4/BigWorld-Engine-2.0.1/blob/master/src/lib/terrain/terrain1/common_terrain_block1.cpp#L375-L433) 以及[可见采样偏移](https://github.com/v2v3v4/BigWorld-Engine-2.0.1/blob/master/src/lib/terrain/terrain1/terrain_height_map1.cpp#L332-L344) 读取数据。`pole(x, z)` 接受可见采样点索引，`is_hole(x, z)` 接受格子索引。尾部 2,809 字节保留原值，其在 X9 中的材质含义尚未确认。

## 公开版引擎如何选择几何体

以下源码路径相对于 `port/build/desktop/programming/bigworld/lib/`。

- `chunk/chunk.cpp:511–523,588–599` 根据区块条目创建对象，还会处理包含文件。16 个区块均无 `terrain` 和 `include` 条目。
- `chunk/chunk_terrain.cpp:435,613–624,1138–1163,1248–1278` 将绘制和地形碰撞关联到已创建的 `ChunkTerrain`。孤立的 `.cdata/terrain` 数据不会在这条路径上创建地形障碍。仅凭高度为零不能排除碰撞，已连接的平坦地形仍会创建障碍。
- `chunk/chunk_model.cpp:379,652–674` 与 `chunk/chunk_model_obstacle.cpp:82–95` 处理模型绘制和模型障碍。`moo/visual_common.hpp:195–280` 依次检查独立 BSP visual、内嵌 bsp2、内嵌 bsp、独立 BSP 文件。`physics2/bsp.cpp:1023–1029,1360–1374` 可识别旧版 BSP 文件头。
- 48 个不同模型中 45 个含 bsp2，1 个含 bsp，对应 378 个模型摆放。剩下 2 个模型未找到上述来源，报告中列出文件名。该检查只确认资源路径和二进制文件头，尚未验证完整 BSP 树、材料过滤、Havok 或运行时碰撞。

## 内存中的 OSE 配置

`chunk/chunk_space.cpp:443–497` 在独立客户端中会直接初始化空间的地形参数。源空间没有这项配置，`terrain/terrain_settings.cpp:179–196,270–281` 会默认选用已停用的 100 版，之后仍访问空的设置对象。`terrain/base_terrain_block.cpp:25–79` 也拒绝加载旧版地形块。

```python
from port.desktop.resource_audit import Assets
from port.desktop.terrain import practice_settings

overlay = practice_settings(Assets(root), (RES / 'system/data/terrain2.xml').read_bytes())
```

这里的 `root` 和 `RES` 均为 `pathlib.Path`。函数核验全部区块后返回 2,804 字节，原始 2,760 字节保持不变，新增部分仅指定 OSE 渲染器版本 200。其他配置由 `terrain/manager.cpp:63,105` 与 `terrain/terrain_settings.cpp:33–85,204–225` 从引擎自带配置获取。函数不写文件、不创建地形块，不会把无引用的旧高度图变成地板。只有生成工程的资源挂载层可以选择使用此结果。遇到实际地形引用、未检查的包含文件、非零高度、未知格式或已有地形设置时会报错。

本检查没有运行游戏，尚不能确认着色器初始化、空间加载或最终画面。
