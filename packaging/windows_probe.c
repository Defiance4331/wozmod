/** A stand-in for the game on real Windows: loads the d3d9.dll beside it, makes two devices as the game does, resets
    both through the runtime's own hook and draws with them. Prints one line per step and returns 0, or the number of
    the step that failed. */
#include <stdio.h>
#include <windows.h>
#include <d3d9.h>
#include "device_hooks.h"

#define SIDE 256
#define DEVICE9_RESET_SLOT 16
#define COLOUR 0x00336699
#define STOCK_ADDRESS_SPAN 0x400000

static volatile unsigned char mapped_stock_addresses[STOCK_ADDRESS_SPAN];
static struct hooks hooks;
static int resets;

static int write_slot(void **at, void *value)
{
    DWORD old;
    if (!VirtualProtect(at, sizeof *at, PAGE_EXECUTE_READWRITE, &old))
        return 0;
    *at = value;
    return VirtualProtect(at, sizeof *at, old, &old);
}

static HRESULT WINAPI counted_reset(IDirect3DDevice9 *device, D3DPRESENT_PARAMETERS *how)
{
    HRESULT (WINAPI *real)(IDirect3DDevice9 *, D3DPRESENT_PARAMETERS *) = hook_real(&hooks, device, DEVICE9_RESET_SLOT);
    resets++;
    return real ? real(device, how) : E_FAIL;
}

static int failed(int step, const char *what, HRESULT result)
{
    printf("FAILED step %d: %s (0x%08lx)\n", step, what, (unsigned long)result);
    return step;
}

static HRESULT make_device(IDirect3D9 *d3d, HWND window, DWORD flags, D3DPRESENT_PARAMETERS *how, IDirect3DDevice9 **device)
{
    ZeroMemory(how, sizeof *how);
    how->Windowed = TRUE;
    how->SwapEffect = D3DSWAPEFFECT_DISCARD;
    how->BackBufferFormat = D3DFMT_X8R8G8B8;
    how->BackBufferWidth = how->BackBufferHeight = SIDE;
    how->hDeviceWindow = window;
    return IDirect3D9_CreateDevice(d3d, D3DADAPTER_DEFAULT, D3DDEVTYPE_HAL, window, flags, how, device);
}

/** Clears the back buffer to COLOUR, stores a pixel read back from it in *pixel, and presents it. */
static HRESULT draw(IDirect3DDevice9 *device, DWORD *pixel)
{
    IDirect3DSurface9 *back = 0, *copy = 0;
    D3DLOCKED_RECT bits;
    HRESULT result;
    if (FAILED(result = IDirect3DDevice9_Clear(device, 0, 0, D3DCLEAR_TARGET, COLOUR, 1, 0))
        || FAILED(result = IDirect3DDevice9_GetBackBuffer(device, 0, 0, D3DBACKBUFFER_TYPE_MONO, &back)))
        return result;
    if (SUCCEEDED(result = IDirect3DDevice9_CreateOffscreenPlainSurface(device, SIDE, SIDE, D3DFMT_X8R8G8B8,
                                                                        D3DPOOL_SYSTEMMEM, &copy, 0))
        && SUCCEEDED(result = IDirect3DDevice9_GetRenderTargetData(device, back, copy))
        && SUCCEEDED(result = IDirect3DSurface9_LockRect(copy, &bits, 0, D3DLOCK_READONLY))) {
        *pixel = *(DWORD *)((BYTE *)bits.pBits + SIDE / 2 * bits.Pitch + SIDE / 2 * 4) & 0xffffff;
        IDirect3DSurface9_UnlockRect(copy);
    }
    if (copy)
        IDirect3DSurface9_Release(copy);
    IDirect3DSurface9_Release(back);
    return FAILED(result) ? result : IDirect3DDevice9_Present(device, 0, 0, 0, 0);
}

int main(void)
{
    static const DWORD flags[2] = {D3DCREATE_MIXED_VERTEXPROCESSING,
                                   D3DCREATE_MIXED_VERTEXPROCESSING | D3DCREATE_MULTITHREADED};
    char ours[MAX_PATH], here[MAX_PATH];
    HMODULE dll;
    IDirect3D9 *(WINAPI *create)(UINT);
    IDirect3D9 *d3d;
    IDirect3DDevice9 *devices[2];
    D3DPRESENT_PARAMETERS how[2];
    D3DADAPTER_IDENTIFIER9 adapter;
    HWND window[2];
    HRESULT result;
    DWORD pixel = 0;
    int i;

    setvbuf(stdout, 0, _IONBF, 0);
    mapped_stock_addresses[0] = 1;
    if (!(dll = LoadLibraryA("d3d9.dll")))
        return failed(1, "d3d9.dll did not load", HRESULT_FROM_WIN32(GetLastError()));
    GetModuleFileNameA(dll, ours, MAX_PATH);
    GetModuleFileNameA(0, here, MAX_PATH);
    *(strrchr(ours, '\\') + 1) = *(strrchr(here, '\\') + 1) = 0;
    if (lstrcmpiA(ours, here))
        return failed(2, "Windows loaded another d3d9.dll than the one beside the game", 0);
    if (!(create = (void *)GetProcAddress(dll, "Direct3DCreate9")) || !(d3d = create(D3D_SDK_VERSION)))
        return failed(3, "Direct3DCreate9 gave nothing", 0);
    if (FAILED(result = IDirect3D9_GetAdapterIdentifier(d3d, D3DADAPTER_DEFAULT, 0, &adapter)))
        return failed(4, "the display adapter has no name", result);
    printf("adapter: %s\n", adapter.Description);
    for (i = 0; i < 2; i++) {
        window[i] = CreateWindowA("STATIC", "wozmod probe", WS_OVERLAPPEDWINDOW | WS_VISIBLE, 40 + 300 * i, 40, 280, 300,
                                  0, 0, GetModuleHandleA(0), 0);
        if (!window[i])
            return failed(5, "a window did not open", HRESULT_FROM_WIN32(GetLastError()));
        if (FAILED(result = make_device(d3d, window[i], flags[i], &how[i], &devices[i])))
            return failed(6, "Direct3D 9 made no device", result);
        if (!hook_put(&hooks, devices[i], DEVICE9_RESET_SLOT, (void *)counted_reset, write_slot))
            return failed(7, "Reset could not be hooked", 0);
    }
    printf("the two devices have %s\n", *(void **)devices[0] == *(void **)devices[1] ? "one vtable" : "their own vtables");
    for (i = 0; i < 2; i++) {
        resets = 0;
        if (FAILED(result = IDirect3DDevice9_Reset(devices[i], &how[i])))
            return failed(8, "Reset failed", result);
        if (resets != 1)
            return failed(9, "a device's Reset went past the hook", (HRESULT)resets);
        if (FAILED(result = draw(devices[i], &pixel)))
            return failed(10, "drawing failed", result);
        if (pixel != COLOUR)
            return failed(11, "the picture has another colour than the one drawn", (HRESULT)pixel);
    }
    printf("both devices reset through the hook and drew\n");
    for (i = 0; i < 2; i++)
        IDirect3DDevice9_Release(devices[i]);
    IDirect3D9_Release(d3d);
    return 0;
}
