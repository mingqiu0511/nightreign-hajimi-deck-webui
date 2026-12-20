// Deck trial only. Place each build beside its original plugin in the test copy.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

static DWORD WINAPI start_panel(void *module) {
    WCHAR path[1024];
#if defined(DROP_TRIAL)
    static const WCHAR name[] = L"custom_drop_fxrs.dll";
    const DWORD delay = 55000;
#elif defined(ABYSS_TRIAL)
    static const WCHAR name[] = L"EldenNR-Abyss.dll";
    const DWORD delay = 12000;
#elif defined(WARDROBE_TRIAL)
    static const WCHAR name[] = L"WardrobePanel.dll";
    const DWORD delay = 38000;
#else
    static const WCHAR name[] = L"NightreignEmoteWheel.dll";
    const DWORD delay = 80000;
#endif
    DWORD n = GetModuleFileNameW((HMODULE)module, path, ARRAYSIZE(path));
    if (!n || n >= ARRAYSIZE(path)) return 1;
    while (n && path[n-1] != L'\\' && path[n-1] != L'/') --n;
    if (!n || n + ARRAYSIZE(name) > ARRAYSIZE(path)) return 2;
    for (DWORD i = 0; i < ARRAYSIZE(name); ++i) path[n+i] = name[i];
    Sleep(delay);
    if (GetModuleHandleW(name)) return 0;
    return LoadLibraryW(path) ? 0 : GetLastError();
}

BOOL WINAPI DllMain(HINSTANCE module, DWORD reason, LPVOID reserved) {
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(module);
        HANDLE worker = CreateThread(NULL, 0, start_panel, module, 0, NULL);
        if (!worker) return FALSE;
        CloseHandle(worker);
    }
    return TRUE;
}
