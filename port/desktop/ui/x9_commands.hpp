#pragma once
// Python 2.7 input only. No Python objects are kept past set_frame().
#include <Python.h>
#include "x9_render.hpp"

namespace X9UI {
inline bool commandError(const char* reason) {
    if (!PyErr_Occurred()) PyErr_SetString(PyExc_ValueError, reason);
    return false;
}

inline bool utf8(PyObject* item, std::string& value) {
    PyObject* encoded = nullptr;
    if (PyUnicode_Check(item)) {
        encoded = PyUnicode_AsUTF8String(item);
        if (!encoded) return false;
        item = encoded;
    }
    if (!PyString_Check(item)) return commandError("expected an image path or command name");
    const Py_ssize_t length = PyString_GET_SIZE(item);
    if (length > 0 && length <= 1024)
        value.assign(PyString_AS_STRING(item), size_t(length));
    Py_XDECREF(encoded);
    return (!value.empty() && value.find('\0') == std::string::npos) ||
        commandError("empty or invalid image path or command name");
}

inline bool wide(PyObject* item, std::wstring& value, Py_ssize_t limit) {
    if (!PyUnicode_Check(item)) return commandError("text and face must be unicode");
    const Py_ssize_t length = PyUnicode_GET_SIZE(item);
    if (length > limit) return commandError("UI text or face name exceeds the supported length");
    if (!length) return true;
    value.resize(size_t(length));
    Py_ssize_t copied = PyUnicode_AsWideChar(reinterpret_cast<PyUnicodeObject*>(item), &value[0], length);
    return (copied == length && value.find(L'\0') == std::wstring::npos) ||
        commandError("invalid unicode UI text");
}

inline bool imagePath(PyObject* item, std::string& path) {
    if (!utf8(item, path)) return false;
    for (char& c : path) {
        if (c == '\\') c = '/';
        else if (c >= 'A' && c <= 'Z') c += 'a' - 'A';
    }
    if (path.compare(0, 6, "gamma/") == 0 || path.compare(0, 5, "beta/") == 0 ||
        path.compare(0, 6, "alpha/") == 0) path = "gui/" + path;
    if (path.compare(0, 4, "gui/") != 0 || path.size() < 9 || path.find(':') != std::string::npos ||
        path.find("..") != std::string::npos || path.find("//") != std::string::npos ||
        path.find("/./") != std::string::npos) return commandError("image must be a relative gui/ resource");
    std::string ext = path.substr(path.size() - 4);
    if (ext == ".wap" || ext == ".tga" || ext == ".bmp")
        path.replace(path.size() - 4, 4, ".dds");
    else if (ext != ".dds" && ext != ".png")
        return commandError("unsupported UI image extension");
    return true;
}

inline bool number(PyObject* item, float& value, double minimum, double maximum) {
    if (!PyFloat_Check(item) && !PyInt_Check(item) && !PyLong_Check(item))
        return commandError("UI geometry must contain numbers");
    double n = PyFloat_AsDouble(item);
    if (PyErr_Occurred() || !(n >= minimum && n <= maximum))
        return commandError("invalid UI geometry, font size or weight");
    value = float(n);
    return true;
}

inline bool parse(PyObject* list, Commands& pending) {
    if (!PyList_Check(list) || PyList_GET_SIZE(list) > 8192)
        return commandError("set_frame requires a list of at most 8192 commands");
    Commands frame;
    frame.reserve(size_t(PyList_GET_SIZE(list)));
    size_t length = 0;
    for (Py_ssize_t i = 0; i < PyList_GET_SIZE(list); ++i) {
        PyObject* entry = PyList_GET_ITEM(list, i);
        if (!PyTuple_Check(entry) || !PyTuple_GET_SIZE(entry))
            return commandError("UI command must be a tuple");
        auto arg = [&](int j) { return PyTuple_GET_ITEM(entry, j); };
        std::string kind;
        if (!utf8(arg(0), kind)) return false;
        Command c;
        if (kind == "image" && (PyTuple_GET_SIZE(entry) == 7 || PyTuple_GET_SIZE(entry) == 9)) {
            if (!imagePath(arg(1), c.path)) return false;
            if (PyTuple_GET_SIZE(entry) == 9) {
                float mirror;
                if (!number(arg(7), c.angle, -360, 360) || !number(arg(8), mirror, 0, 3)) return false;
                c.mirror = unsigned(mirror);
                if (mirror != float(c.mirror)) return commandError("invalid X9 mirror flags");
            }
        } else if (kind == "text" && PyTuple_GET_SIZE(entry) == 10) {
            c.text = true;
            float size, weight;
            if (!wide(arg(1), c.message, 16384) || !wide(arg(7), c.face, LF_FACESIZE - 1) ||
                !number(arg(8), size, 1, 256) || !number(arg(9), weight, 0, 1000)) return false;
            c.size = int(size);
            c.weight = int(weight);
            length += c.message.size();
            if (length > 1048576) return commandError("too much text in one UI frame");
        } else if (kind == "rect" && PyTuple_GET_SIZE(entry) == 6) {
            c.rect = true;
        } else if (kind == "clip" && PyTuple_GET_SIZE(entry) == 1) {
            c.clip = Command::ClearClip;
            frame.push_back(std::move(c));
            continue;
        } else if (kind == "clip" && PyTuple_GET_SIZE(entry) == 5) {
            c.clip = Command::SetClip;
        } else return commandError("expected image(7/9), text(10), rect(6) or clip(1/5) command");
        const int start = c.rect || c.clip == Command::SetClip ? 1 : 2;
        if (!number(arg(start), c.x, -65536, 65536) || !number(arg(start+1), c.y, -65536, 65536) ||
            !number(arg(start+2), c.width, 0, 65536) || !number(arg(start+3), c.height, 0, 65536)) return false;
        if (c.clip == Command::SetClip) {
            frame.push_back(std::move(c));
            continue;
        }
        PyObject* colour = arg(start+4);
        if (!PyInt_Check(colour) && !PyLong_Check(colour)) return commandError("ARGB must be an integer");
        c.colour = PyLong_AsUnsignedLongMask(colour);
        if (PyErr_Occurred()) return false;
        frame.push_back(std::move(c));
    }
    pending.swap(frame);
    return true;
}
} // namespace X9UI
