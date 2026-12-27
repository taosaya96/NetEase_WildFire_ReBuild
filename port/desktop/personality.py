"""Native startup and input ABI of the original X9 personality."""
def adapt_personality(src, patch):
    # SRC: ENTITIES_PY/client/tw2.py lines 174,365,408,428. The 14.4.1
    # default calls init(scripts, engine, prefs[, gui]), then event objects.
    # X9 has one config section and primitive positional arguments.
    final=src/'client/finale_app.cpp'
    old_fini='''        ScriptObject finiResult = Personality::instance().callMethod( "fini",
            ScriptErrorPrint( "App::~App: " ),
            /* allowNullMethod */ false );
        if (finiResult && getenv("WF_X9_RES"))
            INFO_MSG("X9: tw2.fini returned normally\\n");'''
    original='''        Personality::instance().callMethod( "fini",
            ScriptErrorPrint( "App::~App: " ),
            /* allowNullMethod */ false );'''
    anchor=old_fini if 'ScriptObject finiResult =' in final.read_text(errors='replace') else original
    patch(final,anchor,old_fini.replace('getenv("WF_X9_RES")',
          '(getenv("WF_X9_RES") || getenv("WF_X9_PROJECT"))'))
    patch(final,'''    DataSectionPtr scriptsConfig;
    if (!s_usingDeprecatedBigWorldXML)''',
          '''    const bool x9Tw2 = (persName == "tw2");
    DataSectionPtr scriptsConfig;
    if (!x9Tw2 && !s_usingDeprecatedBigWorldXML)''')
    patch(final,'''    int extraParam = s_usingDeprecatedBigWorldXML ? 0 : 2;
    PyObject * pTuple = NULL;
    if (DeviceApp::s_pGUIProgress_)''',
          '''    int extraParam = (x9Tw2 || s_usingDeprecatedBigWorldXML) ? 0 : 2;
    PyObject * pTuple = NULL;
    if (!x9Tw2 && DeviceApp::s_pGUIProgress_)''')
    patch(final,'''    DataSectionPtr engineConfig = AppConfig::instance().pRoot();
    if (!s_usingDeprecatedBigWorldXML)''',
          '''    DataSectionPtr engineConfig = AppConfig::instance().pRoot();
    if (!x9Tw2 && !s_usingDeprecatedBigWorldXML)''')
    patch(final,'''    Personality::instance().callMethod( "init",''',
          '''    ScriptObject initResult = Personality::instance().callMethod( "init",''')
    patch(final,'    //  Load it into the __main__ modules list too',
          '''    if (x9Tw2 && !initResult) return false;
    if (x9Tw2) INFO_MSG("X9: tw2.init returned normally\\n");

    //  Load it into the __main__ modules list too''')
    patch(final, '    Personality::instance().callMethod( "start",',
          '    ScriptObject startResult = Personality::instance().callMethod( "start",')
    patch(final, '''        ScriptErrorPrint( "App::init (start personality): " ),
        /* allowNullMethod */ false );''',
          '''        ScriptErrorPrint( "App::init (start personality): " ),
        /* allowNullMethod */ false );
    if (x9Tw2 && !startResult) return false;
    if (x9Tw2) INFO_MSG("X9: tw2.start returned normally\\n");''')
    patch(final,'    // Import the personality script',
          '''    // UI inspection needs Ashes and the canvas fully initialized.
    if (getenv("WF_X9_LAYOUT") && getenv("WF_X9_IMPORT_REPORT"))
        PyRun_SimpleString("import BWAutoImport; BWAutoImport.preview_layout()");
    // Import the personality script''')
    app=src/'client/app.cpp'
    patch(app, '#include "app.hpp"', '#include "app.hpp"\n#include "input/vk_map.hpp"')
    patch(app, 'bool App::handleKeyEvent(const KeyEvent & event)',
          '''static bool usesX9Input()
{
    DataSectionPtr config = AppConfig::instance().pRoot();
    return config && config->readString("personality", "") == "tw2";
}

bool App::handleKeyEvent(const KeyEvent & event)''')
    patch(app, '''\t\tScriptObject ret= Personality::instance().callMethod( "handleKeyEvent",
\t\t\tScriptArgs::create( event ),''',
          '''\t\tScriptObject ret= Personality::instance().callMethod( "handleKeyEvent",
            usesX9Input() ? ScriptArgs::create(event.isKeyDown(), int(event.key()),
                int(VKMap::toVKey(event.key())), int(event.modifiers())) :
                ScriptArgs::create( event ),''')
    patch(app, '''\t\t"handleMouseEvent",
\t\tScriptArgs::create( event ),''',
          '''\t\t"handleMouseEvent",
        usesX9Input() ? ScriptArgs::create(int(event.dx()),int(event.dy()),int(event.dz())) :
            ScriptArgs::create( event ),''')
    patch(app,'bool App::handleMouseEvent( const MouseEvent & event )',
          '''namespace X9Win { extern bool motionEnabled; }

void postX9WindowEvent(const char * name, int value)
{
    if (!App::pInstance() || App::instance().isQuiting() ||
        !Py_IsInitialized() || !usesX9Input() || !Personality::instance()) return;
    ScriptObject fn = Personality::instance().getAttribute(name, ScriptErrorClear());
    if (fn)
        Script::callNextFrame(fn.newRef(), Py_BuildValue("(i)",value), "X9: window event: ");
}

bool App::handleMouseEvent( const MouseEvent & event )''')
    patch(app, '\t// We give the personality script any movements',
          '''    if (usesX9Input() && !X9Win::motionEnabled && event.dz() == 0)
        return activeCursor_ && activeCursor_->handleMouseEvent(event);
\t// We give the personality script any movements''')
    win=src/'client/bw_winmain.cpp'
    patch(win, 'BW_USE_NAMESPACE',
          '''BW_BEGIN_NAMESPACE
void postX9WindowEvent(const char * name, int value);
BW_END_NAMESPACE
BW_USE_NAMESPACE''')
    patch(win, 'case WM_ACTIVATE:',
          '''case WM_ACTIVATEAPP:
            if (g_bAppStarted) postX9WindowEvent("onAppActivate",wParam != 0);
            break;
        case WM_NCLBUTTONDOWN:
            if (g_bAppStarted) postX9WindowEvent("onNcAction",0);
            break;
        case WM_ACTIVATE:''')

