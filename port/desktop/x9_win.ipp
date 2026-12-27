// Native bindings for the X9 Python UI and a local development desktop.
namespace X9Win {
static PyObject * desktop(PyObject *, PyObject *) {
    return Py_BuildValue("(ii)", GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN));
}

static PyObject * cursor(PyObject *, PyObject *args) {
    HWND hwnd = App::instance().hWnd();
    POINT pt;
    if (!GetCursorPos(&pt) || !ScreenToClient(hwnd, &pt))
        return PyErr_SetFromWindowsErr(0);
    if (PyTuple_GET_SIZE(args)) {
        int x, y;
        if (!PyArg_ParseTuple(args,"ii",&x,&y)) return NULL;
        // Probes run in the background and must never take over the desktop.
        if (GetForegroundWindow() == hwnd && IsWindowVisible(hwnd)) {
            POINT dst = { x, y };
            if (!ClientToScreen(hwnd,&dst) || !SetCursorPos(dst.x,dst.y))
                return PyErr_SetFromWindowsErr(0);
        }
    }
    return Py_BuildValue("(ii)",int(pt.x),int(pt.y));
}

static PyObject * measure(PyObject *, PyObject *args) {
    PyObject *face, *text;
    int height, weight, italic, underline;
    if (!PyArg_ParseTuple(args,"UiiiiU",&face,&height,&weight,&italic,&underline,&text))
        return NULL;
    if (height<1 || height>4096 || weight<0 || weight>1000) {
        PyErr_SetString(PyExc_ValueError,"Invalid X9 font dimensions");
        return NULL;
    }
    HDC dc = CreateCompatibleDC(NULL);
    if (!dc) return PyErr_SetFromWindowsErr(0);
    HFONT f = CreateFontW(-height,0,0,0,weight,italic,underline,FALSE,
            DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, ANTIALIASED_QUALITY,
            DEFAULT_PITCH, reinterpret_cast<LPCWSTR>(PyUnicode_AS_UNICODE(face)));
    if (!f) { DeleteDC(dc); return PyErr_SetFromWindowsErr(0); }
    HGDIOBJ old = SelectObject(dc,f);
    SIZE size = {0,0};
    BOOL ok = old && GetTextExtentPoint32W(dc,
            reinterpret_cast<LPCWSTR>(PyUnicode_AS_UNICODE(text)),PyUnicode_GET_SIZE(text),&size);
    if (old) SelectObject(dc,old);
    DeleteObject(f);
    DeleteDC(dc);
    if (!ok) return PyErr_SetFromWindowsErr(0);
    return Py_BuildValue("(ii)",int(size.cx),int(size.cy));
}

// SRC: guis/xnui.py::loadingPro -> BigWorld.loadingStep(0.01)
static PyObject * step(PyObject *, PyObject *args) {
    float value = 0.f;
    if (!PyArg_ParseTuple(args,"f",&value)) return NULL;
    if (DeviceApp::s_pStartupProgTask_)
        return PyBool_FromLong(DeviceApp::s_pStartupProgTask_->step(value));
    Py_RETURN_FALSE;
}

static PyObject * show(PyObject *, PyObject *args) {
    int visible = 0;
    if (!PyArg_ParseTuple(args, "i", &visible)) return NULL;
    HWND window = App::instance().hWnd();
    if (!visible || getenv("WF_X9_VISIBLE")) {
        ShowWindow(window,visible ? SW_SHOWNOACTIVATE : SW_HIDE);
    }
    return PyBool_FromLong(IsWindowVisible(window));
}

static PyObject * state(PyObject *, PyObject *) {
    HWND window = App::instance().hWnd();
    RECT bounds = {0};
    if (!GetClientRect(window,&bounds)) return PyErr_SetFromWindowsErr(0);
    return Py_BuildValue("(iiii)",int(bounds.right),int(bounds.bottom),
                          int(Moo::rc().windowed()),int(IsZoomed(window)));
}

static PyObject * client_hwnd(PyObject *, PyObject *) {
    return PyLong_FromVoidPtr(App::instance().hWnd());
}

// SRC: guis/frameui.py, guis/logon/logonmanager.py. Only manipulate
// this client's own window, preserving the render surface pixel dimensions.
static PyObject * center(PyObject *, PyObject *) {
    HWND window = App::instance().hWnd();
    if (!Moo::rc().windowed() || IsIconic(window) || IsZoomed(window)) Py_RETURN_FALSE;
    MONITORINFO monitor = { sizeof(MONITORINFO) };
    RECT bounds = {0};
    if (!GetMonitorInfo(MonitorFromWindow(window, MONITOR_DEFAULTTONEAREST), &monitor) ||
        !GetWindowRect(window, &bounds))
        return PyErr_SetFromWindowsErr(0);
    const RECT& r = monitor.rcWork;
    int x = (r.left + r.right - (bounds.right - bounds.left)) / 2;
    int y = (r.top + r.bottom - (bounds.bottom - bounds.top)) / 2;
    if (!SetWindowPos(window, NULL, x, y, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOZORDER))
        return PyErr_SetFromWindowsErr(0);
    if (!GetWindowRect(window, &bounds)) return PyErr_SetFromWindowsErr(0);
    return PyBool_FromLong(bounds.left == x && bounds.top == y);
}

bool motionEnabled = true;
static PyObject * mouse_motion(PyObject *, PyObject *args) {
    int enabled = 0;
    if (!PyArg_ParseTuple(args, "i", &enabled)) return NULL;
    motionEnabled = enabled != 0;
    return PyBool_FromLong(motionEnabled);
}

static bool resizeLocked = false;
static PyObject * updateFrame(bool border, bool lock) {
    HWND window = App::instance().hWnd();
    if (!Moo::rc().windowed() || IsIconic(window) || IsZoomed(window)) Py_RETURN_FALSE;
    RECT area = {0};
    POINT origin = {0};
    const DWORD current = GetWindowLong(window, GWL_STYLE);
    const DWORD ext = GetWindowLong(window, GWL_EXSTYLE);
    const DWORD mask = WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_THICKFRAME | WS_POPUP;
    DWORD next = current & ~mask;
    if (border) {
        next |= WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
        if (!lock) next |= WS_THICKFRAME | WS_MAXIMIZEBOX;
    } else {
        next |= WS_POPUP;
    }
    if (current != next) {
        if (!GetClientRect(window, &area) || !ClientToScreen(window, &origin) ||
            !AdjustWindowRectEx(&area, next, GetMenu(window) != NULL, ext))
            return PyErr_SetFromWindowsErr(0);
        SetLastError(0);
        if (!SetWindowLong(window, GWL_STYLE, next) && GetLastError())
            return PyErr_SetFromWindowsErr(0);
        if (!SetWindowPos(window, NULL, origin.x + area.left, origin.y + area.top,
            area.right - area.left, area.bottom - area.top,
            SWP_FRAMECHANGED | SWP_NOACTIVATE | SWP_NOZORDER)) {
            const DWORD error = GetLastError();
            SetWindowLong(window, GWL_STYLE, current);
            return PyErr_SetFromWindowsErr(error);
        }
    }
    if ((GetWindowLong(window, GWL_STYLE) & mask) != (next & mask)) Py_RETURN_FALSE;
    resizeLocked = lock;
    Py_RETURN_TRUE;
}

static PyObject * border(PyObject *, PyObject *args) {
    int enabled = 0;
    if (!PyArg_ParseTuple(args, "i", &enabled)) return NULL;
    return updateFrame(enabled != 0, resizeLocked);
}

static PyObject * lock_resize(PyObject *, PyObject *args) {
    int locked = 0;
    if (!PyArg_ParseTuple(args, "i", &locked)) return NULL;
    DWORD style = GetWindowLong(App::instance().hWnd(), GWL_STYLE);
    return updateFrame((style & WS_CAPTION) == WS_CAPTION, locked != 0);
}

static PyObject * purgeAll(PyObject *, PyObject *) {
    BWResource::instance().purgeAll();
    Py_RETURN_NONE;
}

static PyMethodDef api[] = {
    { "client_hwnd", client_hwnd, METH_NOARGS, "Window owned by this client" },
    { "center", center, METH_NOARGS, "Center this client on its own monitor" },
    { "border", border, METH_VARARGS, "Change the client window frame" },
    { "lock_resize", lock_resize, METH_VARARGS, "Control window sizing" },
    { "mouse_motion", mouse_motion, METH_VARARGS, "Forward movement to the X9 personality" },
    { "purgeAll", purgeAll, METH_NOARGS, "Drop cached data sections" },
    { "state", state, METH_NOARGS, "Client bounds and display state" },
    { "show", show, METH_VARARGS, "Show only the foreground test profile" },
    { "step", step, METH_VARARGS, "Advance the OSE loading task" },
    { "desktop", desktop, METH_NOARGS, "Primary desktop dimensions" },
    { "cursor", cursor, METH_VARARGS, "Client-space cursor position" },
    { "measure", measure, METH_VARARGS, "GDI font text extent" },
    { NULL, NULL, 0, NULL }
};
} // namespace X9Win

