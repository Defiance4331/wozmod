#ifndef WOZMOD_INCIDENT_H
#define WOZMOD_INCIDENT_H

enum incident_kind {
    RUN = 1, SYSTEM_INFO_ROW, CARD, OPTIONS, DISPLAY, STATE, TEAM, PERFORMANCE, FAULT, CLOSED, D3D_BUILD,
    CONTENT, FRAMES, PAD, VOICE, GRAPHICS, CURSOR, MOVIE, SCENE_CHANGE, SWITCH_ACTOR, STALL, RUNTIME_END,
    MENU_SITE, ACTION, STAGE_LOAD, CALLER, PROMPT, SCRIPT_EVENT, LAST_ERROR_ROW, SETTING_CHANGE
};
enum incident_setting {
    SET_TEXT, SET_VOICE, SET_FOV, SET_FPS, SET_VSYNC, SET_CHARACTERS, SET_DISTANCE, SET_DISPLAY, SET_CAMERA
};
enum { HISTORY = 256, INCIDENT_FIXED = 16, TIMELINE = 128, OPENING = 32,
       TIMELINE_START = INCIDENT_FIXED + HISTORY, RECORDS = TIMELINE_START + TIMELINE };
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
    if (slot >= INCIDENT_FIXED && milestone(r)) {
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

static void incident_open(HMODULE self)
{
    WCHAR name[MAX_PATH], old[MAX_PATH];
    HANDLE file = CreateFileW(path(name, L"session.bin"), GENERIC_READ, FILE_SHARE_READ, 0,
                              OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, 0);
    if (file != INVALID_HANDLE_VALUE) {
        static struct incident_record prior_run[RECORDS];
        DWORD got;
        DWORD size = GetFileSize(file, NULL);
        BOOL valid = (size == sizeof prior_run || size == TIMELINE_START * sizeof *records) &&
                     ReadFile(file, prior_run, size, &got, NULL) && got == size && valid_run(prior_run);
        CloseHandle(file);
        const WCHAR *prior = L"unfinished.bin";
        if (valid) {
            int result = run_result(prior_run);
            if (result == FAULT || result == RUNTIME_END)
                prior = L"fault.bin";
            else if (result == CLOSED)
                prior = L"previous.bin";
            if (size == sizeof prior_run && (result != CLOSED || !prior_run[CLOSED - 1].fields[2]))
                save_incident(prior_run);
        }
        if (!MoveFileExW(name, path(old, prior), MOVEFILE_REPLACE_EXISTING))
            return;
    }
    file = CreateFileW(name, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ, 0,
                       CREATE_NEW, FILE_ATTRIBUTE_NORMAL, 0);
    if (file == INVALID_HANDLE_VALUE)
        return;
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
    SNAP(RUN, 0x574f5a01, REPORT_VERSION, checksum, time.wYear, time.wMonth, time.wDay, time.wHour, time.wMinute,
         time.wSecond, time.wMilliseconds);
    if (records)
        report_guide();
    incident_module(1, GetModuleHandleW(0));
    incident_module(2, self);
}

static void incident_close(DWORD reason)
{
    SNAP(CLOSED, reason, history_count);
    if (records && run_result(records) == CLOSED && save_incident(records))
        __atomic_store_n(&records[CLOSED - 1].fields[2], 1, __ATOMIC_RELEASE);
}
#endif
