# 原版练习场只读检查

从完整 WildFire 工程读取 `client/res` 下的发布包，复用 `port.desktop.resource_audit.Assets` 和已有的 PackedSection 读取器。顶点声明取自当前工作树的 `.tmp/bw-assets/game/res/bigworld/shaders/formats`。命令只输出 JSON，不启动引擎，不解包写盘。

将 `WF_PROJECT_ROOT` 设为包含 `client/res` 和 `research` 的本地工程根目录。

```powershell
python -B -m port.desktop.scene --root "$env:WF_PROJECT_ROOT" --terrain
python -B -m port.desktop.scene --root "$env:WF_PROJECT_ROOT" --terrain --details --strict
python -B -m unittest port.desktop.scene.test_scene -v
```

默认退出码 0 表示几何结构检查通过。输入错误或结构不合法时返回 1。`--strict` 在原始 OSE 依赖仍有缺口时返回 2。`--terrain` 让 `port.desktop.terrain` 逐块解读旧地形，`--details` 列出每个区块、模型实例、材质和已核实的资源名。报告中的 `runtime_verified` 始终为 false。

## 读取模型与资源路径

```python
from os import environ
from port.desktop.scene import load_scene
from port.desktop.scene.audit import transform
from port.desktop.terrain import parse_terrain

scene = load_scene(environ["WF_PROJECT_ROOT"], terrain_parser=parse_terrain)
extra_paths = scene.resource_paths()
item, mesh, group, material = next(scene.static_groups())
index = mesh.indices[group.start_index]
position = transform(item.world, mesh.position(index))
for parameter, source in material.textures:
    physical = scene.textures[source]  # 缺失时为 None
```

- `extra_paths` 可传给 `port/desktop/bag/paths.py` 中的 `build_paths(..., extra_paths=extra_paths)`。它只包含检查实际读取过的场景、模型、材质和贴图资源，其他粒子、音频和动画依赖仍需单独处理。
- `mesh.vertices` 是原文件中的顶点流，已去掉 68 字节文件头。`mesh.layout.attributes` 给出属性字节偏移。`mesh.layout.target` 是 OSE 声明指向的 D3D9 转换目标，上传前仍需按目标声明转换。
- `group.start_index` 单位为索引，范围长度为 `3 * group.triangles`。`mesh.indices` 已解析为整数。静态实例的位置按 BigWorld 行向量约定，先应用模型变换，再应用区块变换。
- `static_groups()` 会保留可隐藏辅助模型，不替代引擎的可见性与剔除逻辑。蒙皮模型保留在 `scene.models`，已检查调色板与骨骼节点，未生成动画姿态。

## OSE 14.4.1 对照位置

| 数据 | 引擎源码 | 核查内容 |
| --- | --- | --- |
| 区块与地形 | `lib/chunk/chunk_space.cpp`、`lib/terrain/terrain_settings.cpp`、`lib/terrain/base_terrain_block.cpp` | 缺失 terrain 配置会走旧版 1，原生加载要求 200。子节名称与区块引用分开核查。 |
| 容器 | `lib/resmgr/bin_section.cpp`、`packed_section.cpp` | 0x42a14e65 文件头、尾目录、四字节对齐、类型化节点。 |
| 网格 | `lib/moo/visual.cpp`、`primitive_file_structs.hpp`、`vertices.cpp`、`primitive.cpp` | renderSet、geometry、顶点声明、索引宽度、三角形分组和材质槽位。 |
| 渲染依赖 | `lib/moo/vertex_format.cpp`、`texture_manager.cpp`、`effect_helpers.cpp` | 顶点布局与 D3D9 目标、原名和 DDS 纹理、原名和无宏后缀 FXO 着色器。 |

## 本地检查基线

在 `universes/eg/zd_gangtyztest` 实测 16 个区块、380 个模型实例、48 个模型资源、65 个网格分组、45,190 个顶点、105,960 个索引。模型定义合计 35,320 个三角形，按实例累计 145,071 个，其中静态模型 143,375 个。检查过 328 个可读取路径和 41 张光照图。

原始空间配置缺少 terrain 节，16 个区块没有直接 terrain 引用。旧地形 44,944 个高度样本全部为 0。原始资源名和通常的文件名替代规则仍无法找到 7 个着色器和 2 个材质纹理。此检查不判断带宏后缀的专有着色器能否使用。原生渲染及碰撞仍需在客户端验证。

## 生成独立的 OSE 材质覆盖

```powershell
python -B -m port.desktop.scene.materials --root "$env:WF_PROJECT_ROOT" --output port/build/practice-materials --copy-textures
python -B -m unittest port.desktop.scene.test_materials port.desktop.scene.test_scene -v
```

```python
from port.desktop.scene.materials import build_overlay
report = build_overlay(root, output, ose_res=ose_resource_root,
                       include_helpers=True, copy_textures=True)
```

把调用者指定的新目录作为单独的资源根，排在原包之前。在引擎中仍用 `universes/eg/zd_gangtyztest` 作为空间路径。原包仍提供 cdata 和未覆盖的依赖，独立的地形适配层提供 space.settings。生成器不写这两类文件。生成器拒绝写入原客户端、工作树的运行目录、所选 OSE 资源目录或非空目标目录。停用时从搜索路径移除覆盖目录即可。

默认保留 380 个实例，包括 165 个阻挡、迷雾和遮挡辅助对象。通用着色器可能将这些原本隐藏的对象画出来。`--omit-helpers` 仅用于画面排查，会省略相关辅助模型及其碰撞。默认原贴图仍从发布包读取，`--copy-textures` 可把已绑定的 DDS 原样写入覆盖目录。`--strict` 在存在未解析贴图时返回 2。

### 材质和光照图对应关系

- 原始 `lightonly_normalmap_bake_gi` 和 `_cube` 变体有真实法线、镜面纹理，且网格含切线空间和第二套 UV 时，选择 OSE `normalmap_specmap_dual.fx`。两个双 UV 效果均在 OSE 源码中定义 `DUAL_UV`。
- 烘焙 PBR 的 `materialMap` 没有对应的镜面纹理语义。双 UV 模型在缺少完整镜面输入时选择 `lightonly_dual.fx`。原 `lightonly.fx` 的双 UV 实例也走这条路径。两种效果把原光照图接到 `diffuseMap2`。
- OSE 的 `lib/chunk/chunk_model.cpp::load` 未读取 X9 的 `uvTransform` 和 `lightmapPath`。生成器按模型、图集、UV 变换区分 225 个文件组合，在独立的 primitives 中只改 TEXCOORD1，按 `u' = u * sx + bx`、`v' = v * sy + by` 写入 IEEE 浮点数。索引、位置、第一套 UV 和 BSP 字节保持原样。这是兼容处理，光照强度、图集坐标方向和透明度需实机复核。
- 两个蒙皮模型分别使用 `normalmap_skinned.fx`、`lightonly_skinned.fx`，保留其骨骼和动画引用。一个带光照图的蒙皮模型没有第二套 UV，该图未绑定。隐藏辅助材质与 `occluder.mfm` 使用实际漫反射图和 OSE `lightonly.fx`。
- 发布包 `shaders.bag` 的 813 个条目中，321 个 BinSection、394 个 PackedSection 和 33 个 Zip 均未发现 `lib/moo/effect_helpers.cpp::loadEffectBinary` 所需的顶层 `effect`。X9 分阶段表不能直接作为 OSE FXO。未解析的原纹理为 `objects/reflex/Cube/default.dds` 和 `area/zd_gangtyz/gangtyz_jz09_0715_h.bmp`，未创建替代贴图。

逐组适配、纹理缺口、剔除项、效果可用性都记录在输出根下的 `x9scene/materials.json`。生成器验证 PackedSection 回读和几何完整性，未执行 D3D 编译或客户端渲染。

### 粒子兼容范围

生成器读取 16 个区块引用的 6 个原始粒子定义，按 `lib/particle/meta_particle_system.cpp` 的 `serialiseVersionData` 规则识别 29 个粒子层。`lib/particle/particle_system.cpp::loadInternal` 通过渲染器名称查找工厂，`sprite_particle_renderer.hpp` 的 `MaterialFX` 只定义 0 至 7。以下 5 个层在覆盖目录中跳过。

| 原始文件 | 层名 | 原因 |
| --- | --- | --- |
| `particle/smoke/gangtyz_jz10_01_6390.xml` | `mo`、`glow_nq` | 缺少 ModelEffect 渲染器、混合模式 10 |
| `particle/light/feitdhz_dhh_000.xml` | `qudong_1` | 缺少 ModelEffect 渲染器 |
| `effect/com/scrn_zd_new01_00.xml` | `shuxian1_suiji2_nq` | 混合模式 10 |
| `particle/light/light_008_0777.xml` | `light` | 混合模式 9 |

兼容的 24 层写入 `x9scene/practice/p*.xml`，保留动作、粒子参数、元数据和区块实例变换。纹理指向实际查到的 DDS。`light_008_0777.xml` 只有一层且不兼容，覆盖区块跳过其 8 个实例。其余 5 个定义的 14 个实例仍在。原始发布包和引擎断言保持不变。

`x9scene/materials.json` 的 `particles` 按原资源路径记录每个层的适配情况、跳过原因和区块清单。`target` 为 null 时该定义整体不加载。`missing_particle_textures` 单列未解析的精灵或轨迹纹理。仅接受已验证的渲染器和混合模式，未推测专有渲染方式的等效效果。
