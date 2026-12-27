// Offline D3D9 effect compiler. No window, device, game or network access.
// SRC: OSE lib/moo/effect_compiler.cpp::compile and fillD3dxMacroArray.
#include <d3dx9.h>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>

struct Headers : ID3DXInclude {
    std::wstring root;
    explicit Headers(const wchar_t* directory) : root(directory) {}
    HRESULT WINAPI Open(D3DXINCLUDE_TYPE, LPCSTR name, LPCVOID, LPCVOID* bytes, UINT* size) override {
        std::string file(name);
        if (file.find("..") != std::string::npos || file.find(':') != std::string::npos ||
            file.empty() || file.front() == '/' || file.front() == '\\') {
            std::fprintf(stderr,"Include outside the shader directory: %s\n",name);
            return E_ACCESSDENIED;
        }
        std::wstring path = root + L"/" + std::wstring(file.begin(),file.end());
        std::ifstream input(path.c_str(),std::ios::binary | std::ios::ate);
        if (!input) {
            std::fprintf(stderr,"Missing OSE shader include %s\n",name);
            return E_FAIL;
        }
        const std::streamoff length = input.tellg();
        if (length < 0 || length > 8*1024*1024) return E_FAIL;
        std::vector<char> buffer(static_cast<size_t>(length));
        if (!input.seekg(0).read(buffer.data(),length)) return E_FAIL;
        char* data = new char[buffer.size()+1];
        std::copy(buffer.begin(),buffer.end(),data);
        data[buffer.size()] = 0;
        *bytes = data;
        *size = static_cast<UINT>(buffer.size());
        return S_OK;
    }
    HRESULT WINAPI Close(LPCVOID data) override {
        delete[] static_cast<const char*>(data);
        return S_OK;
    }
};

static bool report(HRESULT result, ID3DXBuffer*& diagnostics) {
    if (diagnostics) {
        if (FAILED(result)) std::fwrite(diagnostics->GetBufferPointer(),1,diagnostics->GetBufferSize(),stderr);
        diagnostics->Release();
        diagnostics = nullptr;
    }
    if (FAILED(result)) std::fprintf(stderr,"D3DX compiler returned 0x%08lx\n",result);
    return SUCCEEDED(result);
}

int wmain(int argc, wchar_t** argv) {
    if (argc != 5) return 2;
    Headers headers(argv[1]);
    D3DXMACRO macros[] = {{"IN_GAME","true"},{"BW_DEFERRED_SHADING",
        *argv[3] == L'0' ? "1" : "0"},{nullptr,nullptr}};
    ID3DXEffectCompiler* compiler = nullptr;
    ID3DXBuffer *diagnostics = nullptr, *output = nullptr;
    std::ifstream input(argv[2],std::ios::binary);
    if (!input) return 6;
    std::string source((std::istreambuf_iterator<char>(input)),std::istreambuf_iterator<char>());
    const UINT size = static_cast<UINT>(source.size());
    HRESULT result = D3DXCreateEffectCompiler(source.c_str(),size,macros,&headers,
        D3DXSHADER_USE_LEGACY_D3DX9_31_DLL,&compiler,&diagnostics);
    if (FAILED(result)) {
        if (diagnostics) { diagnostics->Release(); diagnostics = nullptr; }
        result = D3DXCreateEffectCompiler(source.c_str(),size,macros,&headers,0,&compiler,&diagnostics);
    }
    if (!report(result,diagnostics)) return 3;
    result = compiler->CompileEffect(0,&output,&diagnostics);
    compiler->Release();
    if (!report(result,diagnostics)) return 4;
    std::ofstream file(argv[4],std::ios::binary);
    file.write(static_cast<const char*>(output->GetBufferPointer()),output->GetBufferSize());
    output->Release();
    file.close();
    return file ? 0 : 5;
}
