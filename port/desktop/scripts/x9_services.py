"""Service boundary for the disconnected desktop project."""
# SRC: system/network.py, helper/client_services/unisdkwrapper.py,
# guis/logon/logonmanager.py, helper/elklogger.py.
# No network, session, credentials, account data, or successful sign-in.
disabled = set()


def _disabled(name):
    def refuse(*a,**kw):
        if name not in disabled:
            print "X9: external service unavailable:",name
            disabled.add(name)
        return False
    return refuse


def configure(name, module):
    if name=='system.network':
        # ServerArea.__init__ establishes an empty, unconnected list.
        module.ServerArea.load = _disabled('remote server list')
    elif name=='helper.elklogger':
        module.send_elk_log = _disabled('analytics')
    elif name=='helper.client_services.unisdkwrapper':
        # SRC: UniSDK is a singleton. Do not initialize external providers.
        sdk = module.UniSDK()
        sdk.initialize = _disabled('UniSDK runtime')
        sdk.login = _disabled('UniSDK authentication')
        sdk.switch_account = _disabled('remote account changes')
        sdk.is_sdk_login = _disabled('UniSDK session')
    elif name=='guis.xngui' and not hasattr(module.BigWorld, 'PyMovie'):
        # SRC: guis/xngui.py::XMovie. Preserve positioning and resource
        # names, without claiming that an unavailable decoder is playing.
        def remember(self, path):
            self._path = path or ''
        def play(self, is_play=True, is_loop=True):
            self.is_playing = False
            if is_play:
                return _disabled('X9 video decoder')()
            return False
        module.XMovie.movie = property(module.XMovie.movie.fget, remember)
        module.XMovie.play = play
    elif name=='guis.logon.logonbg':
        import BigWorld
        if not hasattr(BigWorld, 'PyMovie'):
            # SRC: logonbg.py::show_movie(False) displays the game's own
            # SYSTEM_LOADING_NORMAL_BG_LOADING2 image, including event art.
            original = module.BgMovie.show_movie
            def show_static(self, is_movie):
                return original(self, False)
            module.BgMovie.show_movie = show_static
    elif name=='guis.xnui':
        # SRC: guis/xnui.py::FXAdaptor and ModelAdaptor. OSE's actual
        # MeshAdaptor renders attached models through attachment/transform.
        # It lacks the X9-specific render target, AA and photo settings.
        class MeshOptions(object):
            def __init__(self):
                self.native = module.GUI.MeshAdaptor('')
            def __getattr__(self, name):
                return getattr(self.native, name)
            def __setattr__(self, name, value):
                if name in ('antiAliasing','directDraw','enableSRGB','modelAlpha',
                            'photoFov','projAspect'):
                    _disabled('X9 mesh option ' + name)()
                    self.__dict__[name] = value
                elif name == 'native':
                    self.__dict__[name] = value
                else:
                    setattr(self.native, name, value)
            def setSize(self, width, height=None):
                self.native.widthRelative = self.native.heightRelative = 0
                self.native.width = width
                self.native.height = width if height is None else height
        def create_mesh(self, w=256, h=None):
            adaptor = MeshOptions()
            adaptor.setSize(w, h)
            return adaptor
        def original_mesh(self):
            if isinstance(self._adaptor, MeshOptions):
                return self._adaptor.native
            return self._adaptor
        for cls in (module.ModelAdaptor, module.FXAdaptor):
            cls._create_adaptor = create_mesh
            cls.get_adaptor = original_mesh
    elif name=='guis.loadingui':
        # SRC: LoadingProgress.reset reads the key when GuiManager hides
        # a newly constructed panel. Only start/pre_start_back_city assigns
        # an instance value. There is no active loading tip before that.
        if not hasattr(module.LoadingProgress, 'tip_weight_key'):
            module.LoadingProgress.tip_weight_key = None
    elif name=='guis.tipsmgr':
        # SRC: tipsmgr.active can re-enter while creating its hidden dialogs.
        # There cannot be anything to deactivate before the first activation.
        orig_active = module.active
        def active(sender, is_on=False, active_mode=0):
            if module._instance is None and not is_on:
                return
            return orig_active(sender,is_on,active_mode)
        module.active = active
    elif name=='helper.backgroundmusic':
        module.start = _disabled('background playback')
    elif name=='guis.logon.logonmanager':
        module.LogonManager.read_usersetting = _disabled('saved user accounts')
    elif name=='guis.logon.logonpanel':
        module.LogonPanel.unisdk_login = _disabled('automatic sign-in')
        module.LogonPanel.checkClientIP = _disabled('remote address lookup')
        module.LogonPanel._check_use_movie = _disabled('external video playback')
    elif name=='system.wfmonitormanager':
        module.WFMonitorManager = _disabled('external monitor')
    elif name=='guis.logon.thirdpartylogin':
        module.InternetCafePrivilegeChecker = _disabled('external entitlement service')
        # SRC: guis/logon/thirdpartylogin.py::ThirdpartyLogin creates an
        # embedded browser as soon as LogonPanel is allocated. The offline
        # profile keeps the real selection panel but opens no external page.
        class OfflineProviders(object):
            def __init__(self, parent, *args, **kw):
                self.parentDlg = parent
                self.openidChooseDlg = module.OpenLoginChooseDlg()
                self.openidChooseDlg.visible = False
                self.webLoaded = False
                self.event_choose_openid = None

            def isLoaded(self):
                return False

            def show(self, visible):
                self.openidChooseDlg.visible = False
                if visible:
                    return _disabled('third-party browser')()
                return False

            def get_display_name(self):
                return ''

        module.ThirdpartyLogin = OfflineProviders

