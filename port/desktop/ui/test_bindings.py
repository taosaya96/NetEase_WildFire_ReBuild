"""Offline tests for C_ui and x9_worldgui using synthetic controls only.

    python -B port/desktop/ui/test_bindings.py
"""
import importlib.util
import math
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    # The runtime targets CPython 2.7. Match its distinction between GBK
    # byte strings and Unicode when running the offline Python 3 tests.
    module.unicode = str
    module.unichr = chr
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class Bindings(unittest.TestCase):
    def setUp(self):
        self.win = SimpleNamespace(cursor=Mock(return_value=(12, 13)), state=lambda: (800, 600, 1, 0),
            measure=lambda name, px, weight, italic, underline, text: (len(text) * 8, px))
        self.draw = SimpleNamespace(dimensions=Mock(return_value=(32, 24)), set_frame=Mock())
        self.native = []
        self.gui = SimpleNamespace(addRoot=self.native.append, delRoot=self.native.remove,
                                   roots=lambda: self.native, handleMouseEvent=Mock(return_value=True),
                                   handleKeyEvent=Mock(return_value=False),
                                   mcursor=lambda: SimpleNamespace(position=(.2,-.4)))
        self.mouse_handler = self.gui.handleMouseEvent
        self.key_handler = self.gui.handleKeyEvent
        camera = SimpleNamespace(matrix=SimpleNamespace(applyPoint=lambda pos: pos))
        self.bw = SimpleNamespace(screenWidth=lambda: 800, screenHeight=lambda: 600, camera=lambda: camera,
            projection=lambda: SimpleNamespace(nearPlane=.1, farPlane=100, fov=math.pi / 2))
        self.bw.MouseEvent = Mock(side_effect=lambda *args: ('mouse',args))
        self.bw.KeyEvent = Mock(side_effect=lambda *args: ('key',args))
        modules = patch.dict(sys.modules, {"_x9win": self.win, "_x9draw": self.draw, "BigWorld": self.bw,
                                           "GUI": self.gui, "Math": SimpleNamespace(Matrix=lambda x: x)})
        modules.start()
        self.addCleanup(modules.stop)
        self.world = load("x9_worldgui")
        self.ui = load("C_ui")
        self.world.install()
        self.root = self.ui.parent()[0]
        self.font = self.ui.font("Arial", 16)

    def make(self, name, args="", owner=None):
        return self.ui.create(Mock(), owner or self.root, name, 2, 3, 0, args)

    def test_native_input_event_arities(self):
        self.world.install()
        self.assertTrue(self.gui.handleMouseEvent(-2, 3, 120))
        self.mouse_handler.assert_called_once_with(('mouse',(-2,3,120,(.2,-.4))))
        self.assertFalse(self.gui.handleKeyEvent(True,28,5))
        self.key_handler.assert_called_with(('key',(28,0,5,None,(.2,-.4))))
        self.assertFalse(self.gui.handleKeyEvent(False,28,0))
        self.key_handler.assert_called_with(('key',(28,-1,0,None,(.2,-.4))))
        event = object()
        self.gui.handleKeyEvent(event)
        self.key_handler.assert_called_with(event)
        self.gui.handleMouseEvent(event)
        self.mouse_handler.assert_called_with(event)
        self.bw.MouseEvent.assert_called_once()
        self.assertEqual(self.bw.KeyEvent.call_count, 2)

    def test_cursor_and_cache(self):
        self.ui.enableGetLevelDescOptimize(True)
        self.ui.set_resource_cache_check_interval(30)
        self.assertEqual(self.ui.cursor("normal"), "")
        self.assertEqual(self.ui._commands()[-1][1], "gui/cursor/normal.wap")
        self.assertEqual(self.ui.cursor_pos(-20000, -20000), (12, 13))
        self.win.cursor.assert_called_with()
        self.ui.cursor_show(False)
        self.assertEqual(self.ui._commands(), [])
        old = self.ui.wapCursor("cursor/over.wap")
        self.ui.cursor("", old)
        self.ui.cursor_show(True)
        self.ui._commands()
        self.assertEqual(self.draw.dimensions.call_count, 1)
        self.ui.enableGetLevelDescOptimize(False)
        self.ui._commands()
        self.ui._commands()
        self.assertEqual(self.draw.dimensions.call_count, 3)

    def test_windowed_client_resize_never_changes_display_mode(self):
        ui = self.ui
        self.bw.windowSize = Mock(return_value=(1600.,900.))
        self.bw.isVideoWindowed = Mock(return_value=True)
        self.bw.resizeWindow = Mock()
        self.bw.changeVideoMode = Mock()
        with patch.dict(ui.os.environ,{'WF_X9_VISIBLE':'0'}), patch('builtins.print') as report:
            ui.handleKeyEvent(True,28,0,0)
            self.assertFalse(ui.setVideoMode(1366,768,32,60,1,1,True))
            self.assertIn('retaining 1600x900',report.call_args.args[0])
            self.assertTrue(ui.setVideoMode(1600,900,32,60,1,0,True))
            self.assertFalse(ui.setVideoMode(1600,900,32,60,1,2,True))
            self.bw.resizeWindow.assert_not_called()
        with patch.dict(ui.os.environ,{'WF_X9_VISIBLE':'1'}), patch('builtins.print'):
            self.assertFalse(ui.setVideoMode(1366,768,32,60,1,0,True))
            ui.handleKeyEvent(True,28,0,0)
            self.assertFalse(ui.setVideoMode(1366,768,32,60,0,0,True))
            self.bw.resizeWindow.assert_not_called()
            self.bw.windowSize.side_effect = [(1600.,900.),(1366.,768.)]
            self.assertTrue(ui.setVideoMode(1366,768,32,60,1,0,True))
            self.bw.resizeWindow.assert_called_once_with(1366,768)
        self.bw.changeVideoMode.assert_not_called()

    def test_child_order_and_exclusive(self):
        panel = self.make("dialog")
        first, second = self.make("image", owner=panel), self.make("image", owner=panel)
        outside = self.make("image")
        self.ui.do_command(panel, "raise", "child=%d" % first)
        self.assertEqual(panel.children, [second, first])
        with self.assertRaises(ValueError):
            self.ui.do_command(panel, "raise", "child=%d" % outside)
        self.ui.show_exclusive_frame(panel)
        self.assertEqual([n for n, alpha in self.ui._screen()], [panel, second, first])
        self.ui.destroy(panel)
        self.assertEqual([n for n, alpha in self.ui._screen()], [outside])
        self.assertNotIn(int(first), self.ui._nodes)

    def test_nested_raise_preserves_owners(self):
        ui = self.ui
        chat = self.make('dialog')
        content = self.make('dialog',owner=chat)
        other = self.make('image',owner=chat)
        channels = self.make('dialog',owner=content)
        sibling = self.make('image',owner=content)
        ui.do_command(chat,'raise','child=%d' % channels)
        self.assertEqual(chat.children,[other,content])
        self.assertEqual(content.children,[sibling,channels])
        self.assertIs(channels.owner,content)
        with self.assertRaises(ValueError):
            ui.do_command(chat,'raise','child=%d' % chat)

    def test_parent_teardown_invalidates_deferred_button_handle(self):
        ui = self.ui
        class Wrapper:
            def get_instance(self):
                return self.instance
            def set_instance(self, value):
                self.instance = value
            def correct_color(self):
                # Same early return as XBase.do_command, called by
                # XButton.set_enabled's zero-delay colour callback.
                if self.instance:
                    ui.do_command(self.instance,'set_color','color=4294967295')
        panel = self.make('dialog')
        wrapper = Wrapper()
        button = ui.create(wrapper,panel,'text_button',0,0,0,'')
        wrapper.set_instance(button)
        wrapper.correct_color()
        self.assertEqual(button.attrs.pop('color'),0xffffffff)
        ui.destroy(panel)
        wrapper.correct_color()
        self.assertEqual(wrapper.get_instance(),0)
        self.assertNotIn('color',button.attrs)
        with self.assertRaises(ReferenceError):
            ui.do_command(button,'set_color','color=0')

    def test_root_visibility_and_cross_anchor_layers(self):
        ui = self.ui
        self.assertTrue(ui.enable3DGui())
        a = self.make('xdialog',"filename='left.wap'")
        b = self.make('xdialog',"filename='center.wap'",ui.parent()[2])
        self.make('image',"filename='child.wap'",b)
        self.assertEqual(ui._commands(),[])
        ui.do_command(b,'hide','hide=0')
        self.assertEqual([r[1] for r in ui._commands()],['gui/center.wap','gui/child.wap'])
        ui.do_command(a,'hide','hide=0')
        ui.do_command(a,'set_top_layer','sortID=31')
        self.assertEqual(ui._commands()[-1][1],'gui/left.wap')
        ui.do_command(b,'set_top_layer','sortID=31')
        ui.do_command(a,'topmost')
        self.assertEqual(ui._commands()[-1][1],'gui/left.wap')
        ui.do_command(b,'topmost')
        self.assertEqual(ui._commands()[-1][1],'gui/child.wap')
        ui.do_command(b,'hide','hide=1')
        self.assertEqual([r[1] for r in ui._commands()],['gui/left.wap'])

    def test_viewport_culls_only_irrelevant_draws(self):
        ui = self.ui
        self.draw.viewport = lambda: (800,600)
        self.draw.supports_clip = lambda: True
        p = self.make('gclipablepanel')
        ui.do_command(p,'gclipablepanel_set_clip_rect','X=0 Y=0 width=1000 height=900')
        outside = self.make('image',"filename='a.wap'",p)
        ui.do_command(outside,'set_coord','x=810 y=10')
        inside = self.make('image',"filename='b.wap'")
        ui.do_command(inside,'set_coord','x=-31 y=10')
        self.assertEqual(ui._commands(),[('image','gui/b.wap',-31,10,32,24,0xffffffff)])
        ui.do_command(outside,'set_coord','x=797 y=10')
        self.assertEqual([r[0] for r in ui._commands()],['clip','image','clip','image'])

    def test_template_sibling_order_and_label_baseline(self):
        ui = self.ui
        owner = self.make('dialog')
        tip = self.make('dialog',owner=owner)
        face = ui.font('SimHei',12)
        label = ui.create(Mock(),tip,'label',21,37,0,"font_id=%d string='QR'"%face)
        ui.create(Mock(),tip,'image',0,16,0,"filename='arrow.wap'")
        qr = ui.create(Mock(),owner,'text_button',136,100,0,"filename='qr.wap' width=52 height=52")
        login = ui.create(Mock(),owner,'text_button',-202,75,0,"filename='login.wap' width=400 height=86")
        cmds = ui._commands()
        self.assertEqual([r[1] for r in cmds],['gui/login.wap','gui/qr.wap','gui/arrow.wap','QR'])
        self.assertEqual(cmds[-1][3],tip.absolute()[1]+37-12)
        self.assertEqual(ui.do_command(label,'get_absolute_coord')[1],tip.absolute()[1]+37)
        self.assertIs(ui._hit(145,120),qr)
        ui.do_command(owner,'raise','child=%d' % login)
        self.assertIs(ui._hit(145,120),login)
        click = ui.create(Mock(),self.root,'clickable_label',240,35,0,"font_id=%d string='open'"%face)
        self.assertIs(ui._hit(244,27),click)
        self.assertIsNone(ui._hit(244,39))

    def test_click_animate_frame_range_and_scale(self):
        ui = self.ui
        with patch.object(ui.time,'time',return_value=0.) as now:
            emote = self.make('gclick_animate',"filename='emote.wap'")
            ui.do_command(emote,'gclick_animate_set_speed','speed=2')
            ui.do_command(emote,'gclick_animate_set_range','min_frame=2 max_frame=4')
            self.assertEqual(ui._commands()[0][1],'gui/emote.x9f2.dds')
            self.assertIs(ui._hit(20,20),emote)
            now.return_value = .08
            self.assertEqual(ui._commands()[0][1],'gui/emote.x9f4.dds')
            now.return_value = .11
            self.assertEqual(ui._commands()[0][1],'gui/emote.x9f2.dds')
            bubble = self.make('gclick_animate_scale',"filename='bubble.wap' size='(100,100)'")
            ui.do_command(bubble,'gclick_animate_scale_set_speed','speed=3')
            ui.do_command(bubble,'gclick_animate_scale_set_size',"filename='bubble.wap' path='gui' size='(48,64)'")
            self.assertEqual(ui.do_command(bubble,'get_size'),(48,64))
            self.assertIs(ui._hit(46,60),bubble)
            self.assertIsNone(ui._hit(52,80))
            now.return_value = .17
            self.assertEqual(ui._commands()[1][1:6],('gui/bubble.x9f1.dds',2,3,48,64))

    def test_animation_completion_and_pause(self):
        ui = self.ui
        self.draw.dimensions.side_effect = lambda name: (64,64) if name in (
            'gui/load.wap','gui/load.x9f1.dds','gui/load.x9f2.dds') else None
        with patch.object(ui.time,'time',return_value=10.) as now:
            ani = self.make('animate',"filename='load.wap'")
            ui.do_command(ani,'set_speed','speed=0.00')
            ui.do_command(ani,'set_picture_frame','frame=10')
            ui.do_command(ani,'set_cycle','ani_cycle=1 mode=0')
            now.return_value = 10.15
            self.assertEqual(ui._commands()[0][1],'gui/load.x9f1.dds')
            now.return_value = 10.61
            self.assertEqual(ui._commands()[0][1],'gui/load.x9f2.dds')
            ui._commands()
            ani.wrapper.on_message.assert_called_once_with(200010)
            ui.do_command(ani,'set_cycle','ani_cycle=-1 mode=0')
            now.return_value = 11.05
            self.assertEqual(ui._commands()[0][1],'gui/load.x9f1.dds')
            ui.do_command(ani,'set_speed','speed=604800.00')
            now.return_value = 11.45
            self.assertEqual(ui._commands()[0][1],'gui/load.x9f1.dds')
            ui.do_command(ani,'set_frame','frame=0')
            self.assertEqual(ui._commands()[0][1],'gui/load.wap')
            ani.wrapper.on_message.assert_called_once_with(200010)

    def test_keyed_animation_from_invisible_first_frame(self):
        ui = self.ui
        item = self.make('image',"filename='bg.wap'")
        with patch.object(ui.time,'time',return_value=0.) as now:
            ui.do_command(item,'create_anim','frames=12')
            for key in ("track='alpha' frame=0 value=0 type='linear'",
                        "track='alpha' frame=12 value=100 type='linear'",
                        "track='coord' frame=0 x=0 y=-121 type='linear'",
                        "track='coord' frame=6 x=0 y=-129 type='linear'"):
                ui.do_command(item,'anim_add_key',key)
            ui.do_command(item,'play_anim','loop=0 frame=0 relative_coord=0')
            ui.do_command(item,'seek_anim','frame=0')
            self.assertEqual(ui.flush(),0)
            now.return_value = 6. / ui.do_command(item,'anim_get_fps')
            self.assertEqual(ui.flush(),1)
            self.assertEqual(self.draw.set_frame.call_args.args[0][0][2:],(0,-129,32,24,0x7fffffff))
            ui.do_command(item,'anim_modify_key',"track='alpha' frame=12 value=80 type='linear'")
            now.return_value *= 2
            self.assertEqual(ui.flush(),1)
            self.assertEqual(item.alpha,204)
            self.assertIsNone(ui.flush())
            ui.do_command(item,'stop_anim')
            ui.do_command(item,'clear_anim')
            self.assertNotIn('tracks',item.attrs)

    def test_input_focus_and_password_mask(self):
        panel = self.make("dialog")
        edit = self.make("gedit", "font_id=1 width=80 style='password'", panel)
        other = self.make("gedit", "font_id=1", panel)
        self.ui.do_command(edit, "active", "active=1")
        self.ui.do_command(other, "active", "active=0")
        self.assertTrue(self.ui.do_command(edit, "is_active"))
        self.ui.do_command(edit, "gedit_set_max_num", "num=3")
        for char in "abcd":
            self.ui.handleCharEvent(char)
        self.assertEqual(self.ui.do_command(edit, "get_text"), b"abc")
        self.assertEqual(self.ui._commands()[0][1], "***")
        self.ui.handleKeyEvent(True, 14, 0, 0)
        self.assertEqual(self.ui.do_command(edit, "get_text"), b"ab")
        self.ui.do_command(edit, "set_edit_command", "cmd=1")
        self.ui.do_command(edit, "add_string", "string='x' id=0")
        self.assertEqual(self.ui.do_command(edit, "get_text"), b"x")
        self.ui.handleKeyEvent(True, 28, 0, 0)
        edit.wrapper.on_message.assert_called_with(200009)
        self.ui.do_command(panel, "hide", "hide=1")
        self.assertFalse(self.ui.handleCharEvent("z"))
        self.assertEqual(self.ui._commands(), [])
        self.ui.destroy(panel)
        self.assertNotIn("string", edit.attrs)

    def test_rich_label(self):
        ui = self.ui
        node = self.make("rich_label", "font_id=1 width=32 string='hello#rworld'")
        ui.do_command(node, "icon_path", "format='gamma/icon/emote/%.2d.wap' path='gui' speed=1")
        self.assertEqual(node.attrs["icons"], ("gamma/icon/emote/%.2d.wap", "gui", 1))
        ui.do_command(node, "rlabel_line_height", "line_space=2")
        self.assertEqual(ui.do_command(node, "get_height"), 70)
        self.assertEqual([c[1] for c in ui._commands()], ["hell", "o", "worl", "d"])
        with self.assertRaises(NotImplementedError):
            ui.do_command(node, "unknown")

    def test_deferred_size_and_readiness(self):
        ui = self.ui
        ui.asyncLoadEnable(True)
        parent = self.make("dialog", "optimizeLoad=1")
        child = self.make("image", "filename='gamma/icon.wap' path='gui'", parent)
        ui.set_loadready_filter(parent, "image;scale_image")
        self.draw.dimensions.assert_not_called()
        self.assertFalse(ui.do_command(parent, "is_children_load_ready"))
        ui.do_command(parent, "mark_children_load_dirty")
        ui.flush()
        parent.wrapper.on_message.assert_called_once_with(300018)
        self.assertEqual(ui.do_command(child, "get_size"), (32, 24))
        ui.enableGetLevelDescOptimize(False)
        self.draw.dimensions.return_value = None
        ui.do_command(parent, "mark_children_load_dirty")
        ui.asyncLoadEnable(False)
        self.assertFalse(ui.do_command(parent, "is_children_load_ready"))

    def test_button_pointer_and_disable(self):
        ui = self.ui
        button = self.make("text_button", "path='gui' filename='gamma/b.wap'")
        self.assertTrue(ui.handleMouseEvent(0, 0, 0))
        self.assertIn(".x9f1.dds", ui._commands()[0][1])
        self.assertTrue(ui.handleKeyEvent(True, 256, 0, 0))
        self.assertIn(".x9f2.dds", ui._commands()[0][1])
        ui.do_command(button, "disable", "disable=1")
        self.assertIn(".x9f3.dds", ui._commands()[0][1])
        self.assertFalse(ui.handleKeyEvent(False, 256, 0, 0))
        self.assertIsNone(ui._hit(12,13))

    def test_scroll_range_drag_wheel_and_resize(self):
        ui = self.ui
        thumb = self.make("gscroll", "width=6 height=100 max=100 filename='gamma/scroll.wap'")
        ui.do_command(thumb, "gscroll_set_current", "current=120")
        ui.do_command(thumb, "gscroll_set_max", "max=80")
        self.assertEqual(ui.do_command(thumb, "gscroll_get_current"), 80)
        ui.do_command(thumb, "gscroll_set_sensor_width", "width=24")
        ui.do_command(thumb, "gscroll_set_mouse_step", "mouse_step=8")
        self.win.cursor.return_value = (12,53)
        self.assertTrue(ui.handleKeyEvent(True, 256, 0, 0))
        self.assertEqual(ui.do_command(thumb, "gscroll_get_current"), 40)
        self.assertEqual(ui._commands()[0][2:6], (-11,41,32,24))
        self.win.cursor.return_value = (12,78)
        ui.handleMouseEvent(0,25,0)
        self.assertEqual(ui.do_command(thumb, "gscroll_get_current"), 60)
        ui.handleKeyEvent(False,256,0,0)
        ui.handleMouseEvent(0,0,120)
        self.assertEqual(ui.do_command(thumb, "gscroll_get_current"), 52)
        ui.do_command(thumb, "gscroll_resize", "width=6 height=150")
        ui.do_command(thumb, "gscroll_set_region", "x=0 y=0 w=6 h=20")
        self.assertIsNone(ui._hit(5,80))
        self.assertIs(ui._hit(5,8),thumb)

    def test_native_font_magnitude_and_scaled_image(self):
        ui = self.ui
        self.win.measure = Mock(return_value=(15,15))
        face = ui.font("SimHei", 15, -400, True)
        self.assertEqual(face.weight,-400)
        self.assertEqual(ui.font_cache_text(face,"X"),(15,15))
        self.win.measure.assert_called_once_with("SimHei",15,400,True,False,"X")
        self.make("label","font_id=%d string='X'" % face)
        image = self.make("scale_image","filename='old.wap' size='(100,50)'")
        ui.do_command(image,"set_image_scale","filename='new.wap' path='gui' size='(80,60)'")
        self.assertEqual(ui.do_command(image,"get_size"),(80,60))
        ui.do_command(image,"set_color","color=4294901760")
        ui.do_command(image,"set_alpha","alpha=50")
        text, picture = ui._commands()
        self.assertEqual(text[-1],400)
        self.assertEqual(picture,("image","gui/new.wap",2,3,80,60,0x7fff0000))
        self.assertEqual(ui.do_command(image,"get_attribute","key='alpha'"),50)
        ui.do_command(image,"image_set_mask","filename='cut.wap' path='gui' x=5 y=6")
        self.draw.supports_clip = lambda: True
        self.assertEqual(ui._commands()[1:],[("clip",7,9,32,24),picture,("clip",)])
        ui.do_command(image,"image_set_mask","filename='' path='gui' x=0 y=0")
        self.assertEqual(ui._commands(),[text,picture])

    def test_native_frame_border_selection_and_legacy_gate(self):
        ui = self.ui
        box = self.make("frame", "type='box' width=8 height=8 color=4278255360 alpha=128")
        border = self.make("frame", "type='border' width=5 height=6 color=4294967295 bcolor=4278190080")
        choice = self.make("select","width=16 height=7 select=4294901760 selecting=4294967295")
        ui.do_command(choice,"set_select","select=1")
        self.assertEqual(ui._commands(),[])
        self.draw.supports_rect = lambda: True
        cmds = ui._commands()
        self.assertEqual(cmds[0],("rect",2,3,8,8,0x8000ff00))
        self.assertEqual(cmds[1],("rect",3,4,3,4,0xff000000))
        covered = [(ix,iy) for _,x,y,w,h,c in cmds[1:6]
                   for ix in range(x,x+w) for iy in range(y,y+h)]
        self.assertEqual((len(covered),len(set(covered))),(30,30))
        self.assertEqual(cmds[6],("rect",2,3,16,7,0xffff0000))
        ui.do_command(box,"frame_set_size","width=10 height=15")
        ui.do_command(border,"frame_set_color2","color=4294967295 bcolor=4278190081")
        ui.do_command(choice,"set_select","select=0")
        self.assertEqual(ui._commands()[0][3:5],(10,15))
        self.assertEqual(ui._commands()[1][-1],0xff000001)
        self.assertEqual(len(ui._commands()),6)

    def test_masked_digit_nested_hit_and_cursor(self):
        ui = self.ui
        outer = self.make("gclipablepanel")
        inner = self.make("gclipablepanel", owner=outer)
        ui.do_command(outer, "gclipablepanel_set_clip_rect","X=0 Y=0 width=18 height=17")
        ui.do_command(inner, "gclipablepanel_set_clip_rect","X=3 Y=1 width=40 height=46")
        # SRC: XMaskPanel moves the strip of digits relative to the mask.
        digits = self.make("clickable_image","width=400 height=46 filename='numbers.wap'",inner)
        ui.do_command(digits,"set_coord","x=-320 y=0")
        self.assertIsNone(ui._hit(6,7))
        self.assertIs(ui._hit(7,7),digits)
        self.assertIs(ui._hit(19,19),digits)
        self.assertIsNone(ui._hit(20,20))
        image = ("image","gui/numbers.wap",-316,6,400,46,0xffffffff)
        self.assertEqual(ui._commands(),[image])
        self.draw.supports_clip = lambda: True
        ui.cursor("normal")
        self.assertEqual(ui._commands(),[("clip",2,3,18,17),("clip",7,7,13,13),image,("clip",),
                                         ("image","gui/cursor/normal.wap",12,13,0,0,0xffffffff)])
        ui.do_command(inner,"gclipablepanel_set_dest_pos","X=19 Y=0 ttime=0")
        self.assertIsNone(ui._hit(7,7))
        self.assertNotIn(image,ui._commands())

    def test_progress_and_timed_mask_redraw(self):
        ui = self.ui
        self.draw.supports_clip = lambda: True
        bar = self.make("gprogress","width=80 height=20 filename='bar.wap'")
        ui.do_command(bar,"progress_set_type","type=0")
        ui.do_command(bar,"progress_set_horiz","horiz=1")
        ui.do_command(bar,"set_forward","forward=0")
        ui.do_command(bar,"set_rate","rate=250")
        self.assertEqual(ui._commands()[0],("clip",62,3,20,20))
        ui.do_command(bar,"progress_set_horiz","horiz=0")
        self.assertEqual(ui._commands()[0],("clip",2,18,80,5))
        with patch.object(ui.time,"time",return_value=10.) as now:
            ui.do_command(bar,"auto_set_rate","auto_rate=750 totime=1000")
            ui.flush()
            now.return_value = 10.5
            self.assertEqual(ui.do_command(bar,"get_rate"),500)
            self.assertEqual(ui.flush(),3)
            self.assertEqual(self.draw.set_frame.call_args.args[0][0],("clip",2,13,80,10))
            now.return_value = 11.
            ui.flush()
            self.assertIsNone(ui.flush())
            self.assertEqual(ui.do_command(bar,"get_rate"),750)
            ui.do_command(bar,"set_rate","rate=0")
            self.assertEqual(ui._commands(),[])
            mask = self.make("gclipablepanel")
            self.make("image","filename='hero.wap'",mask)
            ui.do_command(mask,"gclipablepanel_set_clip_rect","X=2 Y=3 width=8 height=10")
            ui.do_command(mask,"gclipablepanel_set_dest_pos","X=14 Y=9 ttime=1000")
            now.return_value = 11.5
            self.assertEqual(ui._commands()[0],("clip",10,9,8,10))
            now.return_value = 12.
            self.assertEqual(ui._commands()[0],("clip",16,12,8,10))

    def test_world_projection_and_native_roots(self):
        self.world.install()
        native = object()
        self.gui.addRoot(native)
        item = self.gui.WorldSpaceGUI("gui/e.wap")
        item.size = (20, 10)
        self.gui.addRoot(item)
        self.assertEqual(self.gui.roots(), [native, item])
        self.assertEqual(self.ui._commands(), [])
        item.source = SimpleNamespace(applyToOrigin=lambda: (1., 0., 10.))
        item.screenOffset = (3, 7)
        item.biasPos = (0, 1, 0)
        self.assertEqual(self.ui._commands()[0][2:6], (423, 272, 20, 10))
        item.maxDistance = 5
        self.assertEqual(self.ui._commands(), [])
        item.maxDistance = 100
        item.source.applyToOrigin = lambda: (1., 0., -1.)
        self.assertEqual(self.ui._commands(), [])
        self.gui.delRoot(item)
        self.gui.delRoot(native)
        self.assertFalse(self.gui.roots())

    def make_map(self):
        ui = self.ui
        m = ui.minimap()
        panel = m.initMiniMap(Mock(),ui.mappanel(),'beta/system/minimap/bg.wap',
            'gui/beta/system/minimap/entities.tga','gui',-180,0,100,25,170,200,0,0,3,1)
        return m,panel

    def test_map_lifecycle_and_visibility(self):
        ui = self.ui
        layer = self.make('image',"filename='hud.wap'")
        before = ui._commands()
        m,panel = self.make_map()
        ui.setIsMiniMapContainer(layer,1)
        self.assertEqual(panel.absolute(),(620,0))
        self.assertEqual(ui._commands()[0][1:6],('gui/beta/system/minimap/bg.wap',620,0,170,200))
        ui.minimap_draw_order(1)
        self.assertEqual(ui._commands()[0],before[0])
        ui.minimap_draw_order(3)
        self.assertEqual(ui._commands()[-1],before[0])
        ui.minimap_topmost(True)
        self.assertEqual(ui._commands()[0],before[0])
        ui.do_command(layer,'hide','hide=1')
        self.assertEqual(ui._commands(),[])
        ui.do_command(layer,'hide','hide=0')
        ui.enableMiniMap(False)
        self.assertEqual(ui._commands(),before)
        ui.enableMiniMap(True)
        ui.destroy(panel)
        self.assertEqual(ui._commands(),before)
        self.assertIsNone(m.panel)
        self.assertIsNone(m.onClickEvent)
        self.assertEqual(m.topElementId,-1)

    def test_map_positions_and_pointer(self):
        ui = self.ui
        m,panel = self.make_map()
        # SRC: common_data/mini_map_config_data.py, castle.
        m.resize(100,25,240,404,1.)
        m.setBgImage('gui/minimap/castle.tga',1.5)
        m.setFixedMode(True,12.,-7.)
        ui.minimap_setposition(-270,20)
        self.assertEqual(panel.absolute(),(530,20))
        self.assertEqual(ui._commands()[0][1:6],('gui/minimap/castle.tga',530,20,240,404))
        self.assertEqual(m.getCoordByPos(12.,-7.),(120.,202.))
        self.assertEqual(m.getCoordByPos(22.,13.),(135.,172.))
        for m.angle in (0,90,180,270,30):
            wx,wz = m.getPosByCoord(*m.getCoordByPos(22.,13.))
            self.assertAlmostEqual(wx,22.)
            self.assertAlmostEqual(wz,13.)
        m.angle = 0
        m.onClickEvent = Mock()
        self.win.cursor.return_value = (665,192)
        self.assertTrue(ui.handleKeyEvent(True,256,0,0))
        m.onClickEvent.assert_called_with(22.,13.,True)
        self.assertTrue(ui.handleKeyEvent(False,256,0,0))
        m.onClickEvent.assert_called_with(22.,13.,False)
        m.setMapLeftTopScreenPos(100,12)
        self.assertEqual(panel.absolute(),(100,12))
        ui.enableMiniMap(False)
        self.assertFalse(ui.handleKeyEvent(True,256,0,0))
        self.assertEqual(m.onClickEvent.call_count,2)

    def test_map_and_image_transforms_support_old_native_builds(self):
        ui = self.ui
        m,panel = self.make_map()
        m.angle = 180
        obj = self.make('scale_image',"filename='rotate.wap' size='(120,60)'")
        ui.do_command(obj,'set_image_rotate','rotate=1')
        self.assertEqual([len(row) for row in ui._commands()],[7,7])
        self.draw.supports_transform = lambda: True
        self.assertEqual([row[7:] for row in ui._commands()],[(180,0),(90,0)])
        m.angle = 0
        ui.do_command(obj,'set_image_rotation','rotation=315')
        ui.do_command(obj,'set_image_rotate','rotate=-3')
        self.assertEqual(ui._commands()[-1][7:],(31.5,2))
        ui.do_command(obj,'set_image_rotate','rotate=0')
        self.assertEqual([len(row) for row in ui._commands()],[7,7])

    def test_map_dynamic_markers_and_cleanup(self):
        ui = self.ui
        self.draw.supports_clip = lambda: True
        m,panel = self.make_map()
        m.setClickRectSize(4,4,4,4)
        pos = [0.,2.,0.]
        entity = SimpleNamespace(applyToOrigin=lambda: pos)
        m.addEntity(entity,67,2,'gui/minimap/entity.tga',.5,1,True)
        m.setEntityFow(67,5,1)
        m.setEntitySamplerType(67,1)
        beacon = m.addFixedEntity((4.,0.,0.),1,0,'gui/minimap/base.tga')
        frame = ui._commands()
        self.assertEqual(frame[0],('clip',620,0,170,200))
        self.assertEqual(frame[2][1],'gui/minimap/base.tga')
        self.assertEqual(frame[3][1:6],('gui/minimap/entity.tga',697.,94.,16,12))
        self.assertEqual(frame[4],('clip',))
        self.assertEqual(m.clickMiniMapEntity(705,100),(67,))
        pos[0] = 21.
        self.assertEqual(m.clickMiniMapEntity(705,100),(-1,))
        self.assertEqual(m.clickMiniMapEntity(726,100),(67,))
        self.assertEqual(ui._commands()[3][2],718.)
        m.delFixedEntity(beacon)
        m.setEntityRenderOption(67,False)
        self.assertEqual(m.clickMiniMapEntity(726,100),(-1,))
        self.assertEqual(len(ui._commands()),3)
        m.delEntitiesOfType(2)
        self.assertFalse(m.entities or m.entity_fow)
        m.addEntity(entity,67,2,'gui/minimap/hero.tga')
        ui.destroy(panel)
        self.assertFalse(m.entities or m.entity_fow)

    def test_map_reused_health_bar_and_entity_hover(self):
        ui = self.ui
        m,panel = self.make_map()
        m.setClickRectSize(5,5,5,5)
        m.checkEntityEnterLeave = True
        m.entityEnterCb,m.entityLeaveCb = Mock(),Mock()
        entity = SimpleNamespace(applyToOrigin=lambda: (0.,0.,0.))
        other = SimpleNamespace(applyToOrigin=lambda: (16.,0.,9.))
        bar = self.make('dialog')
        ui.create(Mock(),bar,'image',-6,-15,0,"filename='hp.wap'")
        m.addEntity(entity,1,4,'gui/hero.wap')
        m.addEntity(other,2,4,'gui/h2.wap')
        m.setEntityAttachedUiHandle(1,bar)
        self.assertEqual(ui._commands()[-1][1:4],('gui/hp.wap',699,85))
        self.win.cursor.return_value = (705,100)
        ui.handleMouseEvent(0,0,0)
        ui.handleMouseEvent(0,0,0)
        m.entityEnterCb.assert_called_once_with(1,705,100)
        m.setEntityAttachedUiHandle(2,bar)
        m.delEntity(1)
        m.entityLeaveCb.assert_called_once_with(1,705,100)
        self.assertEqual(ui._commands()[-1][1:4],('gui/hp.wap',715,76))
        m.setEntityRenderOption(2,False)
        self.assertFalse(any(r[1]=='gui/hp.wap' for r in ui._commands()))
        m.clearAllEntity()
        self.assertFalse(m.attached)

    def test_world_label_alpha(self):
        label = self.gui.WorldLabelGUI("ok", self.font)
        self.gui.addRoot(label)
        label.source = SimpleNamespace(applyToOrigin=lambda: (0.,0.,60.))
        label.fadeStart, label.fadeEnd, label.minAlpha = 50, 70, .1
        label.colour = (255,64,32,200)
        shader = SimpleNamespace(alpha=.5)
        label.addShader(shader, "alphaShader")
        command = self.ui._commands()[0]
        self.assertEqual(command[:4], ("text","ok",392,292))
        self.assertEqual(command[6], (55 << 24) | 0xff4020)
        label.delShader(shader)
        self.assertEqual(self.ui._commands()[0][6] >> 24, 110)


if __name__ == "__main__":
    unittest.main()
