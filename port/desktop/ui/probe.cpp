// No game, no network, no visible window, no Present. Render to a private
// backbuffer and verify the result by GetRenderTargetData.
#include "x9_commands.hpp"
#include "x9_preview.hpp"
#include "x9_bag.hpp"
#include <cstdio>

#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, \
    "UI check failed at %d: %s\n", __LINE__, #expr); return false; } } while (0)
#define OK(expr) do { HRESULT status = (expr); if (FAILED(status)) { std::fprintf(stderr, \
    "D3D9 failure 0x%08lx at %d: %s\n", status, __LINE__, #expr); return false; } } while (0)

using namespace X9UI;
static const int width = 320, height = 152;

static bool pythonInput(Commands& frame) {
    // Static commands only. No project Python code or user imports.
    Py_NoSiteFlag = Py_IgnoreEnvironmentFlag = Py_DontWriteBytecodeFlag = 1;
    Py_InitializeEx(0);
    CHECK(Py_IsInitialized());
    PyObject* rows = Py_BuildValue("[(ssiiiiI)(ssiiiiI)(ssiiiiI)(ssiiiiI)(suiiiiIuii)"
        "(siiii)(siiiiI)(siiiiI)(siiii)(siiiiI)(s)(siiiiI)(ssiiiiIii)(ssiiiiIii)]",
        "image", "gui/white.dds", 1, 2, 64, 64, 0xffff0000u,
        "image", "gui/white.dds", 10, 12, 24, 24, 0x800000ffu,
        "image", "gamma/system/logon/new2/btn_yes.wap", 80, 0, 0, 0, 0xffffffffu,
        "image", "gui/gamma/system/logon/new2/btn_yes.x9f2.dds", 80, 70, 0, 0, 0xffffffffu,
        "text", L"\x9ed1\x4f53 X9", 2, 88, 74, 44, 0xffffffffu, L"SimHei", 16, 400,
        "clip", 240, 30, 10, 24,
        "rect", 234, 27, 24, 32, 0xff00c000u,
        "rect", 242, 40, 4, 4, 0x800000ffu,
        "clip", 999, 0, 2, 2,
        "rect", 0, 0, 300, 100, 0xffff00ffu,
        "clip",
        "rect", 254, 31, 2, 2, 0xff112233u,
        "image", "gui/stripe.dds", 270, 80, 16, 8, 0xffffffffu, 90, 0,
        "image", "gui/stripe.dds", 290, 90, 16, 16, 0xffffffffu, 0, 2);
    CHECK(rows && parse(rows, frame));
    Py_DECREF(rows);
    CHECK(frame.size() == 14 && frame[0].colour == 0xffff0000u &&
          frame[2].path == "gui/gamma/system/logon/new2/btn_yes.dds" &&
          frame[4].message == L"\x9ed1\x4f53 X9");
    for (const char* bad : {"C:/local.dds", "gui/../local.dds", "//share/file.dds", "gui/tw2.py"}) {
        rows = Py_BuildValue("[(ssiiiii)]", "image", bad, 0, 0, 0, 0, -1);
        CHECK(rows && !parse(rows, frame) && PyErr_Occurred());
        PyErr_Clear();
        Py_DECREF(rows);
        CHECK(frame.size() == 14);
    }
    rows = Py_BuildValue("[(siiii)]", "clip", 0, 0, -1, 5);
    CHECK(rows && !parse(rows, frame) && PyErr_Occurred());
    Py_DECREF(rows);
    PyErr_Clear();
    CHECK(frame.size() == 14);
    rows = Py_BuildValue("[(ssiiiiIii)]", "image", "gui/stripe.dds", 0,0,0,0,0xffffffffu,90,4);
    CHECK(rows && !parse(rows, frame) && PyErr_Occurred());
    Py_DECREF(rows);
    PyErr_Clear();
    CHECK(frame.size() == 14);
    Py_Finalize();
    std::puts("Python 2.7 tuples copied without live Python references; invalid local paths rejected.");
    return true;
}

class ProbeSource : public Source {
public:
    X9Bag::Mount files;
    int reads = 0;
    bool read(const std::string& path, Bytes& bytes) override {
        ++reads;
        if (path != "gui/white.dds" && path != "gui/stripe.dds") return files.read(path, bytes);
        Bytes tile = {'A','S',12,0,1,0,1,0,16,0,16,0,0,0,0,0,2};
        tile.resize(17+1024, 255);
        if (path == "gui/stripe.dds") {
            for (size_t i = 0; i < 256; ++i) {
                tile[17 + i*4 + 1] = 0;
                tile[17 + i*4 + (i < 128 ? 0 : 2)] = 0;
            }
        }
        size_t size;
        return X9Wap::dds(tile, 0, size, &bytes);
    }
};

struct NestedScene {
    IDirect3DDevice9* device;
    int count = 0;
    HRESULT beginScene() { return count++ ? D3D_OK : device->BeginScene(); }
    HRESULT endScene() { return --count ? D3D_OK : device->EndScene(); }
};

static bool layoutPreview(IDirect3DDevice9* device, ProbeSource& source, const Commands& frame,
                          const wchar_t* target, bool nested) {
    const int reads = source.reads;
    Resource<IDirect3DSurface9> before, depth, after, depthAfter, snapshot;
    OK(device->GetRenderTarget(0, &before.ptr));
    OK(device->CreateDepthStencilSurface(width, height, D3DFMT_D16, D3DMULTISAMPLE_NONE,
        0, TRUE, &depth.ptr, nullptr));
    OK(device->SetDepthStencilSurface(depth.ptr));
    OK(device->SetRenderState(D3DRS_SCISSORTESTENABLE, FALSE));
    OK(device->Clear(0, nullptr, D3DCLEAR_TARGET, 0xff123456, 1, 0));
    D3DVIEWPORT9 old = {2, 3, width - 2, height - 3, 0.f, 1.f}, current = {};
    OK(device->SetViewport(&old));
    NestedScene scene = {device};
    if (nested) OK(scene.beginScene());
    Preview result = preview(device, scene, source, frame, target);
    std::printf("preview: %s %ux%u saved=%d nested=%d images=%u text=%u\n",
        result.status, result.width, result.height, int(result.saved), int(nested),
        result.stats.images, result.stats.text);
    CHECK(result.saved && result.stats.images == 6 && result.stats.text == 1 && result.stats.rects == 3 &&
          result.width == old.Width && result.height == old.Height);
    CHECK(scene.count == int(nested));
    if (nested) OK(scene.endScene());
    OK(device->GetRenderTarget(0, &after.ptr));
    OK(device->GetDepthStencilSurface(&depthAfter.ptr));
    OK(device->GetViewport(&current));
    CHECK(before.ptr == after.ptr && depth.ptr == depthAfter.ptr);
    CHECK(!std::memcmp(&current, &old, sizeof old));
    D3DSURFACE_DESC desc = {};
    OK(after.ptr->GetDesc(&desc));
    OK(device->CreateOffscreenPlainSurface(width, height, desc.Format, D3DPOOL_SYSTEMMEM,
                                          &snapshot.ptr, nullptr));
    OK(device->GetRenderTargetData(after.ptr, snapshot.ptr));
    D3DLOCKED_RECT pixels = {};
    OK(snapshot.ptr->LockRect(&pixels, nullptr, D3DLOCK_READONLY));
    CHECK((static_cast<DWORD*>(pixels.pBits)[4] & 0xffffff) == 0x123456);
    OK(snapshot.ptr->UnlockRect());
    OK(device->SetDepthStencilSurface(nullptr));
    CHECK(source.reads == reads + 4);
    return true;
}

static bool render(IDirect3DDevice9* device, Renderer& renderer, ProbeSource& source, const Commands& frame) {
    OK(device->Clear(0, nullptr, D3DCLEAR_TARGET, 0xff000000, 1, 0));
    OK(device->SetRenderState(D3DRS_CULLMODE, D3DCULL_CW));
    OK(device->SetRenderState(D3DRS_SCISSORTESTENABLE, TRUE));
    RECT scissor = {0, 0, 1, 1};
    OK(device->SetScissorRect(&scissor));
    OK(device->BeginScene());
    renderer.draw(device, source, frame);
    OK(device->EndScene());
    const auto& stats = renderer.stats();
    std::printf("draw %u: images=%u text=%u rects=%u missing=%u errors=%u source_reads=%d\n",
        stats.frames, stats.images, stats.text, stats.rects, stats.missing, stats.errors, source.reads);
    DWORD state = 0;
    OK(device->GetRenderState(D3DRS_CULLMODE, &state));
    CHECK(state == D3DCULL_CW);
    OK(device->GetRenderState(D3DRS_SCISSORTESTENABLE, &state));
    CHECK(state == TRUE);
    RECT restored = {};
    OK(device->GetScissorRect(&restored));
    CHECK(EqualRect(&restored, &scissor));
    Resource<IDirect3DSurface9> target, snapshot;
    OK(device->GetRenderTarget(0, &target.ptr));
    D3DSURFACE_DESC desc = {};
    OK(target.ptr->GetDesc(&desc));
    CHECK(desc.Format == D3DFMT_A8R8G8B8 || desc.Format == D3DFMT_X8R8G8B8);
    OK(device->CreateOffscreenPlainSurface(width, height, desc.Format,
        D3DPOOL_SYSTEMMEM, &snapshot.ptr, nullptr));
    OK(device->GetRenderTargetData(target.ptr, snapshot.ptr));
    D3DLOCKED_RECT locked = {};
    OK(snapshot.ptr->LockRect(&locked, nullptr, D3DLOCK_READONLY));
    auto pixel = [&](int x, int y) {
        return reinterpret_cast<DWORD*>(static_cast<BYTE*>(locked.pBits) + y * locked.Pitch)[x] & 0xffffff;
    };
    DWORD red = pixel(4,4), over = pixel(16,16), outside = pixel(270,10);
    CHECK(pixel(240,30) == 0x00c000 && pixel(249,53) == 0x00c000);
    CHECK(pixel(239,32) == 0 && pixel(250,32) == 0 && pixel(248,54) == 0 && pixel(248,29) == 0);
    CHECK(pixel(254,31) == 0x112233);
    CHECK(pixel(272,83) == 0 && pixel(275,83) == 0x0000ff && pixel(280,83) == 0xff0000);
    CHECK(pixel(296,93) == 0x0000ff && pixel(296,103) == 0xff0000);
    DWORD blend = pixel(243,42);
    CHECK((blend >> 8) >= 95 && (blend >> 8) <= 97 && (blend & 255) >= 127 && (blend & 255) <= 129);
    unsigned characters = 0, button = 0, different = 0;
    for (int y = 88; y < 132; ++y)
        for (int x = 2; x < 76; ++x) characters += pixel(x,y) != 0;
    for (int y = 0; y < 66; ++y)
        for (int x = 80; x < 232; ++x) {
            button += pixel(x,y) != 0;
            different += pixel(x,y) != pixel(x,y+70);
        }
    OK(snapshot.ptr->UnlockRect());
    std::printf("readback: red=%06lx overlap=%06lx text=%u button=%u changed=%u\n",
                red, over, characters, button, different);
    CHECK(red == 0xff0000 && outside == 0);
    CHECK((over >> 16) >= 126 && (over >> 16) <= 128 && (over & 255) >= 127 && (over & 255) <= 129);
    CHECK(characters > 10 && button > 100 && different > 100);
    CHECK(stats.images == 6 && stats.text == 1 && stats.rects == 3 && !stats.missing && !stats.errors);
    return true;
}

static bool check() {
    static_assert(sizeof(void*) == 4, "x86 probe required");
    Commands frame;
    CHECK(pythonInput(frame));
    ProbeSource source;
    const wchar_t* root = _wgetenv(L"WF_X9_RES");
    CHECK(root && source.files.open(root));
    UINT w = 0, h = 0;
    CHECK(dimensions(source, frame[2].path, w, h) && w == 152 && h == 66);
    CHECK(dimensions(source, "gui/alpha/anim/minimap/1.dds", w, h) && w == 24 && h == 24);
    CHECK(!dimensions(source, "gui/no_image_here.dds", w, h));
    source.reads = 0;
    CHECK(capturePath(L"C:\\Windows\\outside.bmp").empty());
    CHECK(capturePath(L"relative.bmp").empty());
    CHECK(capturePath(L"bad.txt").empty());
    Capture capture;
    Resource<IDirect3D9> d3d;
    d3d.ptr = Direct3DCreate9(D3D_SDK_VERSION);
    CHECK(d3d.ptr);
    HWND window = CreateWindowExW(0, L"STATIC", L"", WS_POPUP, 0, 0, width, height,
                                 nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
    CHECK(window && !IsWindowVisible(window));
    D3DPRESENT_PARAMETERS pp = {};
    pp.Windowed = TRUE;
    pp.SwapEffect = D3DSWAPEFFECT_DISCARD;
    pp.hDeviceWindow = window;
    pp.BackBufferWidth = width;
    pp.BackBufferHeight = height;
    pp.BackBufferFormat = D3DFMT_UNKNOWN;
    pp.PresentationInterval = D3DPRESENT_INTERVAL_IMMEDIATE;
    Resource<IDirect3DDevice9> device;
    std::printf("available D3D9 adapters: %u\n", d3d.ptr->GetAdapterCount());
    for (UINT i = 0; i < d3d.ptr->GetAdapterCount() && !device.ptr; ++i) {
        D3DDISPLAYMODE mode = {};
        D3DADAPTER_IDENTIFIER9 info = {};
        d3d.ptr->GetAdapterDisplayMode(i, &mode);
        d3d.ptr->GetAdapterIdentifier(i, 0, &info);
        std::printf("adapter %u: %s (%ux%u, format %u)\n", i, info.Description,
                    mode.Width, mode.Height, unsigned(mode.Format));
        for (DWORD flags : {D3DCREATE_HARDWARE_VERTEXPROCESSING, D3DCREATE_SOFTWARE_VERTEXPROCESSING}) {
            D3DPRESENT_PARAMETERS options = pp;
            HRESULT status = d3d.ptr->CreateDevice(i, D3DDEVTYPE_HAL, window, flags, &options, &device.ptr);
            std::printf("CreateDevice flags %lu: 0x%08lx\n", flags, status);
            if (SUCCEEDED(status)) { pp = options; break; }
        }
    }
    CHECK(device.ptr);
    Renderer renderer;
    CHECK(capture.save(device.ptr, renderer.stats()) == Capture::Skipped);
    CHECK(render(device.ptr, renderer, source, frame));
    CHECK(capture.save(device.ptr, renderer.stats()) == Capture::Saved);
    CHECK(render(device.ptr, renderer, source, frame));
    CHECK(capture.save(device.ptr, renderer.stats()) == Capture::Skipped);
    Capture noOverwrite;
    CHECK(noOverwrite.save(device.ptr, renderer.stats()) == Capture::Failed);
    CHECK(source.reads == 4);
    renderer.release();
    OK(device.ptr->Reset(&pp));
    CHECK(render(device.ptr, renderer, source, frame));
    CHECK(source.reads == 8);
    renderer.draw(device.ptr, source, Commands());
    CHECK(!renderer.stats().textures && !renderer.stats().fonts);
    CHECK(layoutPreview(device.ptr, source, frame, _wgetenv(L"WF_X9_LAYOUT_BMP"), false));
    device.reset();
    // OSE can request a D3D9Ex device as well.
    Resource<IDirect3D9Ex> d3dEx;
    OK(Direct3DCreate9Ex(D3D_SDK_VERSION, &d3dEx.ptr));
    Resource<IDirect3DDevice9Ex> deviceEx;
    OK(d3dEx.ptr->CreateDeviceEx(D3DADAPTER_DEFAULT, D3DDEVTYPE_HAL, window,
        D3DCREATE_HARDWARE_VERTEXPROCESSING, &pp, nullptr, &deviceEx.ptr));
    std::puts("D3D9Ex device created.");
    CHECK(render(deviceEx.ptr, renderer, source, frame));
    renderer.release();
    OK(deviceEx.ptr->ResetEx(&pp, nullptr));
    CHECK(render(deviceEx.ptr, renderer, source, frame));
    CHECK(source.reads == 20);
    renderer.release();
    CHECK(layoutPreview(deviceEx.ptr, source, frame, _wgetenv(L"WF_X9_LAYOUT_EX_BMP"), true));
    deviceEx.reset();
    DestroyWindow(window);
    std::puts("D3D9/9Ex rotation, mirror, rectangles, clipping, alpha, order, text, WAP frames, state restore, cache, Reset/ResetEx and cleanup passed.");
    return true;
}

int main() {
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    std::setvbuf(stdout, nullptr, _IONBF, 0);
    return check() ? 0 : 1;
}
