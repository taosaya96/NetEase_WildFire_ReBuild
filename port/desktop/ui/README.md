# X9 原生资源与界面绘制

本目录接入 BigWorld 14.4.1 的 Win32 客户端。原始布局、图片和字体名称分别来自
`editor_data/ui_template/py``rcdata.py`和`guis/font.py`。本机原始资源始终只读。

## 构建与验证

先用本工程的桌面构建流程准备 OSE 源码副本、Win32 工具链及静态库。开发机需要
Python 3、Pillow 和项目已有的 lzokay。以下是独立检查命令，均不会启动游戏。

~~~powershell
# ????????????????????????
$project = Get-Item -LiteralPath .
while ($project -and !(Test-Path -LiteralPath (Join-Path $project.FullName 'client/res/gui.bag'))) {
    $project = $project.Parent
}
if (!$project) { throw '???????????? client/res/gui.bag???? WF_PROJECT_ROOT?' }
$env:WF_PROJECT_ROOT = $project.FullName
python -X utf8 -B port/desktop/bag/paths.py
python -X utf8 -B port/desktop/bag/tests.py
python -X utf8 -B port/desktop/ui_assets.py --full
python -X utf8 -B port/desktop/ui/test_bindings.py
python -X utf8 -B port/desktop/ui/tests.py
~~~

- `bag/paths.py`把本地索引可以确认的资源名写入 `port/build/bag-paths.txt`。
  目录枚举只覆盖已知路径。按名称读取仍可查询清单之外的原包记录。
- `bag/tests.py`链接真实 OSE 资源库，在私有源码副本上验证实体、两张场景地图、
  英雄组件、行为树以及 WAP 转 DDS 的像素和透明度。
- `ui_assets.py --full`只向标准输出写入 JSON。它分别报告缺失路径和格式错误。
  本机清单中的 `gamma/system/battle/multikill/tips_bg.wap` 没有找到对应记录。
- `ui/tests.py`在私有副本中编译 `finale_app.cpp`，使用引擎的 Python 2.7 库解析
  指令，用真实 D3D9 和 D3D9Ex 设备验证像素、文字、剪裁、矩形、透明混合、重置、截图和状态恢复。
  运行环境需要能创建设备。测试没有可见窗口，不调用 `Present`。

## 运行时

构建脚本分别调用 `bag.apply(src)`和`ui.apply(src)`。前者接入资源管理器，
后者在 `FinaleApp::draw` 的 `endScene` 之前画出已提交的界面。二者只作用于 OSE 副本。

| 变量 | 用途 |
| --- | --- |
| WF_X9_RES | 本机原始 `client/res` 目录。缺省时不挂载 BAG。本地散文件和已有 ZIP 优先。 |
| WF_X9_PATHS | 可选的 UTF-8 资源名清单。每行一个已有的包内路径。 |
| WF_X9_CAPTURE | 可选。首个实际画出界面的正常帧在 `EndScene` 后、 `Present` 前保存一次。 |
| WF_X9_LAYOUT_BMP | 可选。手动调用 `_x9draw.preview()` 时保存独立离屏预览。 |

两个 BMP 文件路径必须指向当前工作区中的现有目录，使用绝对路径和全新文件名。
文件已存在时保留原文件。工作区根据 `port/build` 下的探针或客户端程序位置识别。

## Python 2 接口

~~~python
import _x9draw
width, height = _x9draw.viewport()
size = _x9draw.dimensions('gui/gamma/system/logon/new2/btn_yes.wap')
_x9draw.set_frame([
    ('rect', 16, 24, 160, 80, 0x80000000),
    ('clip', 20, 30, 152, 66),
    ('image', 'gui/gamma/system/logon/new2/btn_yes.x9f2.dds', 20, 30, 0, 0, 0xffffffff),
    ('text', u'X9', 40, 40, 80, 24, 0xffffffff, u'SimHei', 16, 400),
    ('clip',),
])
~~~

- 每次 `set_frame` 完整替换上一批指令。指令顺序决定叠放顺序，空列表清空界面。
  坐标从视口左上角开始，单位为像素。颜色按 `0xAARRGGBB` 传入。
- `rect` 按左、上、宽、高和颜色绘制。带四个数值的 `clip` 指定裁剪区域，单独的
  `('clip',)` 取消裁剪。嵌套面板在 Python 端先取交集，命中检测也使用这个范围。
  旧版绑定缺少 `supports_rect()` 或 `supports_clip()` 时不提交相应指令。
- 图片的宽或高为零时沿该轴采用原始大小。`dimensions` 查不到时返回 `None`。
  原始 WAP 数据继续可读，虚拟 `.dds` 指向首帧， `.x9fN.dds` 指向从零计数的帧。
  AS 使用每像素 32 位 BGRA，AP 使用 16 位 A4R4G4B4。扩展帧元数据原样保留，
  帧选择由上层指定。脚本未提供原生计时实现，兼容层按 XAnimate 的默认值使用每秒 60 帧。
  点击动画的整型速度按每个画面停留的帧数处理，原版的精确时基还需对照验证。
- 支持 `supports_transform()` 的构建可在图片颜色后添加顺时针角度和镜像位。
  图像绕显示区域中心旋转。镜像位 1 表示左右翻转，2 表示上下翻转。
- 小地图控件创建后才参与画面和命中检测。固定底图使用配置中的中心和缩放，
  图标跟随实体矩阵。坐标系与原版的精确对应仍需实机校准，分块地图、动画图集和
  战争迷雾尚未接入该绘制层。
- 文字和字体名称传入 Unicode。D3DX 使用系统字体，支持字号和字重。
  本层尚未实现原有文字的描边、发光和阴影效果。
- 锚点根窗口使用原脚本的 `xdialog` 分支，默认隐藏。由界面管理器按当前状态显示各面板。
  贴图遮罩当前按外接矩形裁剪，尚未实现逐像素遮罩和三维面板特效。
- 隐藏检查保留构建配置的窗口尺寸。只有手动可见模式在收到键鼠按下事件后才允许
  `C_ui.setVideoMode` 调用引擎的窗口尺寸接口。该接口不切换显示器模式或 MSAA。
- `stats()` 对应正常帧。 `preview()` 专用于启动诊断，使用单独目标和当前视口，
  返回 `mode='offscreen'` 及绘制计数，并恢复已有渲染状态。离屏预览只能证明已提交布局
  可以绘制，不能证明游戏已完成启动、进入练习场或接受输入。
