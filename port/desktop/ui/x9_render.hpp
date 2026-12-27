#pragma once
// D3D9 renderer shared between OSE's FinaleApp and the offscreen test.
// All coordinates are in pixels. The caller owns BeginScene/EndScene.
#include <d3dx9.h>
#include <algorithm>
#include <cmath>
#include <map>
#include <string>
#include <tuple>
#include <vector>

namespace X9UI {
struct Command {
    enum Clip { NoClip, SetClip, ClearClip } clip = NoClip;
    bool text = false;
    bool rect = false;
    std::string path;
    std::wstring message, face;
    float x = 0, y = 0, width = 0, height = 0;
    float angle = 0;
    unsigned mirror = 0;
    DWORD colour = 0xffffffff;
    int size = 16, weight = 400;
};

using Commands = std::vector<Command>;
using Bytes = std::vector<unsigned char>;
struct Source {
    virtual bool read(const std::string& path, Bytes& bytes) = 0;
    virtual ~Source() {}
};

inline bool dimensions(Source& source, const std::string& path, UINT& width, UINT& height) {
    Bytes bytes;
    if (!source.read(path, bytes) || bytes.empty() || bytes.size() > 128u * 1024u * 1024u)
        return false;
    D3DXIMAGE_INFO info = {};
    if (FAILED(D3DXGetImageInfoFromFileInMemory(bytes.data(), UINT(bytes.size()), &info)) ||
        info.ResourceType != D3DRTYPE_TEXTURE || !info.Width || !info.Height) return false;
    width = info.Width;
    height = info.Height;
    return true;
}

struct Stats {
    unsigned frames = 0, images = 0, text = 0, rects = 0, missing = 0, errors = 0;
    unsigned textures = 0, fonts = 0;
};

template <class T> struct Resource {
    T* ptr = nullptr;
    unsigned used = 0;
    Resource() = default;
    Resource(const Resource&) = delete;
    Resource& operator=(const Resource&) = delete;
    void reset() {
        if (ptr) ptr->Release();
        ptr = nullptr;
    }
    ~Resource() { reset(); }
};

class Renderer {
    struct Texture : Resource<IDirect3DTexture9> {
        UINT width = 0, height = 0;
    };
    using Font = Resource<ID3DXFont>;
    using FontKey = std::tuple<std::wstring, int, int>;
    IDirect3DDevice9* owner_ = nullptr;
    Resource<ID3DXSprite> sprite_;
    Texture white_;
    std::map<std::string, Texture> textures_;
    std::map<FontKey, Font> fonts_;
    Stats stats_;
    size_t textureBytes_ = 0;

    Texture* white() {
        if (white_.ptr) return &white_;
        // A single unfiltered white texel keeps coloured rectangles in the
        // same ordered D3DX sprite batch as the images and text.
        Resource<IDirect3DTexture9> source;
        D3DLOCKED_RECT lock = {};
        if (FAILED(owner_->CreateTexture(1, 1, 1, 0, D3DFMT_A8R8G8B8, D3DPOOL_SYSTEMMEM,
                                         &source.ptr, nullptr)) ||
            FAILED(source.ptr->LockRect(0, &lock, nullptr, 0))) return nullptr;
        *static_cast<DWORD*>(lock.pBits) = 0xffffffffu;
        if (FAILED(source.ptr->UnlockRect(0)) ||
            FAILED(owner_->CreateTexture(1, 1, 1, 0, D3DFMT_A8R8G8B8, D3DPOOL_DEFAULT,
                                         &white_.ptr, nullptr)) ||
            FAILED(owner_->UpdateTexture(source.ptr, white_.ptr))) {
            white_.reset();
            return nullptr;
        }
        white_.width = white_.height = 1;
        return &white_;
    }

    Texture* texture(Source& source, const std::string& path) {
        auto it = textures_.find(path);
        if (it == textures_.end() && textures_.size() >= 512) return nullptr;
        Texture& item = textures_[path];
        if (item.ptr) {
            item.used = stats_.frames;
            return &item;
        }
        if (item.used && stats_.frames - item.used < 120) return nullptr;
        item.used = stats_.frames;
        Bytes bytes;
        if (!source.read(path, bytes) || bytes.empty() || bytes.size() > 128u * 1024u * 1024u)
            return nullptr;
        D3DXIMAGE_INFO info = {};
        if (FAILED(D3DXGetImageInfoFromFileInMemory(bytes.data(), UINT(bytes.size()), &info)) ||
            !info.Width || !info.Height || info.Width > 8192 || info.Height > 8192 ||
            info.ResourceType != D3DRTYPE_TEXTURE) return nullptr;
        const size_t bytesRequired = size_t(info.Width) * info.Height * 4;
        if (textureBytes_ + bytesRequired > 128u * 1024u * 1024u) return nullptr;
        if (FAILED(D3DXCreateTextureFromFileInMemoryEx(owner_, bytes.data(), UINT(bytes.size()),
                D3DX_DEFAULT_NONPOW2, D3DX_DEFAULT_NONPOW2, 1, 0, D3DFMT_A8R8G8B8,
                D3DPOOL_DEFAULT, D3DX_FILTER_NONE, D3DX_FILTER_NONE, 0, nullptr, nullptr, &item.ptr)))
            return nullptr;
        item.width = info.Width;
        item.height = info.Height;
        textureBytes_ += bytesRequired;
        return &item;
    }
    ID3DXFont* font(const Command& command) {
        FontKey key(command.face, command.size, command.weight);
        if (fonts_.size() >= 64 && !fonts_.count(key)) return nullptr;
        Font& item = fonts_[key];
        if (item.ptr) {
            item.used = stats_.frames;
            return item.ptr;
        }
        if (item.used && stats_.frames - item.used < 120) return nullptr;
        item.used = stats_.frames;
        if (FAILED(D3DXCreateFontW(owner_, -command.size, 0, command.weight, 1, FALSE,
                DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, ANTIALIASED_QUALITY, DEFAULT_PITCH | FF_DONTCARE,
                command.face.empty() ? L"SimHei" : command.face.c_str(), &item.ptr))) return nullptr;
        return item.ptr;
    }
    void prune() {
        for (auto it = textures_.begin(); it != textures_.end();) {
            const Texture& item = it->second;
            if (stats_.frames - item.used > 120 ||
                (stats_.frames - item.used > 1 && (textures_.size() >= 448 || textureBytes_ > 96u*1024u*1024u))) {
                textureBytes_ -= size_t(item.width) * item.height * 4;
                it = textures_.erase(it);
            } else ++it;
        }
        for (auto it = fonts_.begin(); it != fonts_.end();) {
            if (stats_.frames - it->second.used > 120 ||
                (fonts_.size() >= 56 && stats_.frames - it->second.used > 1))
                it = fonts_.erase(it);
            else ++it;
        }
    }

    struct Batch {
        Resource<IDirect3DStateBlock9> saved;
        ID3DXSprite* active = nullptr;
        bool begin(IDirect3DDevice9* device, ID3DXSprite* sprite) {
            if (FAILED(device->CreateStateBlock(D3DSBT_ALL, &saved.ptr))) return false;
            if (FAILED(sprite->Begin(D3DXSPRITE_ALPHABLEND | D3DXSPRITE_DONOTSAVESTATE))) return false;
            active = sprite;
            device->SetRenderState(D3DRS_ZENABLE, FALSE);
            device->SetRenderState(D3DRS_ZWRITEENABLE, FALSE);
            device->SetRenderState(D3DRS_ALPHATESTENABLE, FALSE);
            device->SetRenderState(D3DRS_SCISSORTESTENABLE, FALSE);
            device->SetRenderState(D3DRS_CULLMODE, D3DCULL_NONE);
            device->SetRenderState(D3DRS_COLORWRITEENABLE, 15);
            device->SetRenderState(D3DRS_SRGBWRITEENABLE, FALSE);
            device->SetSamplerState(0, D3DSAMP_SRGBTEXTURE, FALSE);
            return true;
        }
        bool end() {
            const HRESULT drawn = active ? active->End() : S_OK;
            active = nullptr;
            const HRESULT applied = saved.ptr ? saved.ptr->Apply() : S_OK;
            saved.reset();
            return SUCCEEDED(drawn) && SUCCEEDED(applied);
        }
        ~Batch() { end(); }
    };
public:
    const Stats& stats() const { return stats_; }
    void release() {
        sprite_.reset();
        white_.reset();
        fonts_.clear();
        textures_.clear();
        textureBytes_ = 0;
        stats_.textures = stats_.fonts = 0;
        owner_ = nullptr;
    }
    void draw(IDirect3DDevice9* device, Source& source, const Commands& frame) {
        if (owner_ != device) release();
        owner_ = device;
        ++stats_.frames;
        stats_.images = stats_.text = stats_.rects = stats_.missing = stats_.errors = 0;
        if (!device || frame.empty()) {
            release();
            return;
        }
        prune();
        if (!sprite_.ptr && FAILED(D3DXCreateSprite(device, &sprite_.ptr))) {
            ++stats_.errors;
            return;
        }
        ID3DXSprite* sprite = sprite_.ptr;
        Batch batch;
        if (!batch.begin(device, sprite)) {
            ++stats_.errors;
            return;
        }
        D3DVIEWPORT9 viewport = {};
        if (FAILED(device->GetViewport(&viewport))) {
            ++stats_.errors;
            return;
        }
        bool emptyClip = false;
        for (const Command& c : frame) {
            if (c.clip != Command::NoClip) {
                // Draw all previous sprites with the previous scissor. The
                // state block restores both the scissor rectangle and flag.
                RECT area = {
                    LONG(viewport.X) + (std::max)(0L, LONG(c.x)),
                    LONG(viewport.Y) + (std::max)(0L, LONG(c.y)),
                    LONG(viewport.X) + (std::min)(LONG(viewport.Width), LONG(c.x + c.width)),
                    LONG(viewport.Y) + (std::min)(LONG(viewport.Height), LONG(c.y + c.height))
                };
                const bool enabled = c.clip == Command::SetClip;
                emptyClip = enabled && (area.right <= area.left || area.bottom <= area.top);
                if (FAILED(sprite->Flush()) ||
                    (enabled && !emptyClip && FAILED(device->SetScissorRect(&area))) ||
                    FAILED(device->SetRenderState(D3DRS_SCISSORTESTENABLE, enabled && !emptyClip))) {
                    ++stats_.errors;
                    break;
                }
                continue;
            }
            if (emptyClip || !(c.colour >> 24)) continue;
            D3DXMATRIX transform;
            D3DXMatrixIdentity(&transform);
            if (c.text) {
                if (c.message.empty()) continue;
                ID3DXFont* typeface = font(c);
                if (!typeface) { ++stats_.missing; continue; }
                RECT bounds = { LONG(c.x), LONG(c.y),
                    LONG(c.x + (c.width > 0 ? c.width : 65536)),
                    LONG(c.y + (c.height > 0 ? c.height : 65536)) };
                // The shipped D3DX9 DrawTextW rejects the GDI-only DT_NOPREFIX flag.
                const DWORD format = DT_LEFT | DT_TOP | (c.width > 0 ? DT_WORDBREAK : 0);
                HRESULT transformResult = sprite->SetTransform(&transform);
                int drawn = typeface->DrawTextW(sprite, c.message.c_str(), int(c.message.size()),
                                                 &bounds, format, c.colour);
                if (FAILED(transformResult) || !drawn) ++stats_.errors;
                else ++stats_.text;
            } else {
                if (c.rect && (!c.width || !c.height)) continue;
                Texture* image = c.rect ? white() : texture(source, c.path);
                if (!image) { ++stats_.missing; continue; }
                const float width = c.width > 0 ? c.width : float(image->width);
                const float height = c.height > 0 ? c.height : float(image->height);
                const float sx = (c.mirror & 1 ? -width : width) / image->width;
                const float sy = (c.mirror & 2 ? -height : height) / image->height;
                if (c.angle || c.mirror) {
                    // The map and its icons use the same centre of rotation.
                    const float angle = D3DXToRadian(c.angle);
                    const float co = std::cos(angle), si = std::sin(angle);
                    transform._11 = sx * co;
                    transform._12 = sx * si;
                    transform._21 = -sy * si;
                    transform._22 = sy * co;
                    transform._41 = c.x + .5f * (width - image->width * transform._11 -
                                                        image->height * transform._21);
                    transform._42 = c.y + .5f * (height - image->width * transform._12 -
                                                         image->height * transform._22);
                } else {
                    transform._11 = sx;
                    transform._22 = sy;
                    transform._41 = c.x;
                    transform._42 = c.y;
                }
                if (FAILED(sprite->SetTransform(&transform)) ||
                    FAILED(sprite->Draw(image->ptr, nullptr, nullptr, nullptr, c.colour))) ++stats_.errors;
                else if (c.rect) ++stats_.rects;
                else ++stats_.images;
            }
        }
        if (!batch.end()) ++stats_.errors;
        stats_.textures = unsigned(textures_.size());
        stats_.fonts = unsigned(fonts_.size());
    }
};
} // namespace X9UI
