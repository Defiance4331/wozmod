#ifndef WOZMOD_INCIDENT_H
#define WOZMOD_INCIDENT_H

enum incident_kind {
    RUN = 1, SYSTEM_INFO_ROW, CARD, OPTIONS, DISPLAY, STATE, TEAM, PERFORMANCE, FAULT, CLOSED, D3D_BUILD,
    CONTENT, FRAMES, PAD, VOICE, GRAPHICS, CURSOR, MOVIE, SCENE_CHANGE, SWITCH_ACTOR, STALL, RUNTIME_END,
    MENU_SITE, ACTION, STAGE_LOAD, CALLER, PROMPT, SCRIPT_EVENT, LAST_ERROR_ROW, SETTING_CHANGE, STARTUP_STATUS, WARNINGS_ROW
};
enum incident_setting {
    SET_TEXT, SET_VOICE, SET_FOV, SET_FPS, SET_VSYNC, SET_CHARACTERS, SET_DISTANCE, SET_DISPLAY, SET_CAMERA
};
enum { HISTORY = 256, INCIDENT_FIXED = 16, TIMELINE = 128, OPENING = 32,
       TIMELINE_START = INCIDENT_FIXED + HISTORY, WARNING_SLOT = TIMELINE_START + TIMELINE, RECORDS = WARNING_SLOT + 1 };
struct incident_record {
    DWORD sequence, elapsed, kind, fields[12], complete;
};
_Static_assert(sizeof(struct incident_record) == 64, "report record size");
static struct incident_record *records;
static LONG serial, history_count, milestones;
static DWORD started_at, pump_thread;
static HMODULE modules[4];
static DWORD module_sizes[4];

static int timeline_kind(unsigned kind)
{
    return kind == MENU_SITE || kind == CURSOR || kind == MOVIE || kind == SCENE_CHANGE ||
           kind == STAGE_LOAD || kind == SWITCH_ACTOR || kind == PAD || kind == GRAPHICS || kind == SETTING_CHANGE;
}

/** Keep the opening and the most recent transitions independently of the detailed event ring. */
static int milestone(const struct incident_record *event)
{
    static DWORD last_menu_second = MAXDWORD;
    if (event->kind == MENU_SITE) {
        DWORD second = event->elapsed / 1000;
        if (second == last_menu_second)
            return 0;
        last_menu_second = second;
    }
    if (event->kind == GRAPHICS)
        return FAILED((HRESULT)event->fields[1]);
    return timeline_kind(event->kind);
}

static void publish(unsigned slot, unsigned kind, const DWORD *fields, unsigned count)
{
    struct incident_record *r = records + slot;
    DWORD n = InterlockedIncrement(&serial);
    __atomic_store_n(&r->complete, 0, __ATOMIC_SEQ_CST);
    r->sequence = n;
    r->elapsed = GetTickCount() - started_at;
    r->kind = kind;
    for (unsigned i = 0; i < 12; i++)
        r->fields[i] = i < count ? fields[i] : 0;
    if (slot >= INCIDENT_FIXED && slot < TIMELINE_START && milestone(r)) {
        DWORD index = InterlockedIncrement(&milestones) - 1;
        DWORD at = index < OPENING ? index : OPENING + (index - OPENING) % (TIMELINE - OPENING);
        struct incident_record *entry = records + TIMELINE_START + at;
        __atomic_store_n(&entry->complete, 0, __ATOMIC_SEQ_CST);
        entry->sequence = n, entry->elapsed = r->elapsed, entry->kind = kind;
        for (unsigned i = 0; i < 11; i++)
            entry->fields[i] = r->fields[i];
        entry->fields[11] = index;
        __atomic_store_n(&entry->complete, n, __ATOMIC_RELEASE);
    }
    __atomic_store_n(&r->complete, n, __ATOMIC_RELEASE);
}

#define RECORD(slot, kind, ...) do { \
    const DWORD values[] = {__VA_ARGS__}; \
    _Static_assert(sizeof values <= 12 * sizeof(DWORD), "incident fields"); \
    if (records) publish(slot, kind, values, sizeof values / sizeof(DWORD)); \
} while (0)
#define SNAP(kind, ...) RECORD((kind) - 1, kind, __VA_ARGS__)
#define EVENT(kind, ...) RECORD(INCIDENT_FIXED + (InterlockedIncrement(&history_count) - 1) % HISTORY, kind, __VA_ARGS__)

static struct {
    DWORD reasons, features[2], missing, operation, error, group;
} startup_status;

static inline void startup_phase(DWORD phase)
{
    RECORD(14, STARTUP_STATUS, phase, startup_status.reasons, startup_status.features[0], startup_status.features[1],
           startup_status.missing, startup_status.operation, startup_status.error, startup_status.group);
}

static inline void startup_problem(DWORD reason)
{
    startup_status.reasons |= reason;
    startup_phase(PHASE_CHECKING);
}

static inline void incident_warning(DWORD flag)
{
    if (records && !(__atomic_load_n(&records[WARNING_SLOT].fields[0], __ATOMIC_RELAXED) & flag))
        InterlockedOr((LONG *)&records[WARNING_SLOT].fields[0], flag);
}

static inline void graphics_failure(DWORD error, DWORD flag)
{
    if (records)
        InterlockedExchange((LONG *)&records[WARNING_SLOT].fields[1], error);
    incident_warning(flag);
}

static void incident_module(unsigned id, HMODULE module)
{
    if (!module)
        return;
    const IMAGE_DOS_HEADER *dos = (const void *)module;
    const IMAGE_NT_HEADERS *nt = (const void *)((const BYTE *)module + dos->e_lfanew);
    modules[id] = module;
    module_sizes[id] = nt->OptionalHeader.SizeOfImage;
    if (id == 3)
        SNAP(D3D_BUILD, nt->FileHeader.TimeDateStamp, module_sizes[id]);
}

static unsigned incident_address(DWORD at, DWORD *offset)
{
    for (unsigned i = 1; i <= 3; i++)
        if (at - (DWORD)modules[i] < module_sizes[i]) {
            *offset = at - (DWORD)modules[i];
            return i;
        }
    return 0;
}

static void incident_fault(const EXCEPTION_RECORD *e)
{
    DWORD at = (DWORD)e->ExceptionAddress, id = 0, offset = 0, access = MAXDWORD, target = MAXDWORD;
    id = incident_address(at, &offset);
    if (e->ExceptionCode == EXCEPTION_ACCESS_VIOLATION && e->NumberParameters >= 2)
        access = e->ExceptionInformation[0], target = e->ExceptionInformation[1] < 65536;
    SNAP(FAULT, e->ExceptionCode, id, offset, access, target,
         !pump_thread ? 0 : GetCurrentThreadId() == pump_thread ? 1 : 2);
}

#include "incident_text.h"

static HANDLE session_claim = INVALID_HANDLE_VALUE;

static const WCHAR *const recovered_reports[] = {L"previous.bin", L"fault.bin", L"unfinished.bin"};
static const WCHAR *const pending_reports[] = {L"pending-close.bin", L"pending-fault.bin", L"pending-exit.bin"};

static int recording_type(int result)
{
    return result == CLOSED ? 0 : result == FAULT || result == RUNTIME_END ? 1 : 2;
}

/** Retry earlier failed exports before rotating this run. Only the current run can replace latest.txt. */
static int recover_recording(const WCHAR *name, int retry)
{
    static struct incident_record prior[RECORDS];
    HANDLE file = CreateFileW(name, GENERIC_READ, FILE_SHARE_READ, 0, OPEN_EXISTING,
                              FILE_FLAG_OPEN_REPARSE_POINT, 0);
    if (file == INVALID_HANDLE_VALUE)
        return GetLastError() == ERROR_FILE_NOT_FOUND;
    DWORD got, size = GetFileSize(file, NULL);
    int read = (size == sizeof prior || size == WARNING_SLOT * sizeof *records ||
                size == TIMELINE_START * sizeof *records) &&
               ReadFile(file, prior, size, &got, NULL) && got == size;
    CloseHandle(file);
    WCHAR target[MAX_PATH];
    if (!read || !valid_run(prior) || ((size == sizeof prior) != (prior[0].fields[0] == INCIDENT_MAGIC)))
        return retry < 0 && MoveFileExW(name, path(target, L"invalid-session.bin"), MOVEFILE_REPLACE_EXISTING);
    int result = run_result(prior), type = recording_type(result);
    if (retry >= 0 && type != retry)
        return 0;
    if (size >= WARNING_SLOT * sizeof *records && (result != CLOSED || !prior[CLOSED - 1].fields[2]) &&
        !save_incident(prior, retry < 0))
        return retry < 0 && MoveFileExW(name, path(target, pending_reports[type]), MOVEFILE_REPLACE_EXISTING);
    if (retry < 0 && GetFileAttributesW(path(target, pending_reports[type])) != INVALID_FILE_ATTRIBUTES)
        DeleteFileW(target);
    return MoveFileExW(name, path(target, recovered_reports[type]), MOVEFILE_REPLACE_EXISTING);
}

static int incident_open(HMODULE self)
{
    WCHAR name[MAX_PATH];
    path(name, L"");
    int length = lstrlenW(name);
    if (length) {
        name[length - 1] = 0;
        DWORD attrs = GetFileAttributesW(name);
        if (attrs == INVALID_FILE_ATTRIBUTES || (attrs & FILE_ATTRIBUTE_REPARSE_POINT))
            return 0;
    }
    session_claim = CreateFileW(path(name, L"session.lock"), GENERIC_WRITE | DELETE, 0, NULL, CREATE_NEW,
                                FILE_FLAG_DELETE_ON_CLOSE | FILE_FLAG_OPEN_REPARSE_POINT, NULL);
    if (session_claim == INVALID_HANDLE_VALUE)
        return 0;
    for (int i = 0; i < 3; i++)
        recover_recording(path(name, pending_reports[i]), i);
    if (!recover_recording(path(name, L"session.bin"), -1))
        return 1;
    HANDLE file = CreateFileW(name, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ, 0,
                       CREATE_NEW, FILE_ATTRIBUTE_NORMAL, 0);
    if (file == INVALID_HANDLE_VALUE)
        return 1;
    HANDLE mapping = CreateFileMappingW(file, 0, PAGE_READWRITE, 0, RECORDS * sizeof *records, 0);
    if (mapping) {
        records = MapViewOfFile(mapping, FILE_MAP_WRITE, 0, 0, 0);
        CloseHandle(mapping);
    }
    CloseHandle(file);
    started_at = GetTickCount();
    const IMAGE_DOS_HEADER *dos = (const void *)self;
    DWORD checksum = self ? ((const IMAGE_NT_HEADERS *)((const BYTE *)self + dos->e_lfanew))->OptionalHeader.CheckSum : 0;
    SYSTEMTIME time;
    GetSystemTime(&time);
    SNAP(RUN, INCIDENT_MAGIC, REPORT_VERSION, checksum, time.wYear, time.wMonth, time.wDay, time.wHour, time.wMinute,
         time.wSecond, time.wMilliseconds);
    RECORD(WARNING_SLOT, WARNINGS_ROW, 0);
    startup_phase(PHASE_CHECKING);
    if (records)
        report_guide();
    incident_module(1, GetModuleHandleW(0));
    incident_module(2, self);
    return 1;
}

static void incident_close(DWORD reason)
{
    SNAP(CLOSED, reason, history_count);
    if (records && run_result(records) == CLOSED && save_incident(records, 1))
        __atomic_store_n(&records[CLOSED - 1].fields[2], 1, __ATOMIC_RELEASE);
}
#endif
