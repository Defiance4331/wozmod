#ifndef RAW_ENABLED
#define RAW_ENABLED 1
#endif
/** Lines of runtime.log about the player's PC, and lines a fault may ask for in every frame but that are written once.
    The includer defines note_value, which logs a line with a number, or without one for 0. */
#ifndef WOZMOD_PC_LOG_H
#define WOZMOD_PC_LOG_H

#include <windows.h>
#include <cpuid.h>

#define NOTES_ONCE 24
static struct {
    const char *text;
    unsigned value;
} notes_given[NOTES_ONCE];
static unsigned notes_count;

/** 1 when a text, known by its address, comes with this value for the first time since notes_again. 0 later, and once
    NOTES_ONCE pairs have come. */
static int first_note(const char *text, unsigned value)
{
    unsigned i;
    for (i = 0; i < notes_count; i++)
        if (notes_given[i].text == text && notes_given[i].value == value)
            return 0;
    if (notes_count == NOTES_ONCE)
        return 0;
    notes_given[notes_count].text = text, notes_given[notes_count++].value = value;
    return 1;
}

/** Logs a line the first time it comes with this value. */
static void note_once(const char *text, unsigned value)
{
    if (RAW_ENABLED && first_note(text, value))
        note_value(text, value);
}

static inline void soldier_problem(const char *text, unsigned value)
{
#ifdef WOZMOD_INCIDENT_H
    incident_warning(WARNING_SOLDIERS);
#endif
    note_once(text, value);
}

/** Lets every line of note_once be written again: a Reset that worked gives the device a new start. */
static void notes_again(void)
{
    notes_count = 0;
}

/** Logs the height of a pose texture that Direct3D made, or refused with a negative result. */
static void note_pose_rows(unsigned rows, long result)
{
    static const char made[] = "distant soldiers: pose texture of %u rows",
                      refused[] = "distant soldiers: Direct3D refused a pose texture of %u rows";
    const char *text = result < 0 ? refused : made;
    char line[96];
#ifdef WOZMOD_INCIDENT_H
    if (result < 0)
        incident_warning(WARNING_SOLDIERS);
#endif
    if (!RAW_ENABLED || !first_note(text, rows))
        return;
    wsprintfA(line, text, rows);
    note_value(line, result < 0 ? (unsigned)result : 0);
}

/** The processor's name as it gives it itself, without the spaces around it; "unknown" where it gives none. */
static const char *processor_name(char name[49])
{
    unsigned *word = (unsigned *)name, i, n;
    lstrcpyA(name, "unknown");
    if (__get_cpuid_max(0x80000000, 0) < 0x80000004)
        return name;
    for (i = 0; i < 3; i++, word += 4)
        __cpuid(0x80000002 + i, word[0], word[1], word[2], word[3]);
    name[48] = 0;
    for (n = lstrlenA(name); n && name[n - 1] == ' '; n--)
        name[n - 1] = 0;
    while (*name == ' ')
        name++;
    return name;
}

/** Logs the Windows build and the processor. */
/* GetVersionEx answers Windows 8 to a program without a manifest that names a later one:
   https://learn.microsoft.com/en-us/windows/win32/api/sysinfoapi/nf-sysinfoapi-getversionexw */
static void note_system(void)
{
    HMODULE ntdll = GetModuleHandleW(L"ntdll.dll");
    LONG (WINAPI *get)(OSVERSIONINFOW *) = (LONG (WINAPI *)(OSVERSIONINFOW *))GetProcAddress(ntdll, "RtlGetVersion");
    const char *(__cdecl *wine)(void) = (const char *(__cdecl *)(void))GetProcAddress(ntdll, "wine_get_version");
    OSVERSIONINFOW windows = {sizeof windows};
    SYSTEM_INFO system;
    char line[160], name[49] __attribute__((aligned(4)));
    if (get)
        get(&windows);
    GetSystemInfo(&system);
#ifdef WOZMOD_INCIDENT_H
    SNAP(SYSTEM_INFO_ROW, windows.dwMajorVersion, windows.dwMinorVersion, windows.dwBuildNumber, !!wine,
         system.wProcessorArchitecture, system.dwNumberOfProcessors);
#endif
    if (!RAW_ENABLED)
        return;
    wsprintfA(line, "system: Windows %u.%u.%u%s%.20s", (unsigned)windows.dwMajorVersion, (unsigned)windows.dwMinorVersion,
              (unsigned)windows.dwBuildNumber, wine ? ", Wine " : "", wine ? wine() : "");
    note_value(line, 0);
    wsprintfA(line, "system: %s, %u logical processors", processor_name(name), (unsigned)system.dwNumberOfProcessors);
    note_value(line, 0);
}

/** D3DADAPTER_IDENTIFIER9, with the driver's version as its four words from the last to the first. */
struct card_identifier {
    char driver[512], description[512], device_name[32];
    unsigned short version[4];
    unsigned vendor, device, subsystem, revision, guid[4], whql;
};
_Static_assert(sizeof(struct card_identifier) == 1100, "Direct3D writes 1,100 bytes and the padding of its own type");

/** Logs the graphics card of an adapter of d3d, an IDirect3D9, and the monitor's refresh in Hz. Only the first call
    does. */
static void note_card(void *d3d, unsigned adapter, unsigned refresh)
{
    typedef long(__stdcall * identify_fn)(void *, unsigned, unsigned, void *);
    enum { GET_ADAPTER_IDENTIFIER = 5 };
    static int noted;
    union {
        struct card_identifier card;
        unsigned long long align[138];
    } id = {{{0}}};
    const struct card_identifier *card = &id.card;
    char line[160];
    long result;
    if (noted)
        return;
    noted = 1;
    result = ((identify_fn)(*(void ***)d3d)[GET_ADAPTER_IDENTIFIER])(d3d, adapter, 0, &id);
#ifdef WOZMOD_INCIDENT_H
    SNAP(CARD, result, card->vendor, card->device, card->version[3], card->version[2], card->version[1],
         card->version[0], refresh);
#endif
    if (!RAW_ENABLED)
        return;
    if (result < 0)
        note_value("graphics card: unknown,", (unsigned)result);
    else {
        wsprintfA(line, "graphics card: %.64s (%04X:%04X), driver %u.%u.%u.%u", card->description, card->vendor,
                  card->device, card->version[3], card->version[2], card->version[1], card->version[0]);
        note_value(line, 0);
    }
    wsprintfA(line, "monitor: %u Hz", refresh);
    note_value(line, 0);
}

#endif
