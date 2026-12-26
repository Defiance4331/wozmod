#ifndef WOZMOD_PRIVATE_DUMP_H
#define WOZMOD_PRIVATE_DUMP_H

#include <dbghelp.h>

static struct {
    HANDLE request, thread;
    MINIDUMP_EXCEPTION_INFORMATION fault;
    BOOL (WINAPI *write)(HANDLE, DWORD, HANDLE, MINIDUMP_TYPE, PMINIDUMP_EXCEPTION_INFORMATION,
                         PMINIDUMP_USER_STREAM_INFORMATION, PMINIDUMP_CALLBACK_INFORMATION);
    WCHAR destination[MAX_PATH];
} private_dump;

/* A damaged stack may prevent writing a dump from the faulting thread:
   https://learn.microsoft.com/en-us/windows/win32/api/minidumpapiset/nf-minidumpapiset-minidumpwritedump */
static DWORD WINAPI private_writer(void *unused)
{
    HANDLE out;
    if (WaitForSingleObject(private_dump.request, INFINITE) != WAIT_OBJECT_0)
        return 1;
    out = CreateFileW(private_dump.destination, GENERIC_WRITE, 0, 0, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, 0);
    if (out == INVALID_HANDLE_VALUE)
        return 1;
    BOOL ok = private_dump.write(GetCurrentProcess(), GetCurrentProcessId(), out,
                                 MiniDumpFilterModulePaths | MiniDumpFilterMemory | MiniDumpWithoutOptionalData,
                                 &private_dump.fault, 0, 0);
    CloseHandle(out);
    if (!ok)
        DeleteFileW(private_dump.destination);
    return !ok;
}

static void private_capture(EXCEPTION_POINTERS *e)
{
    if (!private_dump.thread || !e)
        return;
    private_dump.fault.ThreadId = GetCurrentThreadId();
    private_dump.fault.ExceptionPointers = e;
    if (SetEvent(private_dump.request))
        WaitForSingleObject(private_dump.thread, 5000);
}

static int private_prepare(void)
{
    WCHAR lib[MAX_PATH];
    DWORD n = GetSystemDirectoryW(lib, MAX_PATH);
    if (!n || n >= MAX_PATH - 14)
        return 0;
    lstrcatW(lib, L"\\dbghelp.dll");
    HMODULE module = LoadLibraryW(lib);
    if (!module || !(private_dump.write = (void *)GetProcAddress(module, "MiniDumpWriteDump")))
        return 0;
    private_dump.request = CreateEventW(NULL, FALSE, FALSE, NULL);
    if (private_dump.request)
        private_dump.thread = CreateThread(NULL, 0, private_writer, NULL, 0, NULL);
    return private_dump.thread != NULL;
}

static void private_offer(void)
{
    static LONG asked;
    WCHAR file[MAX_PATH];
    if (InterlockedExchange(&asked, 1))
        return;
    DWORD n = GetEnvironmentVariableW(L"LOCALAPPDATA", file, MAX_PATH);
    if (!n || n >= MAX_PATH - 32)
        return;
    lstrcpyW(file + n, L"\\wozmod\\request.once");
    if (!DeleteFileW(file))
        return;
    lstrcpyW(file + n, L"\\wozmod\\private.dmp");
    if (GetFileAttributesW(file) != INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(NULL, L"Move or delete the previous private.dmp before requesting another dump.",
                    L"wozmod", MB_OK | MB_ICONWARNING);
        return;
    }
    if (MessageBoxW(NULL, L"Save a private crash dump for this run only? It can contain personal information "
                    L"and game data. Never post it publicly. Nothing is uploaded. Delete it after debugging.\n\n"
                    L"Location: %LOCALAPPDATA%\\wozmod\\private.dmp", L"wozmod private diagnostics",
                    MB_YESNO | MB_DEFBUTTON2 | MB_ICONWARNING) != IDYES)
        return;
    lstrcpyW(private_dump.destination, file);
    if (!private_prepare())
        MessageBoxW(NULL, L"Private dumps are unavailable. Regular reports still work.", L"wozmod", MB_OK);
}
#endif
