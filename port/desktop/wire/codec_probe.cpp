// Offline Win32 test host. Link the already-built OSE libraries without
// importing the game personality or creating a window, connection or server.
#include "entitydef/pch.hpp"
#include "entitydef/data_types/vector_data_types.hpp"
#include "entitydef/data_types/simple_stream_element.hpp"
#include "cstdmf/memory_stream.hpp"
#include "cstdmf/md5.hpp"
#include "resmgr/xml_section.hpp"
#include "entitydef/data_types.hpp"
#include "entitydef/script_data_source.hpp"
#include "entitydef/script_data_sink.hpp"
#include "pyscript/script_math.hpp"

BW_BEGIN_NAMESPACE
// Test the edited overlays, even if entitydef.lib still contains an older copy.
// The library registers its own metadata. Avoid duplicate global registrations.
#undef SIMPLE_DATA_TYPE
#define SIMPLE_DATA_TYPE(TYPE, NAME)
#define X9C2Vector3 ProbeC2
#define X9VarIntVector4 ProbeIDs
#include "../x9_c2vector3.ipp"
#include "../x9_varint_vector4.ipp"
BW_END_NAMESPACE

BW_USE_NAMESPACE

static bool encode(DataType &type, const char *mode, MemoryOStream &wire)
{
    const bool triple = mode[0] == 'c';
    char *words[8];
    int count = 0;
    while (count < 8 && (words[count] = strtok(NULL, " \r\n"))) ++count;
    PyObject *tuple = PyTuple_New(count);
    ScriptObject value(tuple, ScriptObject::FROM_NEW_REFERENCE);
    for (int i = 0; i < count; ++i) {
        // Exercise both Win32 Python int and the long fallback.
        char *word = words[i];
        PyObject *item = triple || strchr(word, '.') ? PyFloat_FromDouble(strtod(word, NULL))
                                                     : PyInt_FromString(word, NULL, 10);
        if (!item) return false;
        PyTuple_SET_ITEM(tuple, i, item);
    }
    ScriptDataSource src(value);
    return type.isSameType(value) && type.addToStream(src, wire, false);
}

static bool checkSections(DataType &type, const void *data, int size, ScriptObject result)
{
    MemoryIStream stream(data, size);
    DataSectionPtr section = new XMLSection("ids");
    if (!type.fromStreamToSection(stream, section, false) || stream.remainingLength())
        return false;
    ScriptDataSink fromSection;
    if (!type.createFromSection(section, fromSection)) return false;
    if (PyObject_RichCompareBool(result.get(), fromSection.finalise().get(), Py_EQ) != 1)
        return false;
    ScriptDataSource src(result);
    MemoryOStream again;
    if (!type.addToSection(src, section) || !type.fromSectionToStream(section, again, false))
        return false;
    const bool match = again.size() == size && memcmp(again.data(), data, size) == 0;
    again.finish();
    return match;
}

static bool decode(DataType &type, const char *mode, const void *data, int size)
{
    MemoryIStream stream(data, size);
    ScriptDataSink dst;
    if (!type.createFromStream(stream, dst, false) || stream.remainingLength()) {
        stream.finish();
        return false;
    }
    ScriptObject result = dst.finalise();
    if (!result.exists()) return false;
    if (mode[0] == 'c' || mode[0] == 'u') {
        // Re-encode the engine's own Vector3 or exact Python integer tuple.
        ScriptDataSource source(result);
        MemoryOStream again;
        if (!type.addToStream(source, again, false) || again.size() != size ||
            memcmp(again.data(), data, size)) return false;
        again.finish();
        if (mode[0] == 'u' && !checkSections(type, data, size, result)) return false;
    }
    if (mode[0] == 'c' || mode[0] == 'C') {
        Vector3 v;
        if (!result.convertTo(v, ScriptErrorClear())) return false;
        printf(" %d %d %d", int(v[0]), int(v[1]), int(v[2]));
    } else {
        if (!PyTuple_Check(result.get()) || PyTuple_Size(result.get()) != 4) return false;
        for (int i = 0; i < 4; ++i) {
            PyObject *element = PyTuple_GET_ITEM(result.get(), i);
            if (!PyLong_Check(element)) return false;
            printf(" %llu", PyLong_AsUnsignedLongLong(element));
        }
    }
    return true;
}

static void probe(char *line, DataType &c2, DataType &ids)
{
    const char *mode = strtok(line, " \r\n");
    if (!mode) return;
    DataType &type = mode[0] == 'c' || mode[0] == 'C' ? c2 : ids;
    MemoryOStream wire;
    printf("X9");
    if (mode[0] == 'C' || mode[0] == 'U') {
        const char *hex = strtok(NULL, " \r\n");
        unsigned char bytes[64] = {};
        int size = 0;
        if (hex) {
            while (hex[0] && hex[1] && size < sizeof(bytes)) {
                unsigned value = 0;
                if (sscanf(hex, "%02x", &value) != 1) return;
                bytes[size++] = static_cast<unsigned char>(value);
                hex += 2;
            }
        }
        if (!decode(type, mode, bytes, size)) printf(" reject");
        printf("\n");
        return;
    }
    if (!encode(type, mode, wire)) {
        printf(" reject %d\n", wire.size());
        return;
    }
    const unsigned char *bytes = static_cast<unsigned char *>(wire.data());
    printf(" ");
    for (int i = 0; i < wire.size(); ++i) printf("%02x", bytes[i]);
    if (!decode(type, mode, bytes, wire.size())) printf(" decode-error");
    wire.finish();
    printf("\n");
}

int main()
{
    static_assert(sizeof(void *) == 4, "x86 only");
    Py_NoSiteFlag = Py_IgnoreEnvironmentFlag = Py_DontWriteBytecodeFlag = 1;
    Py_InitializeEx(0);
    {
        DataTypePtr c2 = new ProbeC2(NULL);
        DataTypePtr ids = new ProbeIDs(NULL);
        if (c2->streamSize() != 6 || ids->streamSize() != -1) return 2;
        char line[1024];
        while (fgets(line, sizeof(line), stdin)) {
            probe(line, *c2, *ids);
            if (PyErr_Occurred()) {
                PyErr_Print();
                return 3;
            }
        }
    }
    Py_Finalize();
    return 0;
}
