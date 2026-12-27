#pragma once
// SRC: rcdata.py references in the supplied gui.bag. See ui/wap.py for
// the standalone reference implementation. No renderer or game API required.
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

namespace X9Wap {
using Bytes = std::vector<unsigned char>;
using U32 = std::uint32_t;

inline U32 half(const unsigned char* p) { return p[0] | U32(p[1]) << 8; }

// The original *.wap remains available. Texture consumers can use *.dds for
// the first frame or *.x9fN.dds for the zero-based physical frame N.
inline bool source(const std::string& path, std::string& wap, size_t& frame) {
    if (path.size() <= 8 || path.compare(0, 4, "gui/") ||
        path.compare(path.size()-4, 4, ".dds")) return false;
    size_t end = path.size() - 4;
    size_t marker = path.rfind(".x9f");
    frame = 0;
    if (marker != std::string::npos && marker > path.rfind('/')) {
        if (marker + 4 >= end || end - marker > 8) return false;
        for (size_t i = marker + 4; i < end; ++i) {
            if (path[i] < '0' || path[i] > '9') return false;
            frame = frame * 10 + (path[i] - '0');
        }
        end = marker;
    }
    if (end <= 4 || path[end-1] == '/') return false;
    wap = path.substr(0, end) + ".wap";
    return true;
}

inline bool dds(const Bytes& data, size_t index, size_t& byteCount, Bytes* output) {
    if (data.size() < 16 || data[0] != 'A' || (data[1] != 'S' && data[1] != 'P')) return false;
    const bool packed = data[1] == 'P';
    const size_t bytesPerTile = packed ? 512 : 1024;
    const size_t frames = half(data.data()+6);
    const size_t count = half(data.data()+4) * frames;
    const size_t headerSize = 4 + half(data.data()+2);
    // AP animations can carry one extra metadata byte per frame.
    if (headerSize > data.size() || (headerSize != 16 && (!packed || headerSize != 16 + frames))) return false;
    const U32 width = half(data.data()+8), height = half(data.data()+10);
    if (index >= count || count > 4096 || !width || !height || width * height > 4096u * 4096u)
        return false;
    const size_t columns = (width + 15) / 16, rows = (height + 15) / 16;
    const size_t tiles = columns * rows;
    size_t pos = headerSize, flags = 0;
    for (size_t f = 0; f < count; ++f) {
        if (tiles > data.size() - pos) return false;
        if (f == index) flags = pos;
        size_t used = 0;
        for (size_t i = 0; i < tiles; ++i) {
            unsigned value = data[pos++];
            if (value > 2) return false;
            if (value) ++used;
        }
        if (used > (data.size() - pos) / bytesPerTile) return false;
        pos += used * bytesPerTile;
    }
    if (pos != data.size()) return false;
    byteCount = 128 + width * height * 4;
    if (!output) return true;
    output->assign(byteCount, 0);
    // DDS legacy header + DDPF_RGB | DDPF_ALPHAPIXELS, D3DFMT_A8R8G8B8.
    const U32 header[32] = {
        0x20534444, 124, 0x100f, height, width, width*4, 0, 0,
        0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
        32, 0x41, 0, 32, 0x00ff0000, 0x0000ff00, 0x000000ff, 0xff000000,
        0x1000, 0, 0, 0, 0
    };
    std::memcpy(output->data(), header, sizeof header);
    pos = flags + tiles;
    for (size_t i = 0; i < tiles; ++i) {
        if (!data[flags + i]) continue; // absent tile is entirely transparent
        size_t x = (i % columns) * 16, y = (i / columns) * 16;
        size_t line = (width - x < 16 ? width - x : 16) * 4;
        for (size_t row = 0; row < 16 && y + row < height; ++row) {
            size_t dest = 128 + ((y + row) * width + x) * 4;
            if (!packed) std::memcpy(output->data() + dest, data.data() + pos + row * 64, line);
            else {
                const unsigned char* src = data.data() + pos + row * 32;
                for (size_t k = 0; k < line / 2; ++k) {
                    (*output)[dest + k*2] = (src[k] & 15) * 17;
                    (*output)[dest + k*2 + 1] = (src[k] >> 4) * 17;
                }
            }
        }
        pos += bytesPerTile; // flags 1 and 2 both store a complete tile
    }
    return true;
}
} // namespace X9Wap
