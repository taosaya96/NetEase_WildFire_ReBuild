// SRC: research/UNPACK3/entities/defs/interfaces/icombat.def syncHaloPos,
// syncApplyStopper and their client counterparts. ENTITIES_PY/client/
// avolume/iatkvolume.py::get_volume_uuid returns (aid, sid, cur, attack_count).
// icombat.py::sync_halo_pos uses tuple(halo_uuid) as a lookup key. Do not
// pass these integers through Vector4's float32 components.
class X9VarIntVector4 : public DataType
{
    struct Value { uint64 part[4]; };
    Value default_;

    static bool scriptTuple(ScriptObject object, Value &v)
    {
        if (!ScriptSequence::check(object)) return false;
        ScriptSequence sequence(object);
        if (sequence.size() != 4) return false;
        ScriptErrorClear clear;
        for (int i = 0; i < 4; ++i) {
            ScriptObject item = sequence.getItem(i, clear);
            if (!item.exists()) return false;
#if defined(SCRIPT_PYTHON)
            // SRC: wfsrv/v2/protocol/codec.py::encode_value masks integers
            // to 64 bits. iatkvolume.py uses -1 for absent identifiers.
            if (PyInt_Check(item.get()))
                v.part[i] = static_cast<uint64>(PyInt_AS_LONG(item.get()));
            else if (PyLong_Check(item.get()))
                v.part[i] = PyLong_AsUnsignedLongLongMask(item.get());
            else
                return false;
#else
            if (!item.convertTo(v.part[i], clear)) return false;
#endif
        }
        return true;
    }

    static bool readSource(DataSource &src, Value &v)
    {
#if defined(SCRIPT_PYTHON)
        // SRC: lib/entitydef/script_data_source.cpp::read(ScriptObject&).
        // The generic unsigned reader rejects negative Python sentinels.
        if (ScriptDataSource *script = dynamic_cast<ScriptDataSource *>(&src)) {
            ScriptObject object;
            return script->read(object) && scriptTuple(object, v);
        }
#endif
        size_t count = 0;
        if (!src.beginSequence(count) || count != 4) return false;
        for (size_t i = 0; i < 4; ++i) {
            if (!src.enterItem(i)) return false;
            const bool ok = src.read(v.part[i]);
            if (!src.leaveItem() || !ok) return false;
        }
        return true;
    }

    static bool writeTuple(DataSink &sink, const Value &v)
    {
        // SRC: lib/entitydef/script_data_sink.cpp::beginTuple accepts NULL,
        // write(uint64) creates a Python long on Win32.
        if (!sink.beginTuple(NULL, 4)) return false;
        for (size_t i = 0; i < 4; ++i)
            if (!sink.enterItem(i) || !sink.write(v.part[i]) || !sink.leaveItem()) return false;
        return true;
    }

    static bool readVector(BinaryIStream &input, Value &v)
    {
        // SRC: wfsrv/v2/protocol/codec.py::_read_uleb128, limited to uint64.
        for (int i = 0; i < 4; ++i) {
            uint64 n = 0;
            for (unsigned shift = 0; shift <= 63; shift += 7) {
                uint8 b = 0;
                input >> b;
                if (input.error() || (shift == 63 && b > 1)) return false;
                n |= uint64(b & 0x7f) << shift;
                if (!(b & 0x80)) break;
            }
            v.part[i] = n;
        }
        return true;
    }

    class Element : public DataType::StreamElement
    {
    public:
        explicit Element(const DataType &t) : DataType::StreamElement(t) {}
        bool fromSourceToStream(DataSource &src, BinaryOStream &out) const override
        {
            Value v;
            if (!readSource(src, v)) return false;
            for (int i = 0; i < 4; ++i) {
                uint64 n = v.part[i];
                do {
                    const uint8 b = static_cast<uint8>(n & 0x7f);
                    n >>= 7;
                    out << static_cast<uint8>(n ? b | 0x80 : b);
                } while (n);
            }
            return true;
        }
        bool fromStreamToSink(BinaryIStream &input, DataSink &sink) const override
        {
            Value v;
            return readVector(input, v) && writeTuple(sink, v);
        }
    };

    // SRC: lib/entitydef/data_types/sequence_data_type.cpp::addToSection
    // stores one "item" child per component.
    static bool sectionValue(DataSectionPtr src, Value &v)
    {
        if (!src || src->countChildren() != 4) return false;
        for (int i = 0; i < 4; ++i) {
            DataSectionPtr child = src->openChild(i);
            if (!child) return false;
            v.part[i] = child->asUInt64();
        }
        return true;
    }
    static bool store(DataSectionPtr dst, const Value &v)
    {
        if (!dst) return false;
        dst->delChildren();
        for (int i = 0; i < 4; ++i) {
            DataSectionPtr child = dst->newSection("item");
            if (!child || !child->setUInt64(v.part[i])) return false;
        }
        return true;
    }

public:
    explicit X9VarIntVector4(MetaDataType *meta) : DataType(meta), default_() {}
    bool isSameType(ScriptObject object) override
    {
        Value v;
        return scriptTuple(object, v);
    }
    void setDefaultValue(DataSectionPtr src) override
    {
        if (!sectionValue(src, default_)) default_ = Value();
    }
    bool getDefaultValue(DataSink &sink) const override
    {
        return writeTuple(sink, default_);
    }
    bool addToSection(DataSource &src, DataSectionPtr dst) const override
    {
        Value v;
        return readSource(src, v) && store(dst, v);
    }
    bool createFromSection(DataSectionPtr src, DataSink &sink) const override
    {
        Value v;
        return sectionValue(src, v) && writeTuple(sink, v);
    }
    bool fromStreamToSection(BinaryIStream &stream, DataSectionPtr dst, bool) const override
    {
        Value v;
        return readVector(stream, v) && store(dst, v);
    }
    int streamSize() const override { return -1; }
    StreamElementPtr getStreamElement(size_t i, size_t &count, bool &, bool) const override
    {
        count = 1;
        if (i == 0) return StreamElementPtr(new Element(*this));
        return StreamElementPtr();
    }
    void addToMD5(MD5 &md5) const override
    {
        md5.append("VARINT_VECTOR4", sizeof("VARINT_VECTOR4"));
    }
};
SIMPLE_DATA_TYPE( X9VarIntVector4, VARINT_VECTOR4 )
