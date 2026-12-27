// Included once from client/finale_app.cpp.
// SRC: FinaleApp::draw, Moo::DeviceCallback and pyscript/script.hpp's
// PY_MODULE_FUNCTION. Python calls submit data; D3D is only used on draw.
#pragma once
#include "moo/device_callback.hpp"
#include "moo/render_context.hpp"
#include "resmgr/bwresource.hpp"
#include "resmgr/x9_wap.hpp"
#include "resmgr/multi_file_system.hpp"
#include "pyscript/script.hpp"
#include "x9_commands.hpp"
#include "x9_preview.hpp"
#include <memory>
#include <mutex>

BW_BEGIN_NAMESPACE
namespace X9Draw {

class ImageSource : public X9UI::Source {
public:
    bool read(const std::string& path, X9UI::Bytes& bytes) override {
        BinaryPtr data = BWResource::instance().fileSystem()->readFile(
            BW::StringRef(path.data(), path.size()));
        // SRC: C_ui._image_frame and x9_commands.hpp::imagePath.
        // Loose DDS overrides take priority over the corresponding WAP frame.
        if (!data && getenv("WF_X9_PROJECT")) {
            std::string wap;
            size_t frame = 0, size = 0;
            if (!X9Wap::source(path, wap, frame)) return false;
            BinaryPtr raw = BWResource::instance().fileSystem()->readFile(
                BW::StringRef(wap.data(), wap.size()));
            if (!raw || raw->len() <= 0) return false;
            const auto* first = reinterpret_cast<const unsigned char*>(raw->cdata());
            return X9Wap::dds(X9Wap::Bytes(first, first + raw->len()), frame, size, &bytes);
        }
        if (!data || data->len() <= 0) return false;
        const unsigned char* start = reinterpret_cast<const unsigned char*>(data->cdata());
        bytes.assign(start, start + data->len());
        return true;
    }
};

class DeviceResources final : public Moo::DeviceCallback, public ImageSource {
public:
    X9UI::Renderer renderer;
    // Release all default-pool textures and D3DX objects before Reset/ResetEx.
    // They are recreated lazily from the current command list on the next draw.
    void deleteUnmanagedObjects() override { renderer.release(); }
    void deleteManagedObjects() override { renderer.release(); }
    bool recreateForD3DExDevice() const override { return true; }
};

static DeviceResources* resources = nullptr;
static std::mutex frameMutex;
static std::shared_ptr<const X9UI::Commands> pending;
static X9UI::Stats last;

static PyObject* py_set_frame(PyObject* args) {
    PyObject* commands = nullptr;
    if (!PyArg_ParseTuple(args, "O:set_frame", &commands)) return nullptr;
    try {
        auto frame = std::make_shared<X9UI::Commands>();
        if (!X9UI::parse(commands, *frame)) return nullptr;
        std::lock_guard<std::mutex> lock(frameMutex);
        pending = frame;
    } catch (const std::bad_alloc&) {
        return PyErr_NoMemory();
    }
    Py_RETURN_NONE;
}
PY_MODULE_FUNCTION( set_frame, _x9draw )

static PyObject* py_supports_rect(PyObject* args) {
    if (!PyArg_ParseTuple(args, ":supports_rect")) return nullptr;
    Py_RETURN_TRUE;
}
PY_MODULE_FUNCTION( supports_rect, _x9draw )

static PyObject* py_supports_clip(PyObject* args) {
    if (!PyArg_ParseTuple(args, ":supports_clip")) return nullptr;
    Py_RETURN_TRUE;
}
PY_MODULE_FUNCTION( supports_clip, _x9draw )

static PyObject* py_supports_transform(PyObject* args) {
    if (!PyArg_ParseTuple(args, ":supports_transform")) return nullptr;
    Py_RETURN_TRUE;
}
PY_MODULE_FUNCTION( supports_transform, _x9draw )

static PyObject* py_viewport(PyObject* args) {
    if (!PyArg_ParseTuple(args, ":viewport")) return nullptr;
    return Py_BuildValue("(ii)", int(Moo::rc().screenWidth()), int(Moo::rc().screenHeight()));
}
PY_MODULE_FUNCTION( viewport, _x9draw )

static PyObject* py_dimensions(PyObject* args) {
    PyObject* name = nullptr;
    if (!PyArg_ParseTuple(args, "O:dimensions", &name)) return nullptr;
    try {
        ImageSource source;
        std::string path;
        UINT width, height;
        if (!X9UI::imagePath(name, path)) {
            if (!PyErr_ExceptionMatches(PyExc_ValueError)) return nullptr;
            PyErr_Clear();
            Py_RETURN_NONE;
        }
        if (!X9UI::dimensions(source, path, width, height)) Py_RETURN_NONE;
        return Py_BuildValue("(II)", width, height);
    } catch (const std::bad_alloc&) {
        return PyErr_NoMemory();
    }
}
PY_MODULE_FUNCTION( dimensions, _x9draw )

static PyObject* py_stats(PyObject* args) {
    if (!PyArg_ParseTuple(args, ":stats")) return nullptr;
    X9UI::Stats stats;
    unsigned count = 0;
    {
        std::lock_guard<std::mutex> lock(frameMutex);
        stats = last;
        if (pending) count = unsigned(pending->size());
    }
    return Py_BuildValue("{s:I,s:I,s:I,s:I,s:I,s:I,s:I,s:I,s:I}", "submitted", count,
        "frames", stats.frames, "images", stats.images, "text", stats.text, "missing", stats.missing,
        "errors", stats.errors, "textures", stats.textures, "fonts", stats.fonts, "rects", stats.rects);
}
PY_MODULE_FUNCTION( stats, _x9draw )

static PyObject* py_preview(PyObject* args) {
    if (!PyArg_ParseTuple(args, ":preview")) return nullptr;
    std::shared_ptr<const X9UI::Commands> frame;
    {
        std::lock_guard<std::mutex> lock(frameMutex);
        frame = pending;
    }
    try {
        ImageSource source;
        const X9UI::Commands empty;
        const X9UI::Commands& submitted = frame ? *frame : empty;
        X9UI::Preview result = X9UI::preview(Moo::rc().device(), Moo::rc(), source, submitted,
                                            _wgetenv(L"WF_X9_LAYOUT_BMP"));
        return Py_BuildValue("{s:s,s:s,s:O,s:I,s:I,s:I,s:I,s:I,s:I,s:I,s:I}",
            "mode", "offscreen", "status", result.status, "saved", result.saved ? Py_True : Py_False,
            "width", result.width, "height", result.height, "submitted", unsigned(submitted.size()),
            "images", result.stats.images, "text", result.stats.text,
            "missing", result.stats.missing, "errors", result.stats.errors, "rects", result.stats.rects);
    } catch (const std::bad_alloc&) {
        return PyErr_NoMemory();
    }
}
PY_MODULE_FUNCTION( preview, _x9draw )

// Developer scene inspection uses the same OSE camera and backbuffer.
// Leave tw2 running while excluding the login layer only from this view.
static bool inspectWorld = false;
static unsigned worldFrames = 0;
static PyObject * py_inspect_world(PyObject * args) {
    int enabled;
    if (!PyArg_ParseTuple(args, "i:inspect_world", &enabled)) return nullptr;
    if (!getenv("WF_X9_SCENE")) {
        PyErr_SetString(PyExc_RuntimeError, "Scene inspection was not enabled");
        return nullptr;
    }
    inspectWorld = enabled != 0;
    worldFrames = 0;
    Py_RETURN_NONE;
}
PY_MODULE_FUNCTION( inspect_world, _x9draw )

static void draw() {
    if (inspectWorld) return;
    std::shared_ptr<const X9UI::Commands> frame;
    {
        std::lock_guard<std::mutex> lock(frameMutex);
        frame = pending;
    }
    if (!frame || (frame->empty() && !resources)) return;
    X9UI::Stats stats;
    try {
        if (!resources) resources = new DeviceResources;
        resources->renderer.draw(Moo::rc().device(), *resources, *frame);
        stats = resources->renderer.stats();
    } catch (const std::bad_alloc&) {
        if (resources) resources->renderer.release();
        ++stats.errors;
    }
    std::lock_guard<std::mutex> lock(frameMutex);
    last = stats;
}

static void capture() {
    if (!resources) return;
    if (getenv("WF_X9_SCENE") && (!inspectWorld || ++worldFrames < 30)) return;
    static X9UI::Capture once;
    try {
        X9UI::Capture::Result result = once.save(Moo::rc().device(), resources->renderer.stats());
        if (result == X9UI::Capture::Saved) {
            INFO_MSG("X9: captured first UI frame to WF_X9_CAPTURE\n");
        } else if (result == X9UI::Capture::Failed) {
            WARNING_MSG("X9: UI capture failed; use a new .bmp path under this workspace\n");
        }
    } catch (const std::bad_alloc&) {
        WARNING_MSG("X9: not enough memory for UI capture\n");
    }
}

static void fini() {
    delete resources;
    resources = nullptr;
    std::lock_guard<std::mutex> lock(frameMutex);
    pending.reset();
    last = X9UI::Stats();
}
} // namespace X9Draw
BW_END_NAMESPACE
