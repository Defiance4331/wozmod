/** Render only recognised numeric fields. No game strings, file paths, log contents or dump bytes enter a report. */
static const char *const report_fields[] = {
    NULL, NULL,
    "system major minor build wine architecture processors",
    "adapter result vendor device driver1 driver2 driver3 driver4 refresh",
    "options japanese_text japanese_voice full_soldiers full_distance fov patched",
    "display width height mode fps_choice tick_rate vsync quality distant fog characters",
    "state scene mode stage tick prompt_family music effects events min_free largest_free_min",
    "team stage p1a p1b p1c p1_slot p2a p2b p2c p2_slot",
    "battle stage frames worst_frame_us worst_work_us worst_present_us late stalls peak_distant elapsed_s squads_on_field free_slots pool_slots",
    "exception code module offset access near_null thread",
    "exit reason events",
    "system-d3d9 timestamp image_size",
    "content major minor patch",
    "present frame returned result",
    "pad slot family mapped connected",
    "voice stage line cue english_override japanese",
    "graphics operation result",
    "settings scene row",
    "movie id route",
    "transition from to mode stage",
    "active stage p1_slot p2_slot tick",
    "stall stage duration_us",
    "termination runtime",
    "menu input_site_rva",
    "pose player action actor motion_loaded tick",
    "load stage map",
    "candidate module rva",
    "prompt family",
    "line_loaded stage line tick",
    "last_graphics_failure operation result frame",
    "setting key value height mode",
};

static int complete_row(const struct incident_record *r, DWORD kind)
{
    return r->kind == kind && r->sequence && r->sequence == r->complete;
}

static int valid_run(const struct incident_record *r)
{
    return complete_row(r, RUN) && r->sequence == 1 && (r->fields[0] == 0x574f5a01 || r->fields[0] == INCIDENT_MAGIC);
}

static int run_result(const struct incident_record *r)
{
    if (complete_row(r + FAULT - 1, FAULT))
        return FAULT;
    if (complete_row(r + 15, RUNTIME_END))
        return RUNTIME_END;
    return complete_row(r + CLOSED - 1, CLOSED) ? CLOSED : 0;
}

static const char *scene_label(DWORD scene)
{
    switch (scene) {
    case 0: return "Menus";
    case 1: return "Loading";
    case 2: return "Battle";
    case 3: return "Leaving battle";
    case 6: return "Battle event";
    case 7: return "Pause menu";
    case 10: return "Results / post-battle menus";
    default: return "Scene";
    }
}

static int report_path(WCHAR *out, const WCHAR *leaf)
{
    path(out, L"reports");
    if (lstrlenW(out) + 1 + lstrlenW(leaf) >= MAX_PATH)
        return 0;
    lstrcatW(out, L"\\");
    lstrcatW(out, leaf);
    return 1;
}

static int write_report(const WCHAR *leaf, const char *data, DWORD size)
{
    WCHAR temp[MAX_PATH], target[MAX_PATH];
    if (!report_path(target, leaf) || !report_path(temp, L"writing.tmp"))
        return 0;
    DeleteFileW(temp);
    HANDLE file = CreateFileW(temp, GENERIC_WRITE, 0, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE)
        return 0;
    DWORD done;
    BOOL ok = WriteFile(file, data, size, &done, NULL) && done == size;
    CloseHandle(file);
    if (ok && MoveFileExW(temp, target, MOVEFILE_REPLACE_EXISTING))
        return 1;
    DeleteFileW(temp);
    return 0;
}

static int report_directory(const WCHAR *dir)
{
    CreateDirectoryW(dir, NULL);
    DWORD flags = GetFileAttributesW(dir);
    return flags != INVALID_FILE_ATTRIBUTES && (flags & FILE_ATTRIBUTE_DIRECTORY) &&
           !(flags & FILE_ATTRIBUTE_REPARSE_POINT);
}

static void report_guide(void)
{
    static const char guide[] =
        "HOW TO REPORT A BUG\r\n\r\n"
        "wozmod saves a small text report automatically, so you do not need to\r\n"
        "reproduce a bug or turn on logging first. Nothing is uploaded on its own.\r\n\r\n"
        "1. Get the report\r\n"
        "   - For most bugs, just close the game normally.\r\n"
        "   - After a crash, freeze, or force quit, open the game once more so\r\n"
        "     wozmod can finish saving the report. The main menu is far enough.\r\n\r\n"
        "2. Pick the right file in this folder\r\n"
        "   - latest.txt: the last session that closed normally or recovered\r\n"
        "   - last-crash.txt: the most recent crash\r\n"
        "   - last-unconfirmed-exit.txt: a sudden exit with no crash record\r\n"
        "   - history\\: your last eight reports, named by UTC start time\r\n"
        "   - If setup failed: %APPDATA%\\wozmod\\setup-failure.txt on Windows,\r\n"
        "     or ~/.config/wozmod/setup-failure.txt on Linux\r\n\r\n"
        "   Check the UTC start time near the top to make sure it is the right run.\r\n"
        "   The line below it tells you whether wozmod loaded properly.\r\n\r\n"
        "3. Open an issue\r\n"
        "   https://github.com/Defiance4331/wozmod/issues/new/choose\r\n"
        "   Choose Bug report, tell us what happened (one bug per issue), and\r\n"
        "   attach your .txt file. A screenshot or short clip helps for visual bugs.\r\n"
        "   No report file? Post anyway and mention what was missing.\r\n\r\n"
        "Issues are public. Glance over the file before sharing, and do not attach\r\n"
        "saves, game files, raw logs, or memory dumps. To leave out hardware or\r\n"
        "gameplay details, use Report a problem in wozmod-setup.\r\n\r\n"
        "Full guide:\r\n"
        "https://github.com/Defiance4331/wozmod/blob/main/docs/reporting-bugs.md\r\n";
    WCHAR dir[MAX_PATH];
    path(dir, L"reports");
    if (!report_directory(dir))
        return;
    write_report(L"HOW TO REPORT A BUG.txt", guide, sizeof guide - 1);
}

/** All formats and field names are constants. Each line fits in 512 bytes including twelve unsigned decimals. */
static char *detail_line(char *p, const struct incident_record *r)
{
    const DWORD *v = r->fields;
    p += wsprintfA(p, "+%ums ", r->elapsed);
    if (r->kind == FAULT) {
        const char *module = v[1] == 1 ? "game" : v[1] == 2 ? "proxy" : v[1] == 3 ? "system-d3d9" : "unknown";
        const char *access = v[3] == 0 ? "read" : v[3] == 1 ? "write" : v[3] == 8 ? "execute" : "unknown";
        return p + wsprintfA(p, "exception 0x%08x in %s +0x%x, %s%s, thread=%s\r\n", v[0], module, v[2], access,
                              v[4] == 1 ? " near null" : "", v[5] == 1 ? "game loop" : v[5] == 2 ? "other" : "unknown");
    }
    const char *label = report_fields[r->kind];
    for (unsigned field = 0; *label; field++) {
        if (field)
            *p++ = *label++;
        while (*label && *label != ' ')
            *p++ = *label++;
        if (!field)
            continue;
        *p++ = '=';
        if (v[field - 1] == MAXDWORD)
            *p++ = '?';
        else
            p += wsprintfA(p, "%u", v[field - 1]);
    }
    return p + wsprintfA(p, "\r\n");
}

static char *timeline_line(char *p, const struct incident_record *r)
{
    DWORD seconds = r->elapsed / 1000;
    const DWORD *v = r->fields;
    p += wsprintfA(p, "%02u:%02u:%02u  ", seconds / 3600, seconds / 60 % 60, seconds % 60);
    switch (r->kind) {
    case SCENE_CHANGE:
        p += wsprintfA(p, "%s (%u), mode %u", scene_label(v[1]), v[1], v[2]);
        if (v[3] != MAXDWORD)
            p += wsprintfA(p, ", stage %u", v[3]);
        break;
    case SETTING_CHANGE: {
        static const char *const settings[] = {"Japanese text", "Japanese voices", "Field of view (%)", "Frame rate",
            "VSync", "Full+ characters", "Full+ distance", "Display", "Camera fix"};
        if (v[0] == SET_DISPLAY)
            p += wsprintfA(p, "Display %u x %u, mode %u", v[1], v[2], v[3]);
        else if (v[0] == SET_FPS && !v[1])
            p += wsprintfA(p, "Frame rate set to monitor refresh");
        else if (v[0] < sizeof settings / sizeof *settings)
            p += wsprintfA(p, "%s set to %u", settings[v[0]], v[1]);
        else
            p += wsprintfA(p, "Setting %u set to %u", v[0], v[1]);
        break;
    }
    case CURSOR: p += wsprintfA(p, "Settings, row %u", v[1]); break;
    case MENU_SITE: p += wsprintfA(p, "Menu input"); break;
    case STAGE_LOAD: p += wsprintfA(p, "Loading stage %u, map %u", v[0], v[1]); break;
    case MOVIE: p += wsprintfA(p, "Movie %u", v[0]); break;
    case SWITCH_ACTOR: p += wsprintfA(p, "Active slots %u / %u, stage %u", v[1], v[2], v[0]); break;
    case PAD: p += wsprintfA(p, "Controller %u %s", v[0], v[3] ? "connected" : "disconnected"); break;
    case GRAPHICS: p += wsprintfA(p, "Graphics operation %u, result 0x%x", v[0], v[1]); break;
    }
    return p + wsprintfA(p, "\r\n");
}

static int history_name(const WCHAR *name)
{
    static const WCHAR pattern[] = L"run-########-######-###.txt";
    for (unsigned i = 0; pattern[i]; i++)
        if (pattern[i] == '#' ? name[i] < '0' || name[i] > '9' : name[i] != pattern[i])
            return 0;
    return !name[lstrlenW(pattern)];
}

static void prune_history(void)
{
    WCHAR pattern[MAX_PATH], oldest[MAX_PATH], file[MAX_PATH];
    if (!report_path(pattern, L"history\\run-*.txt"))
        return;
    for (;;) {
        WIN32_FIND_DATAW info;
        HANDLE search = FindFirstFileW(pattern, &info);
        if (search == INVALID_HANDLE_VALUE)
            return;
        unsigned count = 0;
        do {
            if (!(info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) &&
                history_name(info.cFileName)) {
                if (!count || lstrcmpW(info.cFileName, oldest) < 0)
                    lstrcpyW(oldest, info.cFileName);
                count++;
            }
        } while (FindNextFileW(search, &info));
        FindClose(search);
        WCHAR leaf[64];
        if (count <= 8)
            return;
        wsprintfW(leaf, L"history\\%s", oldest);
        if (!report_path(file, leaf) || !DeleteFileW(file))
            return;
    }
}

static int valid_slot(unsigned slot, const struct incident_record *r)
{
    if (!complete_row(r, r->kind))
        return 0;
    if (slot < INCIDENT_FIXED)
        return slot <= 12 ? r->kind == slot + 1 : (slot == 13 && r->kind == LAST_ERROR_ROW) ||
               (slot == 15 && r->kind == RUNTIME_END);
    if (slot < TIMELINE_START)
        return (r->kind >= PAD && r->kind <= SCRIPT_EVENT && r->kind != RUNTIME_END) || r->kind == SETTING_CHANGE;
    return timeline_kind(r->kind);
}

static char *report_section(char *p, const struct incident_record *run, unsigned start, unsigned end)
{
    const struct incident_record *ordered[HISTORY];
    unsigned count = 0, lost = 0;
    for (unsigned i = start; i < end; i++) {
        const struct incident_record *r = run + i;
        if (!valid_slot(i, r)) {
            lost += !!(r->sequence || r->complete);
            continue;
        }
        unsigned j = count++;
        while (j && (start == TIMELINE_START ? ordered[j - 1]->fields[11] > r->fields[11] :
                     ordered[j - 1]->sequence > r->sequence)) {
            ordered[j] = ordered[j - 1];
            j--;
        }
        ordered[j] = r;
    }
    DWORD next = 0;
    for (unsigned i = 0; i < count; i++) {
        const struct incident_record *r = ordered[i];
        if (start == TIMELINE_START) {
            if (r->fields[11] > next)
                p += wsprintfA(p, "... %u transitions omitted ...\r\n", r->fields[11] - next);
            next = r->fields[11] + 1;
            p = timeline_line(p, r);
        } else {
            p = detail_line(p, r);
        }
    }
    if (lost)
        p += wsprintfA(p, "Incomplete records skipped: %u\r\n", lost);
    return p;
}

/** Only at normal detach or on recovery, never in a fault handler or a frame hook. */
static int save_incident(const struct incident_record *run, int latest)
{
    WCHAR dir[MAX_PATH], leaf[128];
    if (!valid_run(run) || !report_directory(path(dir, L"reports")))
        return 0;
    const DWORD *h = run->fields;
    int result = run_result(run);
    static char text[RECORDS * 512 + 4096];
    char *p = text;
    p += wsprintfA(p, "%s\r\n", result == FAULT ? "Game crashed" : result == CLOSED ? "Game closed normally" :
                   result == RUNTIME_END ? "The runtime stopped the game" :
                   "Exit unconfirmed. The game may have been forced to close. No crash was recorded.");
    p += wsprintfA(p, "Started %04u-%02u-%02u %02u:%02u:%02u.%03u UTC\r\nwozmod %u.%u.%u | DLL checksum %08x\r\n",
                   h[5], h[6], h[7], h[8], h[9], h[10], h[11], h[1], h[2], h[3], h[4]);
    if (h[0] == INCIDENT_MAGIC && complete_row(run + 14, STARTUP_STATUS)) {
        const DWORD *v = run[14].fields;
        if (v[0] && v[0] <= sizeof phase_names / sizeof *phase_names)
            p += wsprintfA(p, "%s\r\n", phase_names[v[0] - 1]);
        for (unsigned i = 0; i < sizeof reason_names / sizeof *reason_names; i++)
            if (v[1] & (1u << i))
                p += wsprintfA(p, "%s\r\n", reason_names[i]);
        for (unsigned i = 0; i < sizeof feature_names / sizeof *feature_names; i++)
            if (v[2 + i / 32] & (1u << (i % 32)))
                p += wsprintfA(p, "Affected feature: %s\r\n", feature_names[i]);
        if (v[4])
            p += wsprintfA(p, "Missing files: %u\r\n", v[4]);
        if (v[5] && v[5] <= sizeof operation_names / sizeof *operation_names &&
            v[7] && v[7] <= sizeof group_names / sizeof *group_names)
            p += wsprintfA(p, "Patch failed: %s, %s (error %u)\r\n", group_names[v[7]-1], operation_names[v[5]-1], v[6]);
    } else
        p += wsprintfA(p, "Startup status unavailable\r\n");
    if (h[0] == INCIDENT_MAGIC && complete_row(run + WARNING_SLOT, WARNINGS_ROW) &&
        !((ULONGLONG)run[WARNING_SLOT].fields[0] >> (sizeof warning_names / sizeof *warning_names))) {
        const DWORD *v = run[WARNING_SLOT].fields;
        for (unsigned i = 0; i < sizeof warning_names / sizeof *warning_names; i++)
            if (v[0] & (1u << i))
                p += wsprintfA(p, "%s\r\n", warning_names[i]);
        if (v[1])
            p += wsprintfA(p, "Graphics error %u\r\n", v[1]);
    }
    if (result == FAULT)
        p = detail_line(p, run + FAULT - 1);
    DWORD events = complete_row(run + CLOSED - 1, CLOSED) ? run[CLOSED - 1].fields[1] : 0;
    if (complete_row(run + STATE - 1, STATE)) {
        const DWORD *s = run[STATE - 1].fields;
        p += wsprintfA(p, "Last recorded scene: %s (%u)", scene_label(s[0]), s[0]);
        if (s[2] != MAXDWORD)
            p += wsprintfA(p, ", stage %u", s[2]);
        p += wsprintfA(p, "\r\n");
        if (s[7] > events)
            events = s[7];
        const DWORD *team = run[TEAM - 1].fields;
        if (complete_row(run + TEAM - 1, TEAM) && team[0] == s[2])
            for (unsigned i = 1; i <= 5; i += 4) {
                DWORD slot = team[i + 3];
                if (slot < 3 && team[i + slot] < 96)
                    p += wsprintfA(p, "Player %u: character ID %u\r\n", i / 4 + 1, team[i + slot]);
            }
    }
    if (complete_row(run + DISPLAY - 1, DISPLAY)) {
        const DWORD *d = run[DISPLAY - 1].fields;
        p += wsprintfA(p, "Display settings: %u x %u\r\n", d[0], d[1]);
    }
    p += wsprintfA(p, "\r\nTimeline (elapsed)\r\n00:00:00  Startup\r\n");
    p = report_section(p, run, TIMELINE_START, WARNING_SLOT);
    if (result) {
        unsigned slot = result == RUNTIME_END ? 15 : result - 1;
        DWORD seconds = run[slot].elapsed / 1000;
        p += wsprintfA(p, "%02u:%02u:%02u  %s\r\n", seconds / 3600, seconds / 60 % 60, seconds % 60,
                       result == CLOSED ? "Normal exit" : result == FAULT ? "Crash" : "Runtime termination");
    }
    p += wsprintfA(p, "\r\nTechnical details\r\n");
    p = report_section(p, run, 1, 14);
    if (complete_row(run + 15, RUNTIME_END))
        p = detail_line(p, run + 15);
    p += wsprintfA(p, "\r\nRecent events (overwritten at least %u)\r\n", events > HISTORY ? events - HISTORY : 0);
    p = report_section(p, run, INCIDENT_FIXED, TIMELINE_START);
    int saved = !latest || write_report(L"latest.txt", text, p - text);
    if (result != CLOSED)
        saved &= write_report(result ? L"last-crash.txt" : L"last-unconfirmed-exit.txt", text, p - text);
    wsprintfW(leaf, L"history\\run-%04u%02u%02u-%02u%02u%02u-%03u.txt", h[5], h[6], h[7], h[8], h[9], h[10], h[11]);
    if (!history_name(leaf + 8) || !report_path(dir, L"history") || !report_directory(dir) ||
        !write_report(leaf, text, p - text))
        return 0;
    prune_history();
    return saved;
}
