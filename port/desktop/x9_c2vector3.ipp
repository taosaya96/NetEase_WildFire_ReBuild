// SRC: research/UNPACK3/entities/defs/alias.xml (RPC_POSITION_ARG /
// RPC_DIRECTION_ARG), wfsrv/v2/protocol/codec.py C2VECTOR3_MODE "i16x3".
// This implements the local codec, not a claim of original X9 wire parity.
class X9C2Vector3 : public VectorDataType<Vector3>
{
    static bool readTriple(BinaryIStream &input, Vector3 &out)
    {
        int16 x=0, y=0, z=0;
        input >> x >> y >> z;
        if (input.error()) return false;
        out.set(float(x), float(y), float(z));
        return true;
    }

    class Element : public DataType::StreamElement
    {
    public:
        explicit Element(const DataType &t) : DataType::StreamElement(t) {}
        bool fromSourceToStream(DataSource &source, BinaryOStream &out) const override
        {
            // SRC: lib/entitydef/script_data_source.cpp::getFromObject(Vector3)
            // narrows tuple coordinates to float. Read the original doubles
            // before quantising, including doubles just above/below half units.
            double v[3];
            size_t count = 0;
            if (source.beginSequence(count)) {
                if (count != 3) return false;
                for (size_t i = 0; i < 3; ++i) {
                    if (!source.enterItem(i)) return false;
                    const bool ok = source.read(v[i]);
                    if (!source.leaveItem() || !ok) return false;
                }
            } else {
                Vector3 value;
                if (!source.read(value)) return false;
                for (int i = 0; i < 3; ++i) v[i] = value[i];
            }
            int16 packed[3];
            for (int i=0; i<3; ++i) {
                // Match round(float) in Python 3 regardless of the x86 FPU
                // rounding mode. -32768.5 rounds to -32768, +32767.5 overflows.
                if (!(v[i] >= -32768.5 && v[i] < 32767.5)) return false;
                int lower = static_cast<int>(v[i]);
                if (v[i] < lower) --lower;
                const double middle = lower + 0.5;
                if (v[i] > middle || (v[i] == middle && (lower & 1))) ++lower;
                packed[i] = static_cast<int16>(lower);
            }
            out << packed[0] << packed[1] << packed[2];
            return true;
        }
        bool fromStreamToSink(BinaryIStream &input, DataSink &sink) const override
        {
            Vector3 value;
            return readTriple(input, value) && sink.write(value);
        }
    };

public:
    explicit X9C2Vector3(MetaDataType *meta) : VectorDataType<Vector3>(meta) {}
    int streamSize() const override { return 6; }
    StreamElementPtr getStreamElement(size_t i, size_t &count, bool &, bool) const override
    {
        count = 1;
        if (i == 0) return StreamElementPtr(new Element(*this));
        return StreamElementPtr();
    }
    bool fromStreamToSection(BinaryIStream &stream, DataSectionPtr dst, bool) const override
    {
        Vector3 value;
        if (!readTriple(stream, value)) return false;
        dst->setVector3(value);
        return true;
    }
    void addToMD5(MD5 &md5) const override
    {
        md5.append("C2VECTOR3", sizeof("C2VECTOR3"));
    }
};
SIMPLE_DATA_TYPE( X9C2Vector3, C2VECTOR3 )
