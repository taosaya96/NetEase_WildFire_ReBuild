// Standalone read-only Win32 probe. Output is a sequence of framed byte arrays
// for comparison by tests.py. No engine, game, network or script entry point.
#include "x9_bag.hpp"
#include <iostream>
#include <fcntl.h>
#include <io.h>

static void emit(X9Bag::U32 value) {
    std::cout.write(reinterpret_cast<const char*>(&value), sizeof value);
}

int main() {
    static_assert(sizeof(void*) == 4, "The Win32 client needs an x86 build");
    _setmode(_fileno(stdout), _O_BINARY);
    const wchar_t* root = _wgetenv(L"WF_X9_RES");
    X9Bag::Mount mount;
    if (!root || !mount.open(root)) return 2;
    emit(X9Bag::U32(mount.packages()));
    emit(X9Bag::U32(mount.entries()));
    std::string path;
    while (std::getline(std::cin, path)) {
        X9Bag::FileInfo info;
        auto type = mount.type(path, &info);
        emit(type);
        emit(X9Bag::U32(info.size));
        X9Bag::Bytes data;
        if (type == X9Bag::File && !mount.read(path, data)) {
            emit(0xffffffffu);
            continue;
        }
        emit(X9Bag::U32(data.size()));
        if (!data.empty()) std::cout.write(reinterpret_cast<const char*>(data.data()), data.size());
    }
    return std::cout.good() ? 0 : 3;
}
