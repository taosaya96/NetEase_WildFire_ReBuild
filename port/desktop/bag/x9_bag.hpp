#pragma once
// Read-only X9 resource archive reader. No calls into the game or Python.
// SRC: viewer-webgpu/native_resources.py::Bag and resource_hash.py::path_hash.
#include <windows.h>
#include <wincrypt.h>
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <vector>
#include "x9_wap.hpp"

#pragma comment(lib, "advapi32.lib")

namespace X9Bag {
using Bytes = std::vector<unsigned char>;
using U32 = std::uint32_t;
using U64 = std::uint64_t;
static const size_t LIMIT = 64u * 1024u * 1024u;

inline U32 word(const BYTE* p) {
    U32 u;
    std::memcpy(&u, p, sizeof u);
    return u; // Win32, little endian
}

inline bool normalise(std::string& name) {
    if (name.size() > 4096 || name.find('\0') != std::string::npos ||
        name.find(':') != std::string::npos) return false;
    for (char& c : name) {
        if (c == '\\') c = '/';
        else if (c >= 'A' && c <= 'Z') c += 'a' - 'A';
    }
    if (!name.empty() && name.front() == '/') return false;
    if (!name.empty() && name.back() == '/') name.pop_back();
    const std::string bounded = "/" + name + "/";
    return bounded.find("/../") == std::string::npos &&
           bounded.find("/./") == std::string::npos &&
           (name.empty() || bounded.find("//") == std::string::npos);
}

// Input is a normalised byte path, relative to one BAG's mount point.
inline U32 resourceId(const std::string& name) {
    U32 r = 0xf4fa8928u, a = 0x37a8470eu, b = 0x7758b42bu;
    auto consume = [&](U32 v) {
        r = (r << 1) | (r >> 31);
        U32 salt = 0x267b0b11u ^ r;
        a ^= v;
        b ^= v;
        U64 p = U64(a) * (((salt + b) | 0x02040801u) & 0xbfef7fdfu);
        U64 first = U64(U32(p)) + (p >> 32) + ((p >> 32) != 0);
        p = U64(b) * (((salt + a) | 0x00804021u) & 0x7dfefbffu);
        U32 high = U32(p >> 32);
        U64 second = U64(U32(p)) + U32(high * 2u) + (high >> 31);
        a = U32(first + (first >> 32));
        b = U32(second + 2 * (second >> 32));
    };
    for (size_t i = 0; i < name.size(); i += 4) {
        U32 v = 0;
        for (size_t j = 0; j < 4 && i + j < name.size(); ++j) {
            unsigned char c = name[i+j] == '/' ? '\\' : name[i+j];
            v |= U32(c) << (j * 8);
        }
        consume(v);
    }
    consume(0x9be74448u);
    consume(0x66f42c48u);
    return a ^ b;
}

// SRC: entities.csv and way/nav use Windows CP936 for some path keys.
// Reject invalid UTF-8 and lossy conversions instead of substituting '?'.
inline bool gbkId(const std::string& name, U32& key) {
    if (std::all_of(name.begin(), name.end(), [](unsigned char c) { return c < 128; }))
        return false;
    std::wstring wide(name.size(), 0);
    int n = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, name.data(),
                                int(name.size()), &wide[0], int(wide.size()));
    if (!n) return false;
    std::string bytes(n * 2, 0);
    BOOL replaced = FALSE;
    int length = WideCharToMultiByte(936, WC_NO_BEST_FIT_CHARS, wide.data(), n,
                                     &bytes[0], int(bytes.size()), nullptr, &replaced);
    if (!length || replaced) return false;
    bytes.resize(length);
    key = resourceId(bytes);
    return true;
}

// X9's ZZZZ records use classic LZO1X streams. Bounded format implementation
// following https://docs.kernel.org/staging/lzo.html (no LZO-RLE extension).
inline bool decompress(const BYTE* src, size_t bytes, Bytes& output) {
    size_t i = 0, written = 0, state = 0;
    auto copyLiterals = [&](size_t count) {
        if (count > bytes - i || count > output.size() - written) return false;
        if (count) std::memcpy(output.data() + written, src + i, count);
        i += count;
        written += count;
        state = count;
        return true;
    };
    auto length = [&](size_t& count, unsigned opcode, unsigned mask, unsigned base) {
        count = base + (opcode & mask);
        if (count != base) return true;
        count += mask;
        while (i < bytes && count <= LIMIT) {
            unsigned next = src[i++];
            count += next ? next : 255;
            if (next) return true;
        }
        return false;
    };
    if (bytes < 3 || output.empty() || output.size() > LIMIT) return false;
    if (src[0] > 17 && !copyLiterals(src[i++] - 17)) return false;
    while (i < bytes) {
        unsigned op = src[i++];
        size_t count, distance, trailing;
        if (op < 16 && state == 0) {
            if (!length(count, op, 15, 3) || !copyLiterals(count)) return false;
            continue;
        }
        if (op < 16 || op >= 64) {
            if (i == bytes) return false;
            trailing = op & 3;
            if (op < 16) {
                distance = 4 * src[i++] + (op >> 2) + (state < 4 ? 1 : 2049);
                count = state < 4 ? 2 : 3;
            } else {
                distance = 8 * src[i++] + ((op >> 2) & 7) + 1;
                count = (op >> 5) + 1;
            }
        } else {
            if (!length(count, op, op < 32 ? 7 : 31, 2) || bytes - i < 2) return false;
            unsigned pair = src[i] | unsigned(src[i+1]) << 8;
            i += 2;
            trailing = pair & 3;
            distance = (pair >> 2) + (op < 32 ? 16384 + ((op & 8) << 11) : 1);
            if (op < 32 && distance == 16384)
                return op == 17 && pair == 0 && i == bytes && written == output.size();
        }
        if (distance > written || count > output.size() - written) return false;
        // Matches can overlap, including a run encoded as distance 1.
        for (size_t j = 0; j < count; ++j, ++written)
            output[written] = output[written - distance];
        if (!copyLiterals(trailing)) return false;
    }
    return false; // no end marker
}

// Preserve the stored-payload checksum used by the reference reader.
inline bool checksum(const BYTE* data, DWORD bytes, const BYTE* header, U32 offset) {
    HCRYPTPROV provider = 0;
    HCRYPTHASH hash = 0;
    BYTE digest[16];
    DWORD length = sizeof digest;
    if (!CryptAcquireContextW(&provider, nullptr, nullptr, PROV_RSA_FULL, CRYPT_VERIFYCONTEXT))
        return false;
    bool ok = CryptCreateHash(provider, CALG_MD5, 0, 0, &hash)
        && CryptHashData(hash, data, bytes, 0)
        && CryptGetHashParam(hash, HP_HASHVAL, digest, &length, 0) && length == sizeof digest;
    for (size_t i = 0; ok && i < 16; i += 4)
        ok = word(digest+i) == (word(header+i) ^ offset ^ 0x00ae457cu);
    if (hash) CryptDestroyHash(hash);
    CryptReleaseContext(provider, 0);
    return ok;
}

class Handle {
    HANDLE fd_;
public:
    explicit Handle(const std::wstring& path) :
        fd_(CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING,
                        FILE_FLAG_RANDOM_ACCESS | FILE_FLAG_OPEN_REPARSE_POINT, nullptr)) {}
    ~Handle() { if (fd_ != INVALID_HANDLE_VALUE) CloseHandle(fd_); }
    Handle(const Handle&) = delete;
    Handle& operator=(const Handle&) = delete;
    bool info(BY_HANDLE_FILE_INFORMATION& meta) const {
        return fd_ != INVALID_HANDLE_VALUE && GetFileInformationByHandle(fd_, &meta)
               && !(meta.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT));
    }
    bool read(U32 offset, BYTE* to, DWORD length) const {
        LARGE_INTEGER pos;
        pos.QuadPart = offset;
        DWORD received = 0;
        return fd_ != INVALID_HANDLE_VALUE && SetFilePointerEx(fd_, pos, nullptr, FILE_BEGIN)
            && ReadFile(fd_, to, length, &received, nullptr) && received == length;
    }
};

struct Record { U32 key, offset, size; };
struct FileInfo { U64 size = 0, modified = 0; };

class Archive {
    std::wstring file_;
    std::vector<Record> records_;
    U32 table_ = 0;
    U64 modified_ = 0;
public:
    bool open(const std::wstring& file) {
        Handle input(file);
        BY_HANDLE_FILE_INFORMATION meta;
        BYTE header[12];
        if (!input.info(meta) || !input.read(0, header, sizeof header)
            || std::memcmp(header, "2gab", 4)) return false;
        U64 length = U64(meta.nFileSizeHigh) << 32 | meta.nFileSizeLow;
        U32 count = word(header + 4) ^ 0x27252421u;
        U32 table = word(header + 8) ^ 0x3b343432u;
        if (!count || count > 1000000 || table < 12 || U64(table) + 12 * count > length)
            return false;
        Bytes index(count * 12);
        if (!input.read(table, index.data(), count * 12)) return false;
        std::vector<Record> parsed;
        parsed.reserve(count);
        for (U32 pos = 0; pos < index.size(); pos += 12) {
            const BYTE* p = index.data() + pos;
            U32 at = table + pos;
            Record record = {word(p) ^ at ^ 0x5953565du, word(p+4) ^ at ^ 0x6663696eu,
                             word(p+8) ^ at ^ 0x7b7d757du};
            if (record.offset < 12 || record.size < 24 || U64(record.offset) + record.size > table)
                return false;
            parsed.push_back(record);
        }
        std::sort(parsed.begin(), parsed.end(),
                  [](const Record& a, const Record& b){ return a.key < b.key; });
        for (size_t i = 1; i < parsed.size(); ++i)
            if (parsed[i-1].key == parsed[i].key) return false;
        modified_ = U64(meta.ftLastWriteTime.dwHighDateTime) << 32 | meta.ftLastWriteTime.dwLowDateTime;
        file_ = file;
        records_.swap(parsed);
        table_ = table;
        return true;
    }
    size_t count() const { return records_.size(); }
    const Record* find(U32 key) const {
        auto it = std::lower_bound(records_.begin(), records_.end(), key,
            [](const Record& entry, U32 id){ return entry.key < id; });
        return it == records_.end() || it->key != key ? nullptr : &*it;
    }
    // Separate handles mean parallel workers never race on a shared seek position.
    bool load(const Record& entry, FileInfo* info, Bytes* output) const {
        if (entry.size > LIMIT) return false;
        if (!info && !output) return true;
        Handle input(file_);
        Bytes buffer(output ? entry.size : (std::min)(entry.size, U32(32)));
        if (!input.read(entry.offset, buffer.data(), DWORD(buffer.size()))) return false;
        const BYTE* data = buffer.data() + 24;
        U32 size = entry.size - 24;
        U32 declared = word(buffer.data()+20) ^ entry.offset ^ 0x91bfbffeu;
        if (declared < entry.size || U64(entry.offset) + declared > table_) return false;
        bool compressed = size >= 4 && std::memcmp(data, "ZZZZ", 4) == 0;
        if (compressed && size < 8) return false;
        U32 unpacked = compressed ? word(data+4) : size;
        if (compressed && (!unpacked || unpacked > LIMIT)) return false;
        if (output) {
            if (!checksum(data, size, buffer.data(), entry.offset)) return false;
            if (compressed) {
                Bytes decoded(unpacked);
                if (!decompress(data+8, size-8, decoded)) return false;
                output->swap(decoded);
            } else {
                output->assign(data, data + size);
            }
        }
        if (info) { info->size = unpacked; info->modified = modified_; }
        return true;
    }
};

enum Kind { Missing, Directory, File };

class Mount {
    using DirectoryMap = std::map<std::string, std::set<std::string>>;
    DirectoryMap directories_;
    std::map<std::string, Archive> archives_;
    size_t entries_ = 0;

    void remember(const std::string& name, bool directory) {
        std::string parent;
        size_t start = 0;
        while (true) {
            size_t split = name.find('/', start);
            directories_[parent].insert(name.substr(start, split - start));
            if (split == std::string::npos) break;
            parent = name.substr(0, split);
            start = split + 1;
        }
        if (directory) directories_[name];
    }
    bool collect(const std::wstring& folder, const std::string& prefix, int depth) {
        WIN32_FIND_DATAW item;
        HANDLE search = FindFirstFileW((folder + L"\\*").c_str(), &item);
        if (search == INVALID_HANDLE_VALUE) return GetLastError() == ERROR_FILE_NOT_FOUND;
        bool ok = true;
        do {
            if (item.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) continue;
            std::wstring leaf(item.cFileName);
            if (leaf == L"." || leaf == L"..") continue;
            const bool dir = (item.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0;
            if (!dir && (leaf.size() <= 4 || _wcsicmp(leaf.c_str()+leaf.size()-4, L".bag"))) continue;
            char encoded[1024];
            if (!WideCharToMultiByte(CP_UTF8, 0, leaf.c_str(), -1, encoded, sizeof encoded, nullptr, nullptr)) {
                ok = false;
                break;
            }
            std::string name = prefix + encoded;
            if (!normalise(name)) { ok = false; break; }
            if (dir) {
                if (depth < 4 && !collect(folder + L"\\" + leaf, name + "/", depth + 1)) {
                    ok = false;
                    break;
                }
            } else {
                name.resize(name.size() - 4);
                if (archives_.count(name) || !archives_[name].open(folder + L"\\" + leaf)) {
                    ok = false;
                    break;
                }
                entries_ += archives_[name].count();
                remember(name, true);
            }
        } while (FindNextFileW(search, &item));
        ok = ok && GetLastError() == ERROR_NO_MORE_FILES;
        FindClose(search);
        return ok;
    }
    // SRC: lib/entitydef/constants.hpp and client/app.cpp. Loose stock paths
    // retain precedence. Never substitute a client .o for a .py or a .pyc.
    static std::string physical(const std::string& name) {
        if (name == "resources.xml") return "system/resources.xml";
        if (name == "scripts") return "entities";
        if (name == "scripts/entity_defs" || name.compare(0, 20, "scripts/entity_defs/") == 0)
            return "entities/defs" + name.substr(19);
        if (name.compare(0, 8, "scripts/") == 0) return "entities" + name.substr(7);
        return name;
    }
    bool lookup(const std::string& name, FileInfo* info, Bytes* output) const {
        for (size_t end = name.rfind('/'); end != std::string::npos && end != 0;
             end = name.rfind('/', end-1)) {
            auto bag = archives_.find(name.substr(0, end));
            if (bag == archives_.end()) continue;
            const std::string relative = name.substr(end + 1);
            const Record* found = bag->second.find(resourceId(relative));
            U32 gbk;
            if (gbkId(relative, gbk)) {
                const Record* alternate = bag->second.find(gbk);
                if (found && alternate && found != alternate) return false;
                if (alternate) found = alternate;
            }
            if (found) return bag->second.load(*found, info, output);
        }
        return false;
    }
    bool texture(const std::string& name, FileInfo* info, Bytes* output) const {
        std::string source;
        size_t index, size;
        Bytes input;
        if (!X9Wap::source(name, source, index) || !lookup(source, info, &input) ||
            !X9Wap::dds(input, index, size, output)) return false;
        if (info) info->size = size;
        return true;
    }
public:
    bool open(const std::wstring& folder) {
        archives_.clear();
        directories_.clear();
        entries_ = 0;
        if (folder.empty() || !collect(folder, "", 0) || archives_.empty()) return false;
        for (const char* alias : {"resources.xml", "scripts/entities.xml", "scripts/entity_defs/alias.xml"})
            if (lookup(physical(alias), nullptr, nullptr)) remember(alias, false);
        return true;
    }
    size_t entries() const { return entries_; }
    size_t packages() const { return archives_.size(); }
    // Optional trusted names (from manifests or confirmed scene references)
    // make enumeration possible without decoding opaque directory payloads.
    size_t addKnownFiles(const std::wstring& file) {
        Handle input(file);
        BY_HANDLE_FILE_INFORMATION meta;
        if (!input.info(meta) || meta.nFileSizeHigh || !meta.nFileSizeLow ||
            meta.nFileSizeLow > 16u * 1024u * 1024u) return 0;
        std::string paths(meta.nFileSizeLow, '\0');
        if (!input.read(0, reinterpret_cast<BYTE*>(&paths[0]), meta.nFileSizeLow)) return 0;
        size_t accepted = 0;
        size_t pos = paths.compare(0, 3, "\xef\xbb\xbf") == 0 ? 3 : 0;
        while (pos < paths.size()) {
            size_t end = paths.find('\n', pos);
            if (end == std::string::npos) end = paths.size();
            auto name = paths.substr(pos, end - pos);
            pos = end + 1;
            if (!name.empty() && name.back() == '\r') name.pop_back();
            if (!normalise(name) || name.empty() || name.find("/__d__") != std::string::npos ||
                !lookup(physical(name), nullptr, nullptr)) continue;
            remember(name, false);
            if (name.compare(0, 14, "entities/defs/") == 0)
                remember("scripts/entity_defs/" + name.substr(14), false);
            else if (name.compare(0, 9, "entities/") == 0)
                remember("scripts/" + name.substr(9), false);
            ++accepted;
        }
        return accepted;
    }
    Kind type(std::string name, FileInfo* info = nullptr) const {
        if (info) *info = FileInfo();
        if (!normalise(name)) return Missing;
        auto path = physical(name);
        if (directories_.count(name) || directories_.count(path)) return Directory;
        if (lookup(path, info, nullptr) || texture(path, info, nullptr)) return File;
        // Presence of the BAG directory record is sufficient for DirSection.
        if (lookup(path + "/__d__", nullptr, nullptr)) return Directory;
        return Missing;
    }
    bool read(std::string name, Bytes& output) const {
        output.clear();
        if (!normalise(name)) return false;
        auto path = physical(name);
        return lookup(path, nullptr, &output) || texture(path, nullptr, &output);
    }
    const std::set<std::string>* list(std::string name) const {
        if (!normalise(name)) return nullptr;
        auto found = directories_.find(name);
        return found == directories_.end() ? nullptr : &found->second;
    }
};
} // namespace X9Bag
