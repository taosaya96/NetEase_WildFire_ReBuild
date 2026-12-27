"""Apply narrowly scoped, repeatable changes to the editable OSE copy."""
from pathlib import Path


def patch(path,old,new):
    raw=path.read_bytes()
    nl=b'\r\n' if b'\r\n' in raw else b'\n'
    a=old.encode().replace(b'\n',nl)
    b=new.encode().replace(b'\n',nl)
    if b in raw:
        return
    if raw.count(a)!=1:
        raise RuntimeError(f"Unexpected source version or local edit in {path}: {old[:55]}")
    path.write_bytes(raw.replace(a,b))


def adapt(src):
    # SRC: scene/materials.py annotates the original objects/nos_block,
    # fow and occluder objects. Preserve BSP attachment and physical flags.
    chunk=src/'lib/chunk/chunk_model.cpp'
    patch(chunk,'\t\treflectionVisible_ = pSection->readBool( "reflectionVisible", reflectionVisible_ );',
          '''        if (pSection->readBool("x9CollisionOnly",false))
            wantFlags_ = WantFlags(wantFlags_ & ~WANTS_DRAW);
\t\treflectionVisible_ = pSection->readBool( "reflectionVisible", reflectionVisible_ );''')
    patch(chunk,'\tBW_GUARD_PROFILER( ChunkModel_draw );',
          '''\tBW_GUARD_PROFILER( ChunkModel_draw );
    if (!wantsDraw()) return;''')
    # SRC: 14.4.1 includes shaders/formats/xyznuv2.xml and xyznuv2pc.xml
    # and a converter. The legacy list misses the two X9 light-only props.
    patch(src/'lib/moo/vertices.cpp','"xyznuvtb", "xyznuv2tb", "xyznuviiiww",',
          '"xyznuvtb", "xyznuv2", "xyznuv2tb", "xyznuviiiww",')
    # SRC: 23 practice normal textures use FOURCC ATI2 (BC5). D3D9 on
    # the native device can load it. Account for each 4x4 block of 16
    # bytes, including 1x1 and 2x2 mip tails, before the generic switch.
    patch(src/'lib/moo/moo_dx.cpp','        case D3DFMT_DXT1:',
          """        case static_cast<D3DFORMAT>(MAKEFOURCC('A','T','I','2')):
            return ((width + 3) / 4) * ((height + 3) / 4) * 16u;
        case D3DFMT_DXT1:""")
    # SRC: hero.def and interfaces/icombat.def use an empty Exposed element
    # for three client methods. All client methods already dispatch to clients.
    patch(src/'lib/entitydef/entity_description.cpp',
          '\tif (result && !this->canBeOnClient() && (this->client().size() > 0))',
          '''    // SRC: entities.xml plus the absence of entities/client/<name>.o
    // in entities.bag. These server-only types inherit client method lists.
    // Keep descriptors and their indices. Do not fabricate Python classes.
    bool x9ServerType = !this->canBeOnClient() && (
        name_ == "DropProducer" || name_ == "Nest" || name_ == "Puppet" ||
        name_ == "Space" || name_ == "TrapArea");
    if (x9ServerType && this->client().size() > 0)
        INFO_MSG("X9: server-only type %s retains client definitions\\n", name_.c_str());
    if (result && !x9ServerType && !this->canBeOnClient() && (this->client().size() > 0))''')
    patch(src/'lib/entitydef/method_description.cpp',
          '\tDataSectionPtr pExposed = pSection->findChild( "Exposed" );',
          '''\tDataSectionPtr pExposed = pSection->findChild( "Exposed" );
    if (component == CLIENT && (name_ == "change_equip_suit" ||
        name_ == "send_event_with_data" || name_ == "sync_apply_stopper") &&
        pExposed && pExposed->asString().empty()) {
        pExposed = NULL;
    }''')
    patch(src/'lib/resmgr/packed_section.cpp',
          'int PackedSection::asInt( int defaultVal )\n{',
          '''int PackedSection::asInt( int defaultVal )
{
    // SRC: X9 entity property Default can be PackedSection TYPE_BOOL.
    if (ownDataType_ == TYPE_BOOL) return this->asBool(false) ? 1 : 0;''')
    # SRC: rolestub.def inviteJoinRoom is a server-only MAILBOX operation.
    # Retain the descriptor and never expose the unusable argument to a client.
    patch(src/'lib/entitydef/method_description.cpp',
          '\tif (pExposed)\n\t{\n\t\tif (component == CLIENT)',
          '''    if (component == BASE && interfaceName == "RoleStub" &&
        name_ == "inviteJoinRoom" && pExposed) {
        INFO_MSG("X9: retaining RoleStub.inviteJoinRoom as server-only\\n");
        pExposed = NULL;
    }
\tif (pExposed)
\t{
\t\tif (component == CLIENT)''')
    patch(src/'lib/entitydef/entity_method_descriptions.cpp',
          '\t\tif (!insertResult.second) // method with the same name exists',
          '''        // SRC: contract.csv observer has two on_focused_by_other slots.
        // The derived AI / practice classes also redeclare cell methods.
        // Keep every index, using the last definition for named calls.
        const BW::string & x9Name = methodDescription.name();
        if (!insertResult.second && componentName.empty() && (
            (component == MethodDescription::CLIENT && x9Name == "on_focused_by_other") ||
            (component == MethodDescription::CELL && (x9Name == "onArenaRoundEnd" ||
                                                        x9Name == "onResetPractice"))))
        {
            insertResult.first->second = methodDescription.internalIndex();
            internalMethods_.push_back(methodDescription);
            if (methodDescription.isExposed())
                exposedMethods_.push_back(methodDescription.internalIndex());
            INFO_MSG("X9: retained duplicate %s.%s at %d\\n", interfaceName,
                     x9Name.c_str(), (int)methodDescription.internalIndex());
        }
        else if (!insertResult.second) // method with the same name exists''')
    patch(src/'client/entity_type.cpp',
          '\tint numClientTypes = 0;',
          '''    INFO_MSG("X9: parsed %d entity definitions\\n", numEntityTypes);
    if (getenv("WF_X9_IMPORT_REPORT")) {
        if (PyRun_SimpleString("import BWAutoImport; BWAutoImport.diagnose()") != 0)
            ERROR_MSG("X9: dependency diagnostic failed\\n");
    }
\tint numClientTypes = 0;''')
    patch(src/'client/script_bigworld.cpp',
          '#include "app.hpp"',
          '#include "app.hpp"\n#include "romp/progress.hpp"\n#include "device_app.hpp"')
    win=src/'client/x9_win.ipp'
    native=Path(__file__).with_name(win.name).read_bytes()
    if not win.exists() or win.read_bytes()!=native:win.write_bytes(native)
    patch(src/'client/script_bigworld.cpp',
          'bool BigWorldClientScript::init( DataSectionPtr engineConfig )',
          '#include "x9_win.ipp"\n\nbool BigWorldClientScript::init( DataSectionPtr engineConfig )')
    # Trace AutoConfig and every BWResource root only when explicitly enabled.
    # SRC: appmgr/app.cpp configures resources.xml before SimpleGUI::init.
    trace = '''    if (getenv("WF_X9_TRACE")) {
        INFO_MSG("X9TRACE ashes id=%s exists=%d resolved=%s roots=%d\\n",
            s_sgcMfmName.value().c_str(),
            BWResource::fileExists(s_sgcMfmName.value()),
            BWResource::resolveFilename(s_sgcMfmName.value()).c_str(),
            BWResource::getPathNum());
        for (int i = 0; i < BWResource::getPathNum(); ++i)
            INFO_MSG("X9TRACE root[%d]=%s\\n", i, BWResource::getPath(i).c_str());
    }
    effectSection() = BWResource::openSection( s_sgcMfmName );'''
    # SRC: lib/resmgr/bwresource.hpp hides resolveFilename outside EDITOR_ENABLED.
    # Upgrade previously generated traces in place, without inserting a second one.
    ashes = src/'lib/ashes/simple_gui_component.cpp'
    guarded = trace.replace('        INFO_MSG("X9TRACE ashes', '''#ifdef EDITOR_ENABLED
        const BW::string resolved = BWResource::resolveFilename(s_sgcMfmName.value());
#else
        const BW::string resolved = "<virtual resource>";
#endif
        INFO_MSG("X9TRACE ashes''').replace(
            'BWResource::resolveFilename(s_sgcMfmName.value()).c_str()', 'resolved.c_str()')
    anchor = trace if 'X9TRACE ashes' in ashes.read_text(errors='replace') else trace.splitlines()[-1]
    patch(ashes, anchor, guarded)
    patch(src/'client/script_bigworld.cpp',
          '\t// Load all the standard entity scripts',
          '''    if (!Py_InitModule("_x9win", X9Win::api)) return false;
    if (PyRun_SimpleString("import BWAutoImport; BWAutoImport.install_desktop()") != 0)
        return false;
\t// Load all the standard entity scripts''')
    # SRC: client/editor_data/rpycdata/properties.py::list_data_modules
    patch(src/'lib/pyscript/py_data_section.hpp',
          '\tPY_METHOD_DECLARE( py_createSection )',
          '\tPY_METHOD_DECLARE( py_createSection )\n\tPY_METHOD_DECLARE( py_openSection )')
    section=src/'lib/pyscript/py_data_section.cpp'
    patch(section,'\tPY_METHOD( createSection )',
          '\tPY_METHOD( createSection )\n\tPY_METHOD( openSection )')
    patch(section,'PyObject* PyDataSection::py_has_key( PyObject* args )',
          '''PyObject* PyDataSection::py_openSection( PyObject* args )
{
    const char *path = NULL;
    int create = 0;
    if (!PyArg_ParseTuple(args,"s|i",&path,&create)) return NULL;
    DataSectionPtr child = pSection_->openSection(path, create != 0);
    if (!child) Py_RETURN_NONE;
    return new PyDataSection(child);
}

PyObject* PyDataSection::py_has_key( PyObject* args )''')
    patch(src/'lib/pyscript/py_data_section.hpp',
          '\tPY_METHOD_DECLARE( py_openSection )',
          '\tPY_METHOD_DECLARE( py_openSection )\n\tPY_METHOD_DECLARE( py_openSections )')
    patch(section,'\tPY_METHOD( openSection )',
          '\tPY_METHOD( openSection )\n\tPY_METHOD( openSections )')
    patch(section,'PyObject* PyDataSection::py_openSection( PyObject* args )',
          '''PyObject* PyDataSection::py_openSections( PyObject* args )
{
    const char *path = NULL;
    if (!PyArg_ParseTuple(args,"s",&path)) return NULL;
    BW::vector<DataSectionPtr> parts;
    pSection_->openSections(path, parts);
    PyObject *result = PyList_New(parts.size());
    if (!result) return NULL;
    for (size_t i=0; i < parts.size(); ++i)
        PyList_SET_ITEM(result,i,new PyDataSection(parts[i]));
    return result;
}

PyObject* PyDataSection::py_openSection( PyObject* args )''')
    from personality import adapt_personality
    adapt_personality(src,patch)
    from bag import apply
    apply(src)
    from ui import apply as install_ui
    install_ui(src)
    # SRC: tools/worldeditor/CMakeLists.txt::worldeditor. The stock source
    # references the legacy D3DX9 effect GUID that current dxguid.lib omits.
    editor = src/'tools/worldeditor/CMakeLists.txt'
    patch(editor, 'BW_PRECOMPILED_HEADER( worldeditor pch.hpp )',
          '''BW_PRECOMPILED_HEADER( worldeditor pch.hpp )

# X9 desktop tool build uses the same D3DX9 GUID definitions as the client.
add_library(x9_dx_guids STATIC ${BW_SOURCE_DIR}/client/x9_dx_guids.cpp)
target_link_libraries(worldeditor x9_dx_guids)''')
    vec=src/'lib/entitydef/data_types'
    for name in ['x9_c2vector3.ipp','x9_varint_vector4.ipp']:
        overlay=Path(__file__).with_name(name).read_bytes()
        dest=vec/name
        if not dest.exists() or dest.read_bytes()!=overlay:
            dest.write_bytes(overlay)
    patch(vec/'vector_data_types.cpp',
          'SIMPLE_DATA_TYPE( VectorDataType< Vector4 >, VECTOR4 )',
          'SIMPLE_DATA_TYPE( VectorDataType< Vector4 >, VECTOR4 )\n#include "x9_c2vector3.ipp"')
    patch(vec/'vector_data_types.cpp',
          '#include "x9_c2vector3.ipp"',
          '#include "x9_c2vector3.ipp"\n#include "x9_varint_vector4.ipp"')
    # An opt-in, local client log for GUI builds with no attached debugger.
    patch(src/'lib/cstdmf/log_msg.cpp',
          '\tPROFILER_SCOPED( LogMsg_doWrite );',
          '''\tPROFILER_SCOPED( LogMsg_doWrite );
#if defined(_WIN32)
    static const bool x9logging = getenv("WF_X9_TRACE") != NULL;
    if (x9logging && pFormat) {
        static FILE *trace = fopen("x9-client.log", "a");
        if (trace) {
            va_list args;
            bw_va_copy(args, argPtr);
            vfprintf(trace, pFormat, args);
            va_end(args);
            fflush(trace);
        }
    }
#endif''')
    # SRC: OSE lib/moo/effect_compiler.cpp produces a BinaryBlock and the
    # matching .fxo for the active feature macros. Run without asset daemon.
    patch(src/'lib/moo/effect_helpers.cpp',
        '''\t\t\tASSET_MSG("EffectHelpers::loadEffectBinary: "''',
        '''            if (BWResource::fileExists(resourceID))
            {
                EffectCompiler compiler;
                BW::string status;
                BinaryPtr effect = compiler.compile(resourceID, &status);
                FILE *trace = fopen("x9-effects.log", "a");
                if (trace) {
                    fprintf(trace, "%s %s %s\\n", effect ? "OK" : "FAIL",
                        resourceID.c_str(), status.c_str());
                    fclose(trace);
                }
                return effect;
            }
\t\t\tASSET_MSG("EffectHelpers::loadEffectBinary: "''')
