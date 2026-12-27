#pragma once
// Diagnostic only. Draw a snapshot of submitted UI commands into a separate
// target. No Present, no application tick and no change to normal-frame stats.
#include "x9_capture.hpp"

namespace X9UI {
struct Preview {
    Stats stats;
    UINT width = 0, height = 0;
    bool saved = false;
    const char* status = "no_device";
};

class SavedTargets {
    IDirect3DDevice9* device_ = nullptr;
    Resource<IDirect3DStateBlock9> state_;
    Resource<IDirect3DSurface9> targets_[4], depth_;
    DWORD count_ = 0;
    D3DVIEWPORT9 viewport_ = {};
    RECT scissor_ = {};
public:
    bool keep(IDirect3DDevice9* device) {
        D3DCAPS9 caps = {};
        if (FAILED(device->GetDeviceCaps(&caps)) || !caps.NumSimultaneousRTs ||
            caps.NumSimultaneousRTs > 4 || FAILED(device->GetViewport(&viewport_)) ||
            FAILED(device->GetScissorRect(&scissor_)) ||
            FAILED(device->CreateStateBlock(D3DSBT_ALL, &state_.ptr))) return false;
        count_ = caps.NumSimultaneousRTs;
        for (DWORD i = 0; i < count_; ++i) {
            HRESULT hr = device->GetRenderTarget(i, &targets_[i].ptr);
            if (FAILED(hr) && (i == 0 || hr != D3DERR_NOTFOUND)) return false;
        }
        HRESULT hr = device->GetDepthStencilSurface(&depth_.ptr);
        if (FAILED(hr) && hr != D3DERR_NOTFOUND) return false;
        device_ = device;
        return true;
    }
    UINT width() const { return viewport_.Width; }
    UINT height() const { return viewport_.Height; }
    bool bind(IDirect3DSurface9* target) {
        if (FAILED(device_->SetDepthStencilSurface(nullptr))) return false;
        for (DWORD i = 1; i < count_; ++i)
            if (targets_[i].ptr && FAILED(device_->SetRenderTarget(i, nullptr))) return false;
        D3DVIEWPORT9 viewport = {0, 0, width(), height(), 0.f, 1.f};
        return SUCCEEDED(device_->SetRenderTarget(0, target)) &&
               SUCCEEDED(device_->SetViewport(&viewport)) &&
               SUCCEEDED(device_->SetRenderState(D3DRS_SCISSORTESTENABLE, FALSE));
    }
    bool restore() {
        if (!device_) return true;
        bool ok = true;
        for (DWORD i = 0; i < count_; ++i)
            if (FAILED(device_->SetRenderTarget(i, targets_[i].ptr))) ok = false;
        if (FAILED(device_->SetDepthStencilSurface(depth_.ptr))) ok = false;
        if (FAILED(state_.ptr->Apply())) ok = false;
        if (FAILED(device_->SetViewport(&viewport_))) ok = false;
        if (FAILED(device_->SetScissorRect(&scissor_))) ok = false;
        device_ = nullptr;
        return ok;
    }
    ~SavedTargets() { restore(); }
};

template<class Scene> class SceneScope {
    Scene& scene_;
    bool open_ = false;
public:
    explicit SceneScope(Scene& scene) : scene_(scene) {}
    bool begin() {
        // SRC: Moo::RenderContext::beginScene increments nesting even on error.
        open_ = true;
        return SUCCEEDED(scene_.beginScene());
    }
    bool end() {
        if (!open_) return true;
        open_ = false;
        return SUCCEEDED(scene_.endScene());
    }
    ~SceneScope() { end(); }
};

template<class Scene>
inline Preview preview(IDirect3DDevice9* device, Scene& scene, Source& source,
                       const Commands& frame, const wchar_t* path) {
    Preview result;
    if (!device) return result;
    if (frame.empty()) { result.status = "empty"; return result; }
    std::wstring filename = capturePath(path);
    if (filename.empty()) { result.status = "invalid_path"; return result; }
    Resource<IDirect3DSurface9> target;
    Renderer renderer;
    SavedTargets saved;
    if (!saved.keep(device)) { result.status = "save_state_failed"; return result; }
    result.width = saved.width();
    result.height = saved.height();
    result.status = "target_failed";
    if (!result.width || !result.height ||
        FAILED(device->CreateRenderTarget(result.width, result.height, D3DFMT_A8R8G8B8,
            D3DMULTISAMPLE_NONE, 0, FALSE, &target.ptr, nullptr)) || !saved.bind(target.ptr))
        return result;
    if (FAILED(device->Clear(0, nullptr, D3DCLEAR_TARGET, 0xff000000, 1, 0))) return result;
    SceneScope<Scene> scope(scene);
    result.status = "scene_failed";
    if (!scope.begin()) return result;
    renderer.draw(device, source, frame);
    result.stats = renderer.stats();
    if (!scope.end()) return result;
    if (!saved.restore()) { result.status = "restore_failed"; return result; }
    result.saved = Capture::writeSurface(device, target.ptr, filename) == Capture::Saved;
    result.status = result.saved ? "ok" : "save_failed";
    return result;
}
} // namespace X9UI
