#pragma once
// SRC: BigWorld OSE 14.4.1 lib/resmgr/{file_system,file_streamer}.hpp,
// dir_section.cpp::findChild and bwresource.cpp::postAddPaths.
#include "file_system.hpp"
#include "file_streamer.hpp"
#include "x9_bag.hpp"

BW_BEGIN_NAMESPACE

class X9BagStream final : public IFileStreamer {
    BinaryPtr data_;
    size_t cursor_;
public:
    explicit X9BagStream(BinaryPtr data) : data_(data), cursor_(0) {}
    size_t read(size_t count, void* target) override {
        count = (std::min)(count, size_t(data_->len()) - cursor_);
        if (count) std::memcpy(target, data_->cdata() + cursor_, count);
        cursor_ += count;
        return count;
    }
    bool skip(int delta) override {
        int64 result = int64(cursor_) + delta;
        return result >= 0 && result <= data_->len() && setOffset(size_t(result));
    }
    bool setOffset(size_t offset) override {
        if (offset > size_t(data_->len())) return false;
        cursor_ = offset;
        return true;
    }
    size_t getOffset() const override { return cursor_; }
    void* memoryMap(size_t offset, size_t length, bool writable) override {
        if (writable || offset >= size_t(data_->len()) || length > size_t(data_->len()) - offset)
            return nullptr;
        return data_->cdata() + offset;
    }
    void memoryUnmap(void*) override {}
};

class X9BagFileSystem final : public IFileSystem {
    std::shared_ptr<const X9Bag::Mount> files_;
    explicit X9BagFileSystem(std::shared_ptr<const X9Bag::Mount> files) : files_(files) {}
    static std::string name(const BW::StringRef& path) {
        return path.empty() ? std::string() : std::string(path.data(), path.size());
    }
public:
    static FileSystemPtr create(const wchar_t* folder) {
        auto files = std::make_shared<X9Bag::Mount>();
        if (!files->open(folder)) return NULL;
        const wchar_t* manifest = _wgetenv(L"WF_X9_PATHS");
        if (manifest && *manifest && !files->addKnownFiles(manifest))
            WARNING_MSG("X9: WF_X9_PATHS contains no matched names. Directory listings are limited.\n");
        return new X9BagFileSystem(files);
    }
    FileSystemPtr clone() override { return new X9BagFileSystem(files_); }
    FileType getFileType(const BW::StringRef& path, FileInfo* info = NULL) override {
        X9Bag::FileInfo meta;
        X9Bag::Kind kind = files_->type(name(path), info ? &meta : nullptr);
        if (kind == X9Bag::Missing) return FT_NOT_FOUND;
        if (getenv("WF_X9_INVENTORY") && kind == X9Bag::File)
            INFO_MSG("X9IMPORT %s\n", name(path).c_str());
        if (info) {
            info->size = meta.size;
            info->modified = info->created = info->accessed = meta.modified;
        }
        return kind == X9Bag::Directory ? FT_DIRECTORY : FT_FILE;
    }
    BW::string eventTimeToString(uint64) override { return BW::string(); }
    bool readDirectory(Directory& dir, const BW::StringRef& path) override {
        const auto* children = files_->list(name(path));
        if (!children) return false;
        for (const auto& child : *children) {
            BW::string entry(child.data(), child.size());
            if (std::find(dir.begin(), dir.end(), entry) == dir.end()) dir.push_back(entry);
        }
        return true;
    }
    BinaryPtr readFile(const BW::StringRef& path) override {
        X9Bag::Bytes bytes;
        if (!files_->read(name(path), bytes)) return NULL;
        if (getenv("WF_X9_INVENTORY"))
            INFO_MSG("X9IMPORT %s\n", name(path).c_str());
        return new BinaryBlock(bytes.data(), bytes.size(), "BinaryBlock/X9Bag");
    }
    BinaryPtr readFile(const BW::StringRef& path, uint index) override {
        auto folder = name(path);
        const auto* children = files_->list(folder);
        if (!children || index >= children->size()) return NULL;
        auto child = children->begin();
        std::advance(child, index);
        if (!folder.empty() && folder.back() != '/') folder += '/';
        folder += *child;
        return readFile(BW::StringRef(folder.c_str(), folder.size()));
    }
    FileStreamerPtr streamFile(const BW::StringRef& path) override {
        BinaryPtr file = readFile(path);
        if (!file) return NULL;
        return new X9BagStream(file);
    }
    // No bare filesystem or record offsets: a payload can be compressed.
    BW::string getAbsolutePath(const BW::StringRef&) const override { return BW::string(); }
    bool locateFileData(const BW::StringRef&, FileDataLocation*) override { return false; }
    bool makeDirectory(const BW::StringRef&) override { return false; }
    bool writeFile(const BW::StringRef&, BinaryPtr, bool) override { return false; }
    bool writeFileIfExists(const BW::StringRef&, BinaryPtr, bool) override { return false; }
    bool moveFileOrDirectory(const BW::StringRef&, const BW::StringRef&) override { return false; }
    bool copyFileOrDirectory(const BW::StringRef&, const BW::StringRef&) override { return false; }
    bool eraseFileOrDirectory(const BW::StringRef&) override { return false; }
    void enableModificationMonitor(bool) override {}
    void flushModificationMonitor(const ModificationListeners&) override {}
    bool hasPendingModification(const BW::string&) override { return false; }
};

BW_END_NAMESPACE
