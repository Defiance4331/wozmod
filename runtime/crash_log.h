#ifndef WOZMOD_CRASH_LOG_H
#define WOZMOD_CRASH_LOG_H

#include <windows.h>
#include "free_space.h"

#define EXIT_LINE "process exit"

/** Preserve the last interrupted log independently of the last confirmed crash. */
static inline void keep_unfinished_log(const WCHAR *log, const WCHAR *unfinished)
{
    static const char normal[] = EXIT_LINE " 0x00000002\r\n", unloaded[] = EXIT_LINE " 0x00000001\r\n";
    char tail[sizeof normal - 1];
    DWORD size, got = 0;
    HANDLE file = CreateFileW(log, GENERIC_READ, FILE_SHARE_READ, 0, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, 0);
    if (file == INVALID_HANDLE_VALUE)
        return;
    size = GetFileSize(file, 0);
    if (size >= sizeof tail)
        SetFilePointer(file, -(LONG)sizeof tail, 0, FILE_END);
    ReadFile(file, tail, sizeof tail, &got, 0);
    CloseHandle(file);
    if (got == sizeof tail && (!memcmp(tail, normal, got) || !memcmp(tail, unloaded, got)))
        return;
    if (got)
        MoveFileExW(log, unfinished, MOVEFILE_REPLACE_EXISTING);
}

/** Writes one log line: text, then *value unless value is null. */
typedef void (*crash_line_fn)(const char *text, const unsigned int *value);
static crash_line_fn crash_line;
/** Logs what a run counted, just before a crash's log is copied; may be null. */
static void (*crash_counts)(void);
static LPTOP_LEVEL_EXCEPTION_FILTER crash_before;
static LPTOP_LEVEL_EXCEPTION_FILTER (WINAPI *crash_set_real)(LPTOP_LEVEL_EXCEPTION_FILTER) = SetUnhandledExceptionFilter;
static WCHAR crash_log_path[MAX_PATH], crash_copy_path[MAX_PATH];
/** Logs the battle that is running, if any, just before crash_keep_now copies the log. */
static void (*crash_battle)(void);

#define CRASH_STACK_DWORDS 1024
#define CRASH_STACK_HITS 16

static void crash_value(const char *text, unsigned int value)
{
    if (crash_line)
        crash_line(text, &value);
}

/** Logs "<what><module>, offset" and the offset, for an address in a loaded module's code; returns 0 when it is in
    none. A module outside the game's folder is named with its folder, since Windows has a d3d9.dll too. */
static int crash_where(const char *what, const void *at, int candidate)
{
#ifdef WOZMOD_INCIDENT_H
    DWORD offset = 0;
    unsigned id = incident_address((DWORD)at, &offset);
    if (!id)
        return 0;
    if (candidate)
        EVENT(CALLER, id, offset);
    if (!crash_line)
        return 1;
    const char *names[] = {"unknown", "game", "proxy", "system-d3d9"};
    char description[96];
    lstrcpyA(description, what);
    lstrcatA(description, names[id]);
    lstrcatA(description, ", offset");
    crash_value(description, offset);
    return 1;
#else
    MEMORY_BASIC_INFORMATION page;
    HMODULE module;
    char line[160], file[MAX_PATH], game[MAX_PATH], *name = file, *folder = file;
    int n = 0, i, g = 0;
    if (!VirtualQuery(at, &page, sizeof page) || page.State != MEM_COMMIT
        || !(page.Protect & (PAGE_EXECUTE | PAGE_EXECUTE_READ | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY)))
        return 0;
    if (!GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                            (const char *)at, &module) || !GetModuleFileNameA(module, file, sizeof file))
        return 0;
    for (i = 0; file[i]; i++)
        if (file[i] == '\\' || file[i] == '/')
            folder = name, name = file + i + 1;
    if (GetModuleFileNameA(0, game, sizeof game))
        for (i = 0; game[i]; i++)
            if (game[i] == '\\' || game[i] == '/')
                g = i + 1;
    if (name - file != g || CompareStringA(LOCALE_INVARIANT, NORM_IGNORECASE, file, g, game, g) != CSTR_EQUAL)
        name = folder;
    while (*what && n < 60)
        line[n++] = *what++;
    while (*name && n < 140)
        line[n++] = *name++;
    lstrcpyA(line + n, ", offset");
    crash_value(line, (unsigned int)((const char *)at - (const char *)module));
    return 1;
#endif
}

/** 1 when at is a return address: the code before it is a call (E8 rel32, or FF /2). Reads only at's memory region. */
static int crash_after_call(const unsigned char *at)
{
    MEMORY_BASIC_INFORMATION page;
    const unsigned char *base;
    int n;
    if (!VirtualQuery(at, &page, sizeof page) || page.State != MEM_COMMIT
        || !(page.Protect & (PAGE_EXECUTE | PAGE_EXECUTE_READ | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY)))
        return 0;
    base = (const unsigned char *)page.BaseAddress;
    if (at - 5 >= base && at[-5] == 0xE8)
        return 1;
    for (n = 2; n <= 7; n++) {
        const unsigned char *c = at - n;
        unsigned int mod, rm;
        if (c < base || c[0] != 0xFF || (c[1] & 0x38) != 0x10)
            continue;
        mod = c[1] >> 6, rm = c[1] & 7;
        if (2 + (mod != 3 && rm == 4) + (mod == 1 ? 1 : mod == 2 || (mod == 0 && rm == 5)
                                                        || (mod == 0 && rm == 4 && n >= 3 && (c[2] & 7) == 5) ? 4 : 0)
            == n)
            return 1;
    }
    return 0;
}

/** Logs the return addresses on the stack from sp up, each once. */
static void crash_stack(const DWORD *sp)
{
    const DWORD *top = (const DWORD *)((NT_TIB *)NtCurrentTeb())->StackBase;
    DWORD seen[CRASH_STACK_HITS];
    int i, j, hits = 0;
    for (i = 0; i < CRASH_STACK_DWORDS && sp + i < top && hits < CRASH_STACK_HITS; i++) {
        for (j = 0; j < hits && seen[j] != sp[i]; j++)
            ;
        if (j == hits && crash_after_call((const unsigned char *)sp[i])
            && crash_where("crash: stack holds ", (const void *)sp[i], 1))
            seen[hits++] = sp[i];
    }
}

/** Logs the free address space, read now as well: a request that failed for want of it is a likely cause of the end. */
static void crash_space(void)
{
    if (!crash_line)
        return;
    char line[96];
    free_space_walk();
    crash_line(free_space_line(line), 0);
}

/** Copies the log as it stands to the crash log, replacing an older one. */
/* The log is still open for writing, so this open must share writing:
   https://learn.microsoft.com/en-us/windows/win32/fileio/creating-and-opening-files
   A stack overflow leaves the filter little stack, so the buffer is static:
   https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setthreadstackguarantee */
static void crash_keep_now(void)
{
    static LONG busy;
    static char buffer[4096];
    DWORD got, wrote;
    HANDLE from, to;
    if (!crash_line)
        return;
    if (crash_battle)
        crash_battle();
    if (InterlockedExchange(&busy, 1))
        return;
    if (crash_counts)
        crash_counts();
    from = CreateFileW(crash_log_path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, 0, OPEN_EXISTING, 0, 0);
    if (from != INVALID_HANDLE_VALUE) {
        to = CreateFileW(crash_copy_path, GENERIC_WRITE, FILE_SHARE_READ, 0, CREATE_ALWAYS, FILE_FLAG_OPEN_REPARSE_POINT, 0);
        if (to != INVALID_HANDLE_VALUE) {
            while (ReadFile(from, buffer, sizeof buffer, &got, 0) && got && WriteFile(to, buffer, got, &wrote, 0))
                ;
            CloseHandle(to);
        }
        CloseHandle(from);
    }
    InterlockedExchange(&busy, 0);
}

static LONG WINAPI crash_filter(EXCEPTION_POINTERS *e)
{
    static LONG once;
    const EXCEPTION_RECORD *r = e->ExceptionRecord;
    const CONTEXT *c = e->ContextRecord;
    if (!InterlockedExchange(&once, 1)) {
#ifdef WOZMOD_INCIDENT_H
        incident_fault(r);
#ifdef WOZMOD_PRIVATE_DUMP_H
        private_capture(e);
#endif
#endif
        crash_value("crash: exception", (unsigned int)r->ExceptionCode);
#ifndef WOZMOD_INCIDENT_H
        crash_value("crash: address", (unsigned int)r->ExceptionAddress);
#endif
        crash_where("crash: in ", r->ExceptionAddress, 0);
#ifndef WOZMOD_INCIDENT_H
        if (r->ExceptionCode == EXCEPTION_ACCESS_VIOLATION && r->NumberParameters >= 2)
            crash_value("crash: access (0 read, 1 write, 8 run)", (unsigned int)r->ExceptionInformation[0]),
                crash_value("crash: of address", (unsigned int)r->ExceptionInformation[1]);
        crash_value("crash: eax", c->Eax), crash_value("crash: ebx", c->Ebx), crash_value("crash: ecx", c->Ecx);
        crash_value("crash: edx", c->Edx), crash_value("crash: esi", c->Esi), crash_value("crash: edi", c->Edi);
        crash_value("crash: ebp", c->Ebp), crash_value("crash: esp", c->Esp), crash_value("crash: eip", c->Eip);
#endif
        crash_stack((const DWORD *)c->Esp);
        crash_space();
        crash_keep_now();
    }
    return crash_before ? crash_before(e) : EXCEPTION_CONTINUE_SEARCH;
}

/** Takes the place of SetUnhandledExceptionFilter in the game's import table. */
/* The game's C runtime sets a filter at start-up that does not call the one before it (0x6AEF3A), so it goes after
   ours. It sets NULL to end the run itself, with no exception to follow (0x69CC19, 0x6A4784, 0x6A6983). */
static inline LPTOP_LEVEL_EXCEPTION_FILTER WINAPI crash_set_filter(LPTOP_LEVEL_EXCEPTION_FILTER filter)
{
    LPTOP_LEVEL_EXCEPTION_FILTER was = crash_before;
    if (filter) {
        crash_before = filter;
        crash_set_real(crash_filter);
        return was;
    }
#ifdef WOZMOD_INCIDENT_H
    RECORD(15, RUNTIME_END, 1);
#endif
    if (crash_line)
        crash_line("crash: the C runtime is ending the run", 0);
    crash_where("crash: called from ", __builtin_return_address(0), 0);
    crash_stack((const DWORD *)__builtin_frame_address(0));
    crash_space();
    crash_keep_now();
    return crash_set_real(0);
}

/** Call at load, before the game's start-up. A crash is written through line, which must write to the log at log_path,
    and that log is then copied to crash_path. */
static inline void crash_watch(crash_line_fn line, const WCHAR *log_path, const WCHAR *crash_path)
{
    crash_line = line;
    if (line) {
        lstrcpynW(crash_log_path, log_path, MAX_PATH);
        lstrcpynW(crash_copy_path, crash_path, MAX_PATH);
    }
    crash_before = crash_set_real(crash_filter);
}

#endif
