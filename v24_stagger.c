// Serialized delayed native loader for Steam Deck V24 stability.
// Loads non-early native plugins one-by-one after ME3 host init finishes,
// preventing concurrent SuspendThread/HeapLock deadlocks and PAGE_GUARD races.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

static void log_line(HANDLE logf, const char *s) {
    if (logf == INVALID_HANDLE_VALUE || !s) return;
    DWORD len = 0;
    while (s[len]) ++len;
    DWORD written = 0;
    WriteFile(logf, s, len, &written, NULL);
}

static void log_u32(HANDLE logf, DWORD v) {
    char buf[16];
    int i = 0;
    if (v == 0) {
        buf[i++] = '0';
    } else {
        char tmp[16];
        int j = 0;
        while (v && j < 15) {
            tmp[j++] = (char)('0' + (v % 10));
            v /= 10;
        }
        while (j > 0) buf[i++] = tmp[--j];
    }
    buf[i] = '\0';
    log_line(logf, buf);
}

static const WCHAR *base_name(const WCHAR *path) {
    const WCHAR *p = path;
    const WCHAR *last = path;
    while (*p) {
        if (*p == L'\\' || *p == L'/') last = p + 1;
        ++p;
    }
    return last;
}

static DWORD parse_u32(const char *s, const char **end_out) {
    DWORD v = 0;
    while (*s == ' ' || *s == '\t') ++s;
    while (*s >= '0' && *s <= '9') {
        v = v * 10 + (DWORD)(*s - '0');
        ++s;
    }
    if (end_out) *end_out = s;
    return v;
}

static DWORD WINAPI stagger_worker(void *module) {
    WCHAR list_path[1024];
    WCHAR log_path[1024];
    HANDLE logf = INVALID_HANDLE_VALUE;

    DWORD ln = GetEnvironmentVariableW(L"ELDENNR_V24_STAGGER_LOG", log_path, ARRAYSIZE(log_path));
    if (ln > 0 && ln < ARRAYSIZE(log_path)) {
        logf = CreateFileW(log_path, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                           NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    }

    DWORD n = GetEnvironmentVariableW(L"ELDENNR_V24_STAGGER_LIST", list_path, ARRAYSIZE(list_path));
    if (n == 0 || n >= ARRAYSIZE(list_path)) {
        static const WCHAR fallback[] = L"v24-stagger.txt";
        n = GetModuleFileNameW((HMODULE)module, list_path, ARRAYSIZE(list_path));
        if (!n || n >= ARRAYSIZE(list_path)) {
            if (logf != INVALID_HANDLE_VALUE) CloseHandle(logf);
            return 1;
        }
        while (n && list_path[n - 1] != L'\\' && list_path[n - 1] != L'/') --n;
        if (!n || n + ARRAYSIZE(fallback) > ARRAYSIZE(list_path)) {
            if (logf != INVALID_HANDLE_VALUE) CloseHandle(logf);
            return 2;
        }
        for (DWORD i = 0; i < ARRAYSIZE(fallback); ++i) list_path[n + i] = fallback[i];
    }

    HANDLE f = CreateFileW(list_path, GENERIC_READ, FILE_SHARE_READ, NULL,
                           OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) {
        log_line(logf, "ERR open list failed=");
        log_u32(logf, GetLastError());
        log_line(logf, "\n");
        if (logf != INVALID_HANDLE_VALUE) CloseHandle(logf);
        return 3;
    }

    static char buf[65536];
    DWORD read_bytes = 0;
    BOOL ok = ReadFile(f, buf, sizeof(buf) - 1, &read_bytes, NULL);
    CloseHandle(f);
    if (!ok) {
        if (logf != INVALID_HANDLE_VALUE) CloseHandle(logf);
        return 4;
    }
    buf[read_bytes] = '\0';

    DWORD start_tick = GetTickCount();
    char *p = buf;
    // Strip UTF-8 BOM if present
    if ((unsigned char)p[0] == 0xEF && (unsigned char)p[1] == 0xBB && (unsigned char)p[2] == 0xBF) {
        p += 3;
    }

    while (*p) {
        char *line = p;
        while (*p && *p != '\n' && *p != '\r') ++p;
        char saved = *p;
        *p = '\0';
        if (saved) {
            ++p;
            while (*p == '\n' || *p == '\r') ++p;
        }

        while (*line == ' ' || *line == '\t') ++line;
        if (!*line || *line == '#') continue;

        const char *sep = NULL;
        DWORD delay_ms = parse_u32(line, &sep);
        if (!sep || *sep != '|') continue;
        const char *dll_utf8 = sep + 1;
        while (*dll_utf8 == ' ' || *dll_utf8 == '\t') ++dll_utf8;
        if (!*dll_utf8) continue;

        if (delay_ms > 0) Sleep(delay_ms);

        WCHAR dll_w[1024];
        int wn = MultiByteToWideChar(CP_UTF8, 0, dll_utf8, -1, dll_w, ARRAYSIZE(dll_w));
        if (wn <= 1) continue;

        const WCHAR *bname = base_name(dll_w);
        DWORD now_ms = GetTickCount() - start_tick;
        if (GetModuleHandleW(bname)) {
            log_u32(logf, now_ms);
            log_line(logf, " SKIP ");
            log_line(logf, dll_utf8);
            log_line(logf, "\n");
            continue;
        }

        HMODULE h = LoadLibraryW(dll_w);
        DWORD err = h ? 0 : GetLastError();
        log_u32(logf, GetTickCount() - start_tick);
        log_line(logf, h ? " OK " : " FAIL ");
        if (!h) {
            log_u32(logf, err);
            log_line(logf, " ");
        }
        log_line(logf, dll_utf8);
        log_line(logf, "\n");
    }

    log_u32(logf, GetTickCount() - start_tick);
    log_line(logf, " DONE\n");
    if (logf != INVALID_HANDLE_VALUE) CloseHandle(logf);
    return 0;
}

BOOL WINAPI DllMain(HINSTANCE module, DWORD reason, LPVOID reserved) {
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(module);
        HANDLE worker = CreateThread(NULL, 0, stagger_worker, module, 0, NULL);
        if (!worker) return FALSE;
        CloseHandle(worker);
    }
    return TRUE;
}
