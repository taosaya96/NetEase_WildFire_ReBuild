#pragma once
// Optional diagnostic frame taken from this process's backbuffer, never from
// the desktop. Called after EndScene and before Present.
#include "x9_render.hpp"

namespace X9UI {
inline std::wstring realDirectory(const std::wstring& path) {
    using FinalName = DWORD (WINAPI *)(HANDLE, LPWSTR, DWORD, DWORD);
    auto finalName = reinterpret_cast<FinalName>(
        GetProcAddress(GetModuleHandleW(L"kernel32.dll"), "GetFinalPathNameByHandleW"));
    if (!finalName) return {};
    HANDLE dir = CreateFileW(path.c_str(), FILE_READ_ATTRIBUTES,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS, nullptr);
    if (dir == INVALID_HANDLE_VALUE) return {};
    wchar_t buffer[4096];
    DWORD size = finalName(dir, buffer, 4096, 0);
    CloseHandle(dir);
    return size && size < 4096 ? std::wstring(buffer, size) : std::wstring();
}

inline std::wstring capturePath(const wchar_t* target) {
    if (!target || !*target) return {};
    std::wstring name(target);
    std::replace(name.begin(), name.end(), L'/', L'\\');
    if (name.size() < 8 || name[1] != ':' || name[2] != '\\' ||
        name.find(':', 2) != std::wstring::npos ||
        _wcsicmp(name.c_str() + name.size() - 4, L".bmp")) return {};
    wchar_t buffer[4096];
    DWORD count = GetModuleFileNameW(nullptr, buffer, 4096);
    if (!count || count >= 4096) return {};
    std::wstring module(buffer, count);
    CharLowerBuffW(&module[0], count);
    // Project diagnostics stay inside the standalone project's own logs.
    const bool project = getenv("WF_X9_PROJECT") != nullptr;
    const size_t pos = module.rfind(project ? L"\\bin\\client\\win32\\" : L"\\port\\build\\");
    if (pos == std::wstring::npos) return {};
    const size_t separator = name.rfind('\\');
    std::wstring root = realDirectory(module.substr(0, pos));
    std::wstring dest = realDirectory(name.substr(0, separator));
    if (root.empty() || dest.size() < root.size() ||
        _wcsnicmp(root.c_str(), dest.c_str(), root.size()) ||
        (dest.size() > root.size() && dest[root.size()] != '\\')) return {};
    if (project && _wcsicmp(dest.c_str(), (root + L"\\logs").c_str())) return {};
    return dest + name.substr(separator);
}

class Capture {
    bool done_ = false;
public:
    enum Result { Skipped, Saved, Failed };
    Result save(IDirect3DDevice9* device, const Stats& stats) {
        if (done_ || !device || !(stats.images || stats.text || stats.rects)) return Skipped;
        done_ = true;
        const wchar_t* path = _wgetenv(L"WF_X9_CAPTURE");
        if (!path || !*path) return Skipped;
        std::wstring target = capturePath(path);
        if (target.empty()) return Failed;
        Resource<IDirect3DSurface9> back;
        if (FAILED(device->GetBackBuffer(0, 0, D3DBACKBUFFER_TYPE_MONO, &back.ptr))) return Failed;
        return writeSurface(device, back.ptr, target);
    }
    static Result writeSurface(IDirect3DDevice9* device, IDirect3DSurface9* source,
                               const std::wstring& target) {
        Resource<IDirect3DSurface9> resolved, surface;
        D3DSURFACE_DESC desc = {};
        if (FAILED(source->GetDesc(&desc))) return Failed;
        if (desc.MultiSampleType != D3DMULTISAMPLE_NONE) {
            if (FAILED(device->CreateRenderTarget(desc.Width, desc.Height, desc.Format,
                    D3DMULTISAMPLE_NONE, 0, FALSE, &resolved.ptr, nullptr)) ||
                FAILED(device->StretchRect(source, nullptr, resolved.ptr, nullptr, D3DTEXF_NONE))) return Failed;
            source = resolved.ptr;
        }
        if (FAILED(device->CreateOffscreenPlainSurface(desc.Width, desc.Height, desc.Format,
                D3DPOOL_SYSTEMMEM, &surface.ptr, nullptr)) ||
            FAILED(device->GetRenderTargetData(source, surface.ptr))) return Failed;
        Resource<ID3DXBuffer> bmp;
        if (FAILED(D3DXSaveSurfaceToFileInMemory(&bmp.ptr, D3DXIFF_BMP, surface.ptr, nullptr, nullptr)))
            return Failed;
        HANDLE file = CreateFileW(target.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
            FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
        if (file == INVALID_HANDLE_VALUE) return Failed;
        DWORD written = 0, size = bmp.ptr->GetBufferSize();
        bool ok = WriteFile(file, bmp.ptr->GetBufferPointer(), size, &written, nullptr) && written == size;
        return CloseHandle(file) && ok ? Saved : Failed;
    }
};
} // namespace X9UI
