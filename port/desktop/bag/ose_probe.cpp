// Console-only OSE integration check. No client, renderer, scripting or networking.
#include "pch.hpp"
#include "bwresource.hpp"
#include "multi_file_system.hpp"
#include "file_streamer.hpp"
#include "cstdmf/log_msg.hpp"
#include <d3dx9.h>
#include <cstdio>
#include <cstring>

using namespace BW;

#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, \
    "OSE check failed on line %d: %s\n", __LINE__, #expr); return false; } } while (0)

static bool countTrees(MultiFileSystem* fs, const BW::string& folder, size_t& count)
{
    IFileSystem::Directory contents;
    CHECK(fs->readDirectory(contents, folder));
    for (const auto& item : contents)
    {
        const BW::string path = folder + "/" + item;
        if (fs->getFileType(path) == IFileSystem::FT_DIRECTORY)
        {
            CHECK(countTrees(fs, path, count));
        }
        else if (item.size() > 5 && item.substr(item.size() - 5) == ".tree")
        {
            BinaryPtr data = fs->readFile(path);
            CHECK(data && data->len() > 0);
            ++count;
        }
    }
    return true;
}

static bool checkListing()
{
    MultiFileSystem* fs = BWResource::instance().fileSystem();
    for (const char* prefix : {"entities/", "scripts/"})
    {
        const BW::string common = BW::string(prefix) + "common/";
        IFileSystem::Directory constants, spheres;
        CHECK(fs->readDirectory(constants, common + "consts"));
        CHECK(fs->readDirectory(spheres, common + "cdata/spheres"));
        size_t count = 0;
        CHECK(countTrees(fs, common + "common_data/behaviors", count));
        std::printf("%s -> %u consts, %u spheres, %u trees\n", prefix,
                    unsigned(constants.size()), unsigned(spheres.size()), unsigned(count));
        CHECK(constants.size() == 70 && spheres.size() == 69 && count == 1252);
        CHECK(!fs->readFile(common + "consts/x9_fake.o"));
    }
    return true;
}

static bool checkOverlay()
{
    MultiFileSystem* fs = BWResource::instance().fileSystem();
    BinaryPtr data = fs->readFile("resources.xml");
    CHECK(data && data->len() == 5 && !std::memcmp(data->cdata(), "loose", 5));
    CHECK(fs->readFile("scripts/entities.xml"));
    std::printf("loose-file precedence and BAG fallback passed\n");
    return true;
}

static bool checkResources()
{
    MultiFileSystem* fs = BWResource::instance().fileSystem();
    CHECK(fs);
    IFileSystem::FileInfo info = {};
    CHECK(fs->getFileType("scripts/entity_defs") == IFileSystem::FT_DIRECTORY);
    CHECK(fs->getFileTypeEx("scripts/entities.xml", &info) == IFileSystem::FT_FILE);
    BinaryPtr raw = fs->readFile("scripts/entities.xml");
    CHECK(raw && raw->len() > 16 && size_t(raw->len()) == info.size);
    FileStreamerPtr stream = fs->streamFile("scripts/entities.xml");
    CHECK(stream);
    char buffer[16];
    CHECK(stream->read(sizeof buffer, buffer) == sizeof buffer);
    CHECK(!std::memcmp(buffer, raw->cdata(), sizeof buffer));
    CHECK(stream->skip(-5) && stream->getOffset() == sizeof buffer - 5);
    CHECK(!stream->skip(-16) && !stream->setOffset(raw->len() + 1));
    CHECK(stream->setOffset(raw->len() - 1) && stream->read(sizeof buffer, buffer) == 1);
    CHECK(stream->read(sizeof buffer, buffer) == 0);
    void* block = stream->memoryMap(2, 6, false);
    CHECK(block && !std::memcmp(block, raw->cdata() + 2, 6));
    stream->memoryUnmap(block);
    CHECK(!stream->memoryMap(0, 6, true));
    CHECK(!stream->memoryMap(raw->len() - 1, 2, false));
    FileSystemPtr clone = fs->clone();
    CHECK(clone && clone->getFileType("scripts/entities.xml") == IFileSystem::FT_FILE);
    CHECK(!clone->readFile("scripts/client/tw2.py"));
    const char* image = "gui/gamma/system/logon/new2/btn_yes.x9f2.dds";
    CHECK(fs->getFileTypeEx(image, &info) == IFileSystem::FT_FILE);
    BinaryPtr dds = fs->readFile(image);
    CHECK(dds && size_t(dds->len()) == info.size);
    D3DXIMAGE_INFO imageInfo = {};
    CHECK(SUCCEEDED(D3DXGetImageInfoFromFileInMemory(dds->cdata(), dds->len(), &imageInfo)));
    CHECK(imageInfo.Width == 152 && imageInfo.Height == 66);
    CHECK(imageInfo.Format == D3DFMT_A8R8G8B8 && imageInfo.ImageFileFormat == D3DXIFF_DDS);
    CHECK(!fs->readFile("gui/gamma/system/logon/new2/btn_yes.x9f4.dds"));
    std::printf("OSE + D3DX9 recognised login button frame 2: 152x66 A8R8G8B8 DDS\n");
    const char* paths[] = {"resources.xml", "scripts/entities.xml", "scripts/entity_defs/alias.xml",
                           "char/hero/0003/body/0003_body_001.model"};
    for (const char* path : paths)
    {
        DataSectionPtr section = BWResource::openSection(path);
        std::printf("%s -> %d children\n", path, section ? section->countChildren() : -1);
        CHECK(section && section->countChildren() > 0);
    }
    return true;
}

int main(int argc, char** argv)
{
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    std::setvbuf(stdout, NULL, _IONBF, 0);
    BWResource resource;
    BW::vector<BW::string> paths;
    bool overlay = argc == 2 && !std::strcmp(argv[1], "--overlay");
    paths.push_back(overlay ? "overlay-res" : "empty-res");
    const bool ok = BWResource::init(paths) && (overlay ? checkOverlay() :
        (checkResources() && (!_wgetenv(L"WF_X9_PATHS") || checkListing())));
    BWResource::fini();
    LogMsg::fini();
    return ok ? 0 : 1;
}
