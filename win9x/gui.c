/* The Sloppy Doctor window for Windows 95, 98 and Me. The texts and the order of steps are the same
   as in ../sloppydoctor/gui.py. Drive work runs in a second thread, one job at a time. */
#include "sd.h"
#include <commctrl.h>
#include <commdlg.h>
#include <process.h>
#include <shellapi.h>
#include <shlobj.h>
#include "gui.h"
#include "store.h"
#include "version.h"

enum {
    ID_DRIVE = 100, ID_FORMAT, ID_TRIES, ID_THOROUGH, ID_TABS, ID_LISTS, ID_MAP, ID_BAD, ID_FILES, ID_BEFORE,
    ID_AFTER, ID_MAP_A, ID_MAP_B, ID_CHANGES, ID_FILE_CHANGES,
    CMD_SCAN = 200, CMD_RESCUE, CMD_REPAIR, CMD_SECTORS, CMD_FORCE, CMD_FORMAT, CMD_STOP, CMD_RESET, CMD_EXIT,
    CMD_READ, CMD_WRITE, CMD_OPEN, CMD_SAVE, CMD_EXTRACT,
    CMD_GOOD, CMD_ALL, CMD_SIDE0, CMD_SIDE1, CMD_INVERT, CMD_NONE,
    CMD_DISK, CMD_GRID, CMD_IN, CMD_OUT, CMD_WHOLE, CMD_ENGLISH, CMD_POLISH, CMD_ABOUT,
    WM_PROGRESS = WM_APP, WM_LIVE, WM_DONE
};
#define WHEEL 0x020A                    /* WM_MOUSEWHEEL came with Windows 98 */
#define BUTTONS 7

HFONT font_normal, font_bold, font_small;
static HINSTANCE instance;
static HWND window, bar_labels[3], drive_box, format_box, tries_edit, tries_spin, thorough, reset_button;
static HWND buttons[BUTTONS], tabs, headline, legend, map, lists, bad_list, file_list, hint;
static HWND cmp_label[2], cmp_box[2], cmp_map[2], cmp_text, cmp_legend, change_list, file_changes, log_box, status_bar, meter;

static struct {
    Scan *scan, *live, *shown[2];       /* the current scan, the one being filled in, the compared ones */
    Scan empty;                         /* on the map when there is no scan; has no contents */
    Fat *vol, *shown_vol[2];
    BYTE state[MAX_SECTORS], change[MAX_SECTORS];
    SimDrive *demo;
    char letters[26];
    int drives, busy, writing, closing, round_view, filling, line;
    char (*entries)[160];
    int entry_count, wrong, changes, files, file_rows;
    short wrong_lba[MAX_SECTORS], change_lba[MAX_SECTORS], *file_index;
    FileChange *file_change;
    char self_test[MAX_PATH];
} G;

/* What the job in the second thread works on. */
static struct {
    void (*run)(void), (*done)(void);
    char letter;                        /* 0 = the simulated disk */
    int forced, tries, passes, found, low, times, image_format, fs_failed, saved, picked, detect, renewed, part;
    enum { DONE, STOPPED, OTHER_FORMAT } outcome;
    Geo geo;
    Scan *in, *base, *out;
    Options opt;
    BYTE only[MAX_SECTORS], pool[MAX_SECTORS], dropped[MAX_SECTORS];
    Report *report;
    Layout layout;
    BYTE *image;
    char path[MAX_PATH], problem[TEXT_SIZE];
} W;

static CRITICAL_SECTION guard;
static char progress_text[400];
static int progress_part, progress_sent;

/* ---- small helpers */

static int message(const char *text, UINT style)
{
    if (G.self_test[0]) return IDCANCEL;
    return MessageBoxA(GetActiveWindow() ? GetActiveWindow() : window, text, APP, style);
}

static void log_line(const char *text)
{
    int length = GetWindowTextLengthA(log_box);
    const char *p;
    char *out, *q;
    if (length > 25000) {                       /* an edit control holds 30000 characters */
        SendMessageA(log_box, EM_SETSEL, 0, 10000);
        SendMessageA(log_box, EM_REPLACESEL, FALSE, (LPARAM)"");
        length = GetWindowTextLengthA(log_box);
    }
    if (!(out = q = malloc(strlen(text) * 2 + 3))) return;
    for (p = text; *p; p++) {
        if (*p == '\n') *q++ = '\r';
        *q++ = *p;
    }
    strcpy(q, "\r\n");
    SendMessageA(log_box, EM_SETSEL, length, length);
    SendMessageA(log_box, EM_REPLACESEL, FALSE, (LPARAM)out);
    free(out);
}

static void say_status(const char *text) { SendMessageA(status_bar, SB_SETTEXTA, 0, (LPARAM)text); }

static int text_width(HFONT font, const char *text)
{
    HDC dc = GetDC(window);
    HGDIOBJ old = SelectObject(dc, font);
    SIZE size;
    GetTextExtentPoint32A(dc, text, strlen(text), &size);
    SelectObject(dc, old);
    ReleaseDC(window, dc);
    return size.cx;
}

static HWND control(const char *kind, DWORD style, int id, HWND parent)
{
    HWND h = CreateWindowExA(!strcmp(kind, "EDIT") || !strcmp(kind, WC_LISTVIEWA) || !strcmp(kind, "SDMap") ? WS_EX_CLIENTEDGE : 0,
                             kind, "", WS_CHILD | style, 0, 0, 10, 10, parent, (HMENU)id, instance, NULL);
    SendMessageA(h, WM_SETFONT, (WPARAM)font_normal, 0);
    return h;
}

static void set_text(HWND h, const char *text)
{
    char old[600];
    GetWindowTextA(h, old, sizeof old);
    if (strcmp(old, text)) SetWindowTextA(h, text);         /* avoids flicker */
}

static int tries(void)
{
    char text[12];
    int n;
    GetWindowTextA(tries_edit, text, sizeof text);
    n = atoi(text);
    return n < 1 ? 3 : min(n, 50);
}

static char chosen_drive(void)
{
    int i = SendMessageA(drive_box, CB_GETCURSEL, 0, 0);
    return i >= 0 && i < G.drives ? G.letters[i] : 0;
}

/* ---- lists */

static HWND list(int id, HWND parent)
{
    HWND h = control(WC_LISTVIEWA, WS_TABSTOP | LVS_REPORT | LVS_SHOWSELALWAYS | LVS_NOSORTHEADER, id, parent);
    SendMessageA(h, 0x1036, 0x20, 0x20);        /* full row selection, ignored by the first comctl32 */
    return h;
}

static void column(HWND h, int index, const char *name, int width)
{
    LVCOLUMNA c;
    char old[100];
    memset(&c, 0, sizeof c);
    c.mask = LVCF_TEXT;
    c.pszText = old;
    c.cchTextMax = sizeof old;
    if (SendMessageA(h, LVM_GETCOLUMNA, index, (LPARAM)&c)) {
        c.pszText = (char *)name;
        SendMessageA(h, LVM_SETCOLUMNA, index, (LPARAM)&c);
        return;
    }
    c.mask = LVCF_TEXT | LVCF_WIDTH | LVCF_SUBITEM;
    c.pszText = (char *)name;
    c.cx = width;
    c.iSubItem = index;
    SendMessageA(h, LVM_INSERTCOLUMNA, index, (LPARAM)&c);
}

/* Rows only remember their number; the texts are produced when a row is drawn. */
static void rows(HWND h, int columns, int count)
{
    LVITEMA item;
    int i, k;
    G.filling++;
    SendMessageA(h, WM_SETREDRAW, FALSE, 0);
    SendMessageA(h, LVM_DELETEALLITEMS, 0, 0);
    SendMessageA(h, LVM_SETITEMCOUNT, count, 0);
    for (i = 0; i < count; i++) {
        memset(&item, 0, sizeof item);
        item.mask = LVIF_TEXT | LVIF_PARAM;
        item.iItem = i;
        item.lParam = i;
        item.pszText = LPSTR_TEXTCALLBACKA;
        SendMessageA(h, LVM_INSERTITEMA, 0, (LPARAM)&item);
        item.mask = LVIF_TEXT;
        for (k = 1; k < columns; k++) {
            item.iSubItem = k;
            SendMessageA(h, LVM_SETITEMA, 0, (LPARAM)&item);
        }
    }
    SendMessageA(h, WM_SETREDRAW, TRUE, 0);
    InvalidateRect(h, NULL, TRUE);
    G.filling--;
}

static void place_text(const Geo *g, int lba, char *out)
{
    sprintf(out, "%d / %d / %d", lba / g->spt / g->heads, lba / g->spt % g->heads, lba % g->spt + 1);
}

static void cell_text(int id, int row, int col, char *out, int size)
{
    out[0] = 0;
    if (id == ID_BAD && row < G.wrong) {
        int lba = G.wrong_lba[row];
        if (col == 0) put(out, size, "{0}", N(lba));
        if (col == 1) place_text(&G.scan->geo, lba, out);
        if (col == 2) put(out, size, "{0}", T(STATE_NAME[G.state[lba]]));
        if (col == 3) put(out, size, "{0}", N(G.scan->tries[lba]));
        if (col == 4 && G.scan->error[lba]) error_text(G.scan->error[lba], out, size);
        if (col == 5 && G.vol) fat_describe(G.vol, lba, out, size);
    } else if (id == ID_FILES && row < G.files) {
        const File *file = &G.vol->file[G.file_index[row]];
        if (col == 0) put(out, size, "{0}", file->path);
        if (col == 1) {
            char digits[16];
            int i, n;
            sprintf(digits, "%lu", file->size);
            for (n = strlen(digits), i = 0; i < n; i++) {
                if (i && (n - i) % 3 == 0) add(out, size, " ");
                sprintf(out + strlen(out), "%c", digits[i]);
            }
        }
        if (col == 2) describe_file(G.scan, G.vol, file, out, size);
    } else if (id == ID_CHANGES && row < G.changes) {
        int lba = G.change_lba[row];
        if (col == 0) {
            sprintf(out, "%d  (", lba);
            place_text(&G.shown[0]->geo, lba, out + strlen(out));
            strcat(out, ")");
        }
        if (col == 1) put(out, size, "{0}", T(CHANGE_NAME[G.change[lba]]));
        if (col == 2 && G.shown_vol[1]) fat_describe(G.shown_vol[1], lba, out, size);
    } else if (id == ID_FILE_CHANGES && row < G.file_rows) {
        const FileChange *f = &G.file_change[row];
        put(out, size, "{0}", col == 0 ? f->path : col == 1 ? f->before : col == 2 ? f->after : f->verdict);
    }
}

static int next_selected(HWND h, int from) { return SendMessageA(h, LVM_GETNEXTITEM, from, LVNI_SELECTED); }

/* ---- state of the buttons */

/* What the map shows: the current scan or an empty disk. */
static const Scan *mapped(void) { return G.scan ? G.scan : &G.empty; }

/* Selected sectors that are bad, weak or not read yet: force mode does not need a scan. */
static int selected_to_force(BYTE *out)
{
    const BYTE *mark = map_marks(map);
    int i, n = 0;
    if (out) memset(out, 0, MAX_SECTORS);
    for (i = 0; i < TOTAL(mapped()->geo); i++) {
        if (!mark[i] || mapped()->status[i] == OK) continue;
        if (out) out[i] = 1;
        n++;
    }
    return n;
}

/* Selected sectors that need repair, without those marked as unusable. */
static int selected_problems(BYTE *out)
{
    const BYTE *mark = map_marks(map);
    int i, n = 0;
    if (out) memset(out, 0, MAX_SECTORS);
    for (i = 0; G.scan && i < TOTAL(G.scan->geo); i++) {
        if (!mark[i] || (G.scan->status[i] != WEAK && G.scan->status[i] != BAD)) continue;
        if (G.vol && fat_is_retired(G.vol, i)) continue;
        if (out) out[i] = 1;
        n++;
    }
    return n;
}

static void enable_command(int id, int on)
{
    EnableMenuItem(GetMenu(window), id, MF_BYCOMMAND | (on ? MF_ENABLED : MF_GRAYED));
}

static void place_buttons(void)
{
    static const int LAST = BUTTONS - 1;        /* "Stop" sits on the right */
    char text[100];
    int width[BUTTONS], i, sum = 0, pad = 20, x = 8, y = G.line + 22, h = G.line + 11;
    RECT r;
    GetClientRect(window, &r);
    for (i = 0; i < BUTTONS; i++) {
        GetWindowTextA(buttons[i], text, sizeof text);
        sum += width[i] = text_width(font_normal, text);
    }
    if (sum + BUTTONS * (pad + 5) > r.right - 16) pad = max(6, (r.right - 16 - sum) / BUTTONS - 4);
    for (i = 0; i < LAST; i++) {
        MoveWindow(buttons[i], x, y, width[i] + pad, h, TRUE);
        x += width[i] + pad + 4;
    }
    MoveWindow(buttons[LAST], max(x, r.right - 8 - width[LAST] - pad), y, width[LAST] + pad, h, TRUE);
}

static void update_buttons(void)
{
    int idle = !G.busy, ready = G.scan && idle, whole = ready && scan_complete(G.scan), i, n;
    int bad = G.scan ? scan_count(G.scan, BAD) : 0, damaged = whole && bad + scan_count(G.scan, WEAK) > 0;
    int picked = whole ? selected_problems(NULL) : 0, forced = idle ? selected_to_force(NULL) : 0;
    int pool = whole ? flags(map_marks(map)) : 0;
    int on[BUTTONS];
    char text[100];
    on[0] = idle; on[1] = ready && bad; on[2] = damaged; on[3] = picked > 0; on[4] = damaged || forced; on[5] = idle; on[6] = G.busy;
    put(text, sizeof text, picked ? T("Repair selected ({0})...") : T("Repair selected..."), N(picked));
    set_text(buttons[3], text);
    put(text, sizeof text, forced ? T("Force mode ({0})...") : T("Force mode..."), N(forced));
    set_text(buttons[4], text);
    put(text, sizeof text, pool ? T("Format FAT ({0})...") : T("Format FAT..."), N(pool));
    set_text(buttons[5], text);
    for (i = 0; i < BUTTONS; i++) {
        EnableWindow(buttons[i], on[i]);
        enable_command(CMD_SCAN + i, on[i]);
    }
    EnableWindow(reset_button, idle);
    for (n = CMD_READ; n <= CMD_OPEN; n++) enable_command(n, idle);
    enable_command(CMD_RESET, idle);
    enable_command(CMD_SAVE, ready);
    enable_command(CMD_EXTRACT, ready && G.vol);
    for (n = CMD_GOOD; n <= CMD_NONE; n++) enable_command(n, idle);
    enable_command(CMD_ENGLISH, idle);
    enable_command(CMD_POLISH, idle);
    place_buttons();
}

/* ---- showing a scan */

static void name_tab(HWND h, int index, const char *text)
{
    TCITEMA item;
    memset(&item, 0, sizeof item);
    item.mask = TCIF_TEXT;
    item.pszText = (char *)text;
    if (index < SendMessageA(h, TCM_GETITEMCOUNT, 0, 0)) SendMessageA(h, TCM_SETITEMA, index, (LPARAM)&item);
    else SendMessageA(h, TCM_INSERTITEMA, index, (LPARAM)&item);
}

/* Without a scan the map shows an empty disk, so that sectors can be selected for force mode. */
static void show_empty(Geo geo)
{
    map_show(map, NULL, NULL);
    G.empty.geo = geo;
    map_show(map, &G.empty, NULL);
}

/* Shows `scan` as the current one and takes it over. The same scan can be shown again. */
static void show_scan(Scan *scan)
{
    char text[600];
    int i;
    map_show(map, NULL, NULL);                  /* before anything it points to is released */
    if (scan != G.scan) scan_free(G.scan);
    fat_close(G.vol);
    free(G.file_index);
    G.scan = scan;
    G.vol = scan ? scan_volume(scan) : NULL;
    G.file_index = NULL;
    G.wrong = G.files = 0;
    if (scan) {
        looks(scan, G.vol, G.state);
        for (i = 0; i < TOTAL(scan->geo); i++) {
            int s = G.state[i];
            if (s == WEAK || s == BAD || s == LOST || (s == RETIRED && scan->status[i] != OK)) G.wrong_lba[G.wrong++] = (short)i;
        }
        if (G.vol && (G.file_index = malloc((G.vol->files + 1) * sizeof(short))) != NULL)
            for (i = 0; i < G.vol->files; i++)
                if (!G.vol->file[i].is_dir) G.file_index[G.files++] = (short)i;
    }
    i = SendMessageA(format_box, CB_GETCURSEL, 0, 0);
    if (scan) map_show(map, scan, G.vol);
    else show_empty(FORMATS[i > 0 ? i - 1 : 0]);
    legend_show(legend, scan ? G.state : NULL, scan ? TOTAL(scan->geo) : 0);
    rows(bad_list, 6, G.wrong);
    rows(file_list, 3, G.files);
    if (scan) describe_scan(scan, G.vol, text, sizeof text);
    else put(text, sizeof text, T("No scan"));
    set_text(headline, text);
    put(text, sizeof text, scan ? T("Bad sectors ({0})") : T("Bad sectors"), N(G.wrong));
    name_tab(lists, 0, text);
    update_buttons();
}

/* Marks on the list what is marked on the map. */
static void mirror_selection(void)
{
    const BYTE *mark = map_marks(map);
    LVITEMA item;
    int i, first = -1;
    G.filling++;
    for (i = 0; i < G.wrong; i++) {
        memset(&item, 0, sizeof item);
        item.stateMask = LVIS_SELECTED;
        item.state = mark[G.wrong_lba[i]] ? LVIS_SELECTED : 0;
        SendMessageA(bad_list, LVM_SETITEMSTATE, i, (LPARAM)&item);
        if (item.state && first < 0) first = i;
    }
    if (first >= 0) SendMessageA(bad_list, LVM_ENSUREVISIBLE, first, FALSE);
    G.filling--;
    update_buttons();
}

static void list_selected(int id)
{
    BYTE mark[MAX_SECTORS];
    int i = -1, k, n;
    memset(mark, 0, sizeof mark);
    if (id == ID_BAD) while ((i = next_selected(bad_list, i)) >= 0) mark[G.wrong_lba[i]] = 1;
    if (id == ID_FILES)
        while ((i = next_selected(file_list, i)) >= 0) {
            const File *file = &G.vol->file[G.file_index[i]];
            for (k = 0; k < file->clusters; k++)
                for (n = 0; n < G.vol->spc; n++) mark[fat_first(G.vol, file->cluster[k]) + n] = 1;
        }
    if (id == ID_CHANGES) {
        while ((i = next_selected(change_list, i)) >= 0) mark[G.change_lba[i]] = 1;
        map_mark(cmp_map[0], mark);
        map_mark(cmp_map[1], mark);
        return;
    }
    map_mark(map, mark);
    update_buttons();
}

static void pick(int command)
{
    BYTE mark[MAX_SECTORS];
    const BYTE *old = map_marks(map);
    int i, spt = mapped()->geo.spt;
    memset(mark, 0, sizeof mark);
    for (i = 0; i < TOTAL(mapped()->geo); i++)
        mark[i] = command == CMD_GOOD ? mapped()->status[i] == OK : command == CMD_ALL ? 1 :
                  command == CMD_SIDE0 ? i / spt % 2 == 0 : command == CMD_SIDE1 ? i / spt % 2 == 1 :
                  command == CMD_INVERT ? !old[i] : 0;
    map_mark(map, mark);
    mirror_selection();
}

/* ---- history and comparison */

static void refresh_history(void)
{
    char title[250], old[2][250];
    int i, k;
    for (k = 0; k < 2; k++) GetWindowTextA(cmp_box[k], old[k], sizeof old[k]);
    free(G.entries);
    G.entry_count = store_list(&G.entries);
    for (k = 0; k < 2; k++) {
        SendMessageA(cmp_box[k], CB_RESETCONTENT, 0, 0);
        for (i = 0; i < G.entry_count; i++) {
            history_title(G.entries[i], title, sizeof title);
            SendMessageA(cmp_box[k], CB_ADDSTRING, 0, (LPARAM)title);
        }
        if (old[k][0]) SendMessageA(cmp_box[k], CB_SELECTSTRING, (WPARAM)-1, (LPARAM)old[k]);
    }
}

static void clear_comparison(void)
{
    int k;
    for (k = 0; k < 2; k++) {
        map_show(cmp_map[k], NULL, NULL);
        scan_free(G.shown[k]);
        fat_close(G.shown_vol[k]);
        G.shown[k] = NULL;
        G.shown_vol[k] = NULL;
    }
    G.changes = G.file_rows = 0;
    free(G.file_change);
    G.file_change = NULL;
    rows(change_list, 3, 0);
    rows(file_changes, 4, 0);
    legend_show(cmp_legend, NULL, 0);
    set_text(cmp_text, T("Choose two scans to compare."));
}

static void show_comparison(void)
{
    static const BYTE ORDER[6] = {C_FIXED, C_LOST, C_RETIRED, C_STILL, C_WORSE, C_CHANGED};
    char text[400], parts[400];
    BYTE state[MAX_SECTORS];
    int k, i, count[C_KINDS], picked[2];
    for (k = 0; k < 2; k++) picked[k] = SendMessageA(cmp_box[k], CB_GETCURSEL, 0, 0);
    clear_comparison();
    for (k = 0; k < 2; k++) {
        if (picked[k] < 0) continue;
        G.shown[k] = store_load(G.entries[picked[k]]);
        if (!G.shown[k]) {
            put(parts, sizeof parts, T("Damaged history entry: {0}"), G.entries[picked[k]]);
            put(text, sizeof text, T("Cannot compare: {0}"), parts);
            message(text, MB_ICONERROR);
            return;
        }
        G.shown_vol[k] = scan_volume(G.shown[k]);
        map_show(cmp_map[k], G.shown[k], G.shown_vol[k]);
    }
    if (!G.shown[0] || !G.shown[1]) return;
    if (!same_geo(G.shown[0]->geo, G.shown[1]->geo)) {
        put(text, sizeof text, T("Cannot compare: {0}"), T("These scans come from disks with different formats."));
        message(text, MB_ICONERROR);
        return;
    }
    compare(G.shown[0], G.shown_vol[0], G.shown[1], G.shown_vol[1], G.change);
    memset(count, 0, sizeof count);
    for (i = 0; i < TOTAL(G.shown[0]->geo); i++) {
        count[G.change[i]]++;
        if (G.change[i]) G.change_lba[G.changes++] = (short)i;
    }
    parts[0] = 0;
    for (i = 0; i < 6; i++)
        if (count[ORDER[i]]) add(parts, sizeof parts, parts[0] ? ", {0}: {1}" : "{0}: {1}", T(CHANGE_NAME[ORDER[i]]), N(count[ORDER[i]]));
    put(text, sizeof text, T("Sectors: {0}"), parts[0] ? parts : T("no differences"));
    set_text(cmp_text, text);
    G.file_change = compare_files(G.shown[0], G.shown_vol[0], G.shown[1], G.shown_vol[1], &G.file_rows);
    looks(G.shown[1], G.shown_vol[1], state);
    legend_show(cmp_legend, state, TOTAL(G.shown[1]->geo));
    rows(change_list, 3, G.changes);
    rows(file_changes, 4, G.file_rows);
    map_mark(cmp_map[0], G.change);
    map_mark(cmp_map[1], G.change);
}

static void show_page(int page);

static void select_comparison(const char *before, const char *after)
{
    int i;
    for (i = 0; i < G.entry_count; i++) {
        if (!strcmp(G.entries[i], before)) SendMessageA(cmp_box[0], CB_SETCURSEL, i, 0);
        if (!strcmp(G.entries[i], after)) SendMessageA(cmp_box[1], CB_SETCURSEL, i, 0);
    }
    show_page(1);
    show_comparison();
}

/* ---- jobs */

static void on_progress(int permille, const char *text, int first, int end)
{
    int send;
    EnterCriticalSection(&guard);
    progress_part = permille;
    lstrcpynA(progress_text, text, sizeof progress_text);
    send = !progress_sent;
    progress_sent = 1;
    LeaveCriticalSection(&guard);
    if (send) PostMessageA(window, WM_PROGRESS, 0, 0);
}

static void on_live(Scan *scan) { SendMessageA(window, WM_LIVE, 0, (LPARAM)scan); }

static unsigned __stdcall worker(void *unused)
{
    volatile int failed = 0;
    job.context[0] = 0;
    job.kind = E_NONE;
    job.from = 0;
    job.to = 1000;
    job.drive = NULL;
    if (setjmp(job.escape)) failed = 1;
    else W.run();
    if (job.drive) job.drive->close(job.drive);
    job.drive = NULL;
    PostMessageA(window, WM_DONE, failed, 0);
    return 0;
}

static void start_job(void (*run)(void), void (*done)(void), int writing)
{
    unsigned id;
    HANDLE thread;
    W.run = run;
    W.done = done;
    job.cancel = 0;
    G.writing = writing;
    G.busy = 1;
    update_buttons();
    thread = (HANDLE)_beginthreadex(NULL, 0, worker, NULL, 0, &id);
    if (!thread) { G.busy = 0; update_buttons(); return; }
    CloseHandle(thread);
}

static void prepare(void)               /* the settings that every job starts with */
{
    int f = SendMessageA(format_box, CB_GETCURSEL, 0, 0);
    scan_free(W.base == G.scan ? NULL : W.base);
    layout_free(&W.layout);
    free(W.report);
    free(W.image);
    memset(&W, 0, sizeof W);
    W.letter = chosen_drive();
    W.forced = f > 0;
    W.geo = FORMATS[f > 0 ? f - 1 : 0];
    W.tries = tries();
    W.passes = SendMessageA(thorough, BM_GETCHECK, 0, 0) ? 3 : 1;
    W.in = G.scan;
}

static void open_drive(int write, const Geo *geo)
{
    if (W.letter) job.drive = vwin32_open(W.letter, write);
    else {
        if (!G.demo) G.demo = demo_open();
        if (!G.demo) fatal(E_DRIVE, T("Not enough memory for the buffer."));
        if (G.self_test[0]) G.demo->speed = 0;
        job.drive = &G.demo->base;
    }
    if (geo) job.drive->set_geometry(job.drive, *geo);
}

/* Nothing may be written to a disk before its copy is safe. */
static void keep_copy(Scan *scan)
{
    char text[TEXT_SIZE];
    if (scan->name[0] || store_save(scan)) return;
    put(text, sizeof text, T("The scan could not be saved in {0}. Nothing was written to the disk."), history);
    fatal(E_DRIVE, text);
}

/* Replaces the scan that the job relies on with a copy of the disk that is up to date, and saves it to
   a file. Returns 0 when stopped. */
static int renew_copy(const Options *options)
{
    Scan *fresh = renew(W.in, options, W.tries);
    if (fresh) {
        W.renewed = scan_complete(W.in);
        if (W.in != G.scan) scan_free(W.in);
        W.in = fresh;
    }
    if (job.cancel) { W.outcome = STOPPED; return 0; }
    keep_copy(W.in);
    return 1;
}

/* After a job that wrote nothing or had to read parts of the disk again. Returns 1 when it was stopped. */
static int stopped_early(void)
{
    if (W.renewed) log_line(T("The system has changed something on this disk since the scan, so the changed parts were read "
                              "again."));
    if (W.outcome != STOPPED) return 0;
    show_scan(G.scan);
    refresh_history();
    say_status(T("Stopped. Nothing was written to the disk."));
    return 1;
}

/* Shows a scan that has just been made and notes it in the log. */
static void scanned(Scan *scan)
{
    char text[1200], line[600], path[MAX_PATH + 170];
    show_scan(scan);
    if (!scan_complete(scan) && !scan->name[0]) { say_status(T("Scan stopped. Repairing needs a complete scan.")); return; }
    if (!scan->name[0]) {
        put(text, sizeof text, T("The scan could not be saved in {0}. Check the free space."), history);
        log_line(text);
        message(text, MB_ICONWARNING);
        return;
    }
    refresh_history();
    GetWindowTextA(headline, line, sizeof line);
    sprintf(path, "%s\\%s.img", history, scan->name);
    put(text, sizeof text, T("{0}  {1} ({2}, {3}): {4}  Copy: {5}"), scan->created, T(scan->label), T(scan->source),
        format_name(scan->geo), line, path);
    log_line(text);
}

/* ---- scanning */

static void start_format(void);
static void save_image_to(const char *path);

static void scan_job(void)
{
    Geo geo = W.geo;
    open_drive(0, W.forced ? &W.geo : NULL);
    W.found = W.forced || detect_format(&geo);
    if (W.found) W.out = scan_disk(geo, W.tries, "Scan", W.passes, NULL, NULL);
    else if (job.cancel) W.out = scan_new(geo, "Scan", job.drive->name);
    else W.out = blank_scan(geo, job.drive->name);
    if (scan_complete(W.out)) store_save(W.out);
}

static void scan_done(void)
{
    char path[MAX_PATH];
    int readable;
    strcpy(path, W.path);
    scanned(W.out);
    readable = scan_count(G.scan, OK) + scan_count(G.scan, WEAK) > 0;
    if (!scan_complete(G.scan)) return;
    if (path[0] && readable) save_image_to(path);
    else if (!readable && message(T("Windows cannot read any sector of this disk.\n\nIt may be unformatted, demagnetized or "
                                    "from another system (such as an Amiga, a C64 or an old Mac). But it may also be a "
                                    "good disk with only the first sector damaged, because Windows 95, 98 and Me then "
                                    "refuse to read the rest. If it may hold anything you need, try to scan it on a newer "
                                    "Windows or on a Mac first.\n\nFormat it from scratch as FAT? Everything on it will "
                                    "be lost."), MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2) == IDYES) start_format();
}

static void start_scan(const char *target)
{
    prepare();
    if (target) strcpy(W.path, target);
    start_job(scan_job, scan_done, 0);
}

/* ---- dialogs: a column of texts and controls described by a table */

enum { D_TEXT, D_BOLD, D_RED, D_GRAY, D_CHECK, D_RADIO, D_NUMBER, D_LINE };
typedef struct {
    int kind;
    char *text;                 /* freed with the dialog */
    int *value, low, high;      /* D_RADIO: `low` is the value it stands for */
    int indent, lines;          /* lines: the least height, for texts that change */
    int off;                    /* disabled */
    HWND h, edit, spin;
} Item;

static struct {
    Item item[40];
    int count, ok, result, width, filling;
    HWND window, start, cancel;
    void (*refresh)(void);
} D;

static Item *put_item(int kind, const char *text, ...)
{
    Item *i = &D.item[D.count++];
    memset(i, 0, sizeof *i);
    i->kind = kind;
    i->text = strdup(text);
    return i;
}

static Item *option(int kind, const char *text, int *value)
{
    Item *i = put_item(kind, text);
    i->value = value;
    return i;
}

static void change_item(Item *i, const char *text)
{
    if (i->h) set_text(i->h, text);
    else { free(i->text); i->text = strdup(text); }
}

static void read_items(void)
{
    int k;
    char text[12];
    for (k = 0; k < D.count; k++) {
        Item *i = &D.item[k];
        if (i->kind == D_CHECK) *i->value = SendMessageA(i->h, BM_GETCHECK, 0, 0) == BST_CHECKED;
        if (i->kind == D_RADIO && SendMessageA(i->h, BM_GETCHECK, 0, 0) == BST_CHECKED) *i->value = i->low;
        if (i->kind == D_NUMBER) {
            GetWindowTextA(i->edit, text, sizeof text);
            *i->value = atoi(text);
            if (*i->value < i->low) *i->value = i->low;
            if (*i->value > i->high) *i->value = i->high;
        }
    }
}

static void apply_refresh(void)
{
    int k;
    if (D.filling) return;
    read_items();
    D.ok = 1;
    if (D.refresh) D.refresh();
    for (k = 0; k < D.count; k++) {
        EnableWindow(D.item[k].h, !D.item[k].off);
        if (D.item[k].edit) { EnableWindow(D.item[k].edit, !D.item[k].off); EnableWindow(D.item[k].spin, !D.item[k].off); }
    }
    EnableWindow(D.start, D.ok);
}

static LRESULT CALLBACK dialog_proc(HWND h, UINT msg, WPARAM wp, LPARAM lp)
{
    int k;
    switch (msg) {
    case WM_COMMAND:
        if (LOWORD(wp) == IDOK || LOWORD(wp) == IDCANCEL) {
            if (LOWORD(wp) == IDOK && !D.ok) return 0;
            read_items();
            D.result = LOWORD(wp);
        } else if (HIWORD(wp) == BN_CLICKED || HIWORD(wp) == EN_CHANGE) apply_refresh();
        return 0;
    case WM_CLOSE: D.result = IDCANCEL; return 0;
    case WM_CTLCOLORSTATIC:
        for (k = 0; k < D.count; k++)
            if (D.item[k].h == (HWND)lp && (D.item[k].kind == D_RED || D.item[k].kind == D_GRAY)) {
                SetTextColor((HDC)wp, D.item[k].kind == D_RED ? RGB(176, 0, 0) : GetSysColor(COLOR_GRAYTEXT));
                SetBkMode((HDC)wp, TRANSPARENT);
                return (LRESULT)GetSysColorBrush(COLOR_BTNFACE);
            }
        break;
    }
    return DefWindowProcA(h, msg, wp, lp);
}

static int text_height(const char *text, HFONT font, int width)
{
    RECT r;
    HDC dc = GetDC(window);
    HGDIOBJ old = SelectObject(dc, font);
    r.left = r.top = r.bottom = 0;
    r.right = width;
    DrawTextA(dc, text, -1, &r, DT_CALCRECT | DT_WORDBREAK | DT_NOPREFIX);
    SelectObject(dc, old);
    ReleaseDC(window, dc);
    return r.bottom;
}

/* Runs the dialog made of the items added since the last one. Returns 1 for the `ok` button. */
static int run_dialog(const char *title, const char *ok, void (*refresh)(void))
{
    int k, y = 12, width = 430, x = 14, h, w;
    RECT r;
    MSG msg;
    if (G.self_test[0]) width = 430;
    D.refresh = refresh;
    D.result = 0;
    D.filling = 1;
    D.window = CreateWindowExA(WS_EX_DLGMODALFRAME, "SDDialog", title, WS_POPUP | WS_CAPTION | WS_SYSMENU, 0, 0, 100, 100, window, NULL, instance, NULL);
    for (k = 0; k < D.count; k++) {
        Item *i = &D.item[k];
        HFONT font = i->kind == D_BOLD ? font_bold : font_normal;
        int left = x + i->indent, room = width - i->indent;
        if (i->kind == D_LINE) {
            i->h = CreateWindowExA(0, "STATIC", "", WS_CHILD | WS_VISIBLE | SS_ETCHEDHORZ, left, y + 2, room, 2, D.window, NULL, instance, NULL);
            y += 10;
        } else if (i->kind == D_CHECK || i->kind == D_RADIO) {
            DWORD style = i->kind == D_CHECK ? BS_AUTOCHECKBOX : BS_AUTORADIOBUTTON;
            h = text_height(i->text, font, room - 20) + 4;
            if (i->kind == D_RADIO && (!k || D.item[k - 1].kind != D_RADIO)) style |= WS_GROUP;
            i->h = CreateWindowExA(0, "BUTTON", i->text, WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_MULTILINE | style, left, y, room, h, D.window, (HMENU)(300 + k), instance, NULL);
            SendMessageA(i->h, BM_SETCHECK, i->kind == D_CHECK ? *i->value != 0 : *i->value == i->low, 0);
            y += h + 3;
        } else if (i->kind == D_NUMBER) {
            char digits[12];
            w = text_width(font, i->text);
            i->h = CreateWindowExA(0, "STATIC", i->text, WS_CHILD | WS_VISIBLE, left, y + 3, w, G.line + 2, D.window, NULL, instance, NULL);
            sprintf(digits, "%d", *i->value);
            i->edit = CreateWindowExA(WS_EX_CLIENTEDGE, "EDIT", digits, WS_CHILD | WS_VISIBLE | WS_TABSTOP | ES_NUMBER | ES_AUTOHSCROLL, left + w + 6, y, 50, G.line + 8, D.window, (HMENU)(300 + k), instance, NULL);
            i->spin = CreateWindowExA(0, UPDOWN_CLASSA, "", WS_CHILD | WS_VISIBLE | UDS_ALIGNRIGHT | UDS_SETBUDDYINT | UDS_ARROWKEYS | UDS_NOTHOUSANDS, 0, 0, 10, 10, D.window, NULL, instance, NULL);
            SendMessageA(i->spin, UDM_SETBUDDY, (WPARAM)i->edit, 0);
            SendMessageA(i->spin, UDM_SETRANGE, 0, MAKELONG(i->high, i->low));
            SendMessageA(i->spin, UDM_SETPOS, 0, *i->value);
            SendMessageA(i->edit, WM_SETFONT, (WPARAM)font, 0);
            y += G.line + 14;
        } else {
            h = max(text_height(i->text, font, room), i->lines * G.line);
            i->h = CreateWindowExA(0, "STATIC", i->text, WS_CHILD | WS_VISIBLE | SS_NOPREFIX, left, y, room, h + 1, D.window, NULL, instance, NULL);
            y += h + 6;
        }
        SendMessageA(i->h, WM_SETFONT, (WPARAM)font, 0);
    }
    y += 6;
    w = max(75, text_width(font_normal, ok) + 24);
    k = max(75, text_width(font_normal, T("Cancel")) + 24);
    D.start = CreateWindowExA(0, "BUTTON", ok, WS_CHILD | WS_VISIBLE | WS_TABSTOP | WS_GROUP | BS_DEFPUSHBUTTON, x + width - w - k - 8, y, w, G.line + 11, D.window, (HMENU)IDOK, instance, NULL);
    D.cancel = CreateWindowExA(0, "BUTTON", T("Cancel"), WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_PUSHBUTTON, x + width - k, y, k, G.line + 11, D.window, (HMENU)IDCANCEL, instance, NULL);
    SendMessageA(D.start, WM_SETFONT, (WPARAM)font_normal, 0);
    SendMessageA(D.cancel, WM_SETFONT, (WPARAM)font_normal, 0);
    D.filling = 0;
    apply_refresh();
    r.left = r.top = 0;
    r.right = width + 2 * x;
    r.bottom = y + G.line + 23;
    AdjustWindowRectEx(&r, WS_POPUP | WS_CAPTION | WS_SYSMENU, FALSE, WS_EX_DLGMODALFRAME);
    w = r.right - r.left;
    h = r.bottom - r.top;
    GetWindowRect(window, &r);
    SetWindowPos(D.window, NULL, max(0, (r.left + r.right - w) / 2), max(0, min((r.top + r.bottom - h) / 2, GetSystemMetrics(SM_CYSCREEN) - h - 30)), w, h, SWP_NOZORDER);
    EnableWindow(window, FALSE);
    ShowWindow(D.window, SW_SHOW);
    SetFocus(D.ok ? D.start : D.cancel);
    while (!D.result && GetMessageA(&msg, NULL, 0, 0) > 0)
        if (!IsDialogMessageA(D.window, &msg)) { TranslateMessage(&msg); DispatchMessageA(&msg); }
    EnableWindow(window, TRUE);
    DestroyWindow(D.window);
    SetActiveWindow(window);
    for (k = 0; k < D.count; k++) free(D.item[k].text);
    k = D.result == IDOK;
    memset(&D, 0, sizeof D);
    return k;
}

/* Up to four different descriptions of the given sectors, for the warnings about lost contents. */
static int name_losses(const Plan *plan, const BYTE *set, char *out, int size)
{
    char seen[4][MAX_PATH + 20], text[MAX_PATH + 20], last[MAX_PATH + 20];
    int i, k, n = 0, more = 0;
    out[0] = last[0] = 0;
    for (i = 0; plan->vol && i < TOTAL(plan->vol->geo); i++) {
        if (!set[i]) continue;
        fat_describe(plan->vol, i, text, sizeof text);
        for (k = 0; k < n && strcmp(seen[k], text); k++);
        if (k < n || !strcmp(last, text)) continue;
        strcpy(last, text);
        if (n < 4) {
            strcpy(seen[n], text);
            add(out, size, n++ ? ", {0}" : "{0}", text);
        } else more++;
    }
    if (more) add(out, size, T(" and {0} more"), N(more));
    return n;
}

/* The plan is made in the window thread, where fatal() has nowhere to go but here. */
static Plan the_plan;
static void plan_work(void *unused) { make_plan(G.scan, &the_plan); }
static int plan_ready(void)
{
    plan_free(&the_plan);
    job.context[0] = 0;
    if (!attempt(plan_work, NULL)) return 1;
    message(job.error, MB_ICONERROR);
    return 0;
}

/* ---- rescue */

static void rescue_job(void)
{
    W.out = scan_copy(W.in, "After rescue");
    on_live(W.out);
    open_drive(0, &W.in->geo);
    W.found = rescue(W.out, W.times);
    if (W.found) store_save(W.out);
}

static void rescue_done(void)
{
    char text[300];
    if (W.found) scanned(W.out);
    else { show_scan(G.scan); scan_free(W.out); }
    put(text, sizeof text, T("Recovered sectors: {0}.\nStill unreadable: {1}."), N(W.found), N(scan_count(G.scan, BAD)));
    message(text, MB_ICONINFORMATION);
}

static void start_rescue(void)
{
    static int passes;
    char text[800];
    passes = 10;
    put(text, sizeof text, T("Unread sectors: {0}. The program will try to read them many more times, moving the head in "
                             "from a different side each time. Nothing will be written to the disk.\n\nIt sometimes helps "
                             "to clean the drive head, or to take the disk out and put it back in, before another "
                             "attempt."), N(scan_count(G.scan, BAD)));
    put_item(D_TEXT, text);
    { Item *i = option(D_NUMBER, T("Number of passes:"), &passes); i->low = 1; i->high = 200; }
    if (!run_dialog(T("Rescue data"), T("Rescue"), NULL)) return;
    prepare();
    W.times = passes;
    start_job(rescue_job, rescue_done, 0);
}

/* ---- repair */

/* Whether everything that was read before the repair was also checked after it. */
static int all_checked(void)
{
    int i;
    for (i = 0; W.out && i < TOTAL(W.in->geo); i++)
        if (W.out->status[i] == UNREAD && W.in->status[i] != UNREAD) return 0;
    return W.out != NULL;
}

static void repair_job(void)
{
    Geo geo = W.in->geo;
    open_drive(1, W.detect ? NULL : &geo);
    if (!W.in->source[0]) strncpy(W.in->source, job.drive->name, sizeof W.in->source - 1);
    if (W.detect) {
        if (detect_format(&geo) && !same_geo(geo, W.in->geo)) {
            W.geo = geo;
            W.outcome = OTHER_FORMAT;
            return;
        }
        job.drive->set_geometry(job.drive, W.in->geo);
    }
    if (!renew_copy(&W.opt)) return;
    W.report = repair(W.in, &W.opt);
    if (W.report->cancelled && !W.opt.force) return;
    /* Force mode puts the contents back when stopped, so the result is worth showing. */
    job.cancel = 0;
    G.writing = 0;
    W.out = W.opt.only ? verify_sectors(W.in, W.report, W.only, W.tries) : verify(W.in, W.report, W.tries, W.passes);
    if (all_checked()) store_save(W.out);
}

static void repair_done(void)
{
    static char text[4000];
    char before[160];
    if (stopped_early()) return;
    if (W.outcome == OTHER_FORMAT) {            /* the sectors were selected on a map of other places */
        show_scan(NULL);
        show_empty(W.geo);
        put(text, sizeof text, T("This is a {0} disk, and the map showed a different format. Nothing was written. The map is "
                                 "right now, so select the sectors again."), format_name(W.geo));
        message(text, MB_ICONINFORMATION);
        return;
    }
    describe_report(W.report, &W.opt, text, sizeof text - 300);
    log_line(text);
    strcpy(before, W.in->name);
    if (!all_checked()) {
        show_scan(NULL);
        scan_free(W.out);
        add(text, sizeof text, T("\n\nWork was stopped before the result was checked. Scan the disk again."));
        message(text, MB_ICONWARNING);
        return;
    }
    scanned(W.out);
    if (G.scan->name[0]) select_comparison(before, G.scan->name);
    message(text, MB_ICONINFORMATION);
}

static void count_line(int count, const char *text)
{
    char line[300];
    if (!count) return;
    put(line, sizeof line, "{0}  {1}", N(count), text);
    put_item(D_TEXT, line)->indent = 8;
}

static Options asked;
static void start_repair(void)
{
    BYTE lost[MAX_SECTORS];
    char names[500], text[900];
    Item *over;
    int i;
    if (!plan_ready()) return;
    memset(&asked, 0, sizeof asked);
    asked.fix_weak = asked.allow_format = 1;
    put_item(D_BOLD, T("What the program will do with this disk"));
    count_line(the_plan.count[P_WEAK], T("weak sectors: contents are known and will be written again"));
    count_line(the_plan.count[P_FREE], T("bad sectors in free space: they held nothing"));
    count_line(the_plan.count[P_FROM_FAT], T("FAT sectors restored from the other copy"));
    count_line(the_plan.count[P_FROM_BOOT], T("boot sector replaced with a standard one"));
    count_line(the_plan.count[P_LOST], T("sectors with unrecovered contents: left alone by default"));
    count_line(the_plan.count[P_FAT_LOST], T("FAT sectors unreadable in both copies: left alone"));
    count_line(the_plan.count[P_RETIRED], T("sectors already marked as not used: left alone"));
    for (i = 0; i < MAX_SECTORS; i++) lost[i] = the_plan.kind[i] == P_LOST;
    if (name_losses(&the_plan, lost, names, sizeof names)) {
        put(text, sizeof text, T("Unrecovered contents affect: {0}."), names);
        put_item(D_RED, text);
    }
    put_item(D_LINE, "");
    option(D_CHECK, T("Refresh weak sectors"), &asked.fix_weak);
    option(D_CHECK, T("If rewriting does not help, format the track and restore its contents from the saved copy"), &asked.allow_format);
    option(D_CHECK, T("Mark permanently damaged areas as unusable and move their data to good ones"), &asked.mark_bad);
    over = option(D_CHECK, T("Also overwrite sectors with unrecovered contents (other hardware will not be able to recover "
                             "them later)"), &asked.overwrite_lost);
    over->off = !the_plan.count[P_LOST];
    put(text, sizeof text, T("A copy of the current state is saved in {0}. After the repair the program scans the disk again "
                             "and shows a comparison."), history);
    put_item(D_GRAY, text);
    plan_free(&the_plan);
    if (!run_dialog(T("Repair disk"), T("Repair"), NULL)) return;
    prepare();
    W.opt = asked;
    start_job(repair_job, repair_done, 1);
}

static int known_count;
static void sector_refresh(void) { D.ok = known_count || asked.overwrite_lost; }

static void start_sector_repair(void)
{
    BYTE picked[MAX_SECTORS];
    char what[MAX_PATH + 40], text[900];
    int count = selected_problems(picked), i, shown = 0, lost = 0, blocked = 0;
    Geo g = G.scan->geo;
    if (!count || !plan_ready()) return;
    memset(&asked, 0, sizeof asked);
    asked.fix_weak = 1;
    known_count = 0;
    put(text, sizeof text, T("Selected bad sectors: {0}"), N(count));
    put_item(D_BOLD, text);
    for (i = 0; i < TOTAL(g); i++) {
        int unknown = the_plan.kind[i] == P_LOST || the_plan.kind[i] == P_FAT_LOST;
        if (!picked[i]) continue;
        lost += the_plan.kind[i] == P_LOST;
        blocked += the_plan.kind[i] == P_FAT_LOST;
        known_count += !unknown;
        if (shown++ >= 10) continue;
        if (the_plan.vol) fat_describe(the_plan.vol, i, what, sizeof what);
        else put(what, sizeof what, T("contents unknown"));
        put(text, sizeof text, T("{0}  (cylinder {1}, side {2}, sector {3}): {4}{5}"), N(i), N(i / g.spt / g.heads),
            N(i / g.spt % g.heads), N(i % g.spt + 1), what, unknown ? T(", contents not recovered") : "");
        put_item(unknown ? D_RED : D_TEXT, text)->indent = 8;
    }
    if (count > 10) {
        put(text, sizeof text, T("and {0} more"), N(count - 10));
        put_item(D_TEXT, text)->indent = 8;
    }
    put_item(D_TEXT, T("The program will write only these sectors and check each of them three times. It will not format "
                       "anything."));
    if (blocked) {
        put(text, sizeof text, T("FAT sectors unreadable in both copies will be skipped: {0}."), N(blocked));
        put_item(D_RED, text);
    }
    put_item(D_LINE, "");
    if (lost) {
        put(text, sizeof text, T("Also overwrite sectors with unrecovered contents: {0} (their data will be lost)"), N(lost));
        option(D_CHECK, text, &asked.overwrite_lost);
    }
    option(D_CHECK, T("If rewriting does not help, mark these areas as unusable (this also changes the FAT)"), &asked.mark_bad);
    plan_free(&the_plan);
    if (!run_dialog(T("Repair selected sectors"), T("Repair"), sector_refresh)) return;
    prepare();
    W.opt = asked;
    memcpy(W.only, picked, sizeof W.only);
    W.opt.only = W.only;
    start_job(repair_job, repair_done, 1);
}

static Item *estimate_item;
static int force_tracks;
static void force_refresh(void)
{
    char text[100];
    int minutes = (asked.force * force_tracks * 8 + 30) / 60;
    put(text, sizeof text, T("about {0} min at most"), N(max(1, minutes)));
    change_item(estimate_item, text);
}

/* `scan` is NULL for the current one. An empty one will be filled in with the tracks that are needed. */
static void run_force(Scan *scan, const Options *options, const BYTE *only, int picked)
{
    prepare();
    if (scan) W.in = scan;
    W.opt = *options;
    memcpy(W.only, only, sizeof W.only);
    W.opt.only = W.only;
    W.picked = picked;
    W.detect = scan_count(W.in, UNREAD) == TOTAL(W.in->geo) && !(W.forced && same_geo(W.geo, W.in->geo));
    start_job(repair_job, repair_done, 1);
}

static void start_force(void)
{
    BYTE chosen[MAX_SECTORS], losing[MAX_SECTORS], track[MAX_TRACKS];
    char names[500], text[1000];
    const Scan *s = mapped();
    int count = selected_to_force(chosen), picked = count > 0, i, spt = s->geo.spt, total = TOTAL(s->geo);
    int whole = scan_complete(s);
    Options options;
    Item *item;
    plan_free(&the_plan);
    if (G.scan && !plan_ready()) return;
    memset(track, 0, sizeof track);
    if (!picked)
        for (i = 0; i < total; i++) count += chosen[i] = s->status[i] == BAD || s->status[i] == WEAK;
    for (i = 0; i < total; i++) if (chosen[i]) track[i / spt] = 1;
    for (force_tracks = 0, i = 0; i < MAX_TRACKS; i++) force_tracks += track[i];
    memset(losing, 0, sizeof losing);
    for (i = 0; i < total; i++)
        losing[i] = track[i / spt] && s->status[i] == BAD && (the_plan.kind[i] == P_LOST || the_plan.kind[i] == P_FAT_LOST);
    memset(&asked, 0, sizeof asked);
    asked.fix_weak = 1;
    asked.allow_format = whole;         /* without a full copy nothing could be restored if more were erased */
    asked.force = 30;
    put(text, sizeof text, !whole ? T("Selected sectors: {0}, tracks: {1}") : picked ? T("Selected bad sectors: {0}, tracks: {1}") :
        T("All bad sectors: {0}, tracks: {1}"), N(count), N(force_tracks));
    put_item(D_BOLD, text);
    if (!whole) put_item(D_TEXT, T("The disk was not scanned. The program will first read these tracks and save a copy of them, so "
                                   "only the sectors that cannot be read will lose their contents."));
    put(text, sizeof text, whole ? T("Each of these tracks will be formatted and overwritten with different bit patterns, {0} writes "
                                     "per round, until all its sectors hold data or the rounds run out. No sector will be marked as "
                                     "unusable.") :
        T("Each of these tracks will be overwritten with different bit patterns, {0} writes per round, until all its sectors hold "
          "data or the rounds run out. No sector will be marked as unusable."), "24");
    put_item(D_TEXT, text);
    put_item(D_TEXT, T("The other sectors of these tracks are restored from the saved copy at the end, even if you press "
                       "\"Stop\"."));
    if (flags(losing)) {
        put(text, sizeof text, T("Unread sectors with data: {0}. Their old contents will be lost"), N(flags(losing)));
        if (name_losses(&the_plan, losing, names, sizeof names)) add(text, sizeof text, " ({0})", names);
        add(text, sizeof text, ".");
        put_item(D_RED, text);
    }
    plan_free(&the_plan);
    item = option(D_NUMBER, T("Maximum rounds per track:"), &asked.force);
    item->low = 1;
    item->high = 500;
    estimate_item = put_item(D_GRAY, "");
    estimate_item->lines = 1;
    option(D_RADIO, T("All patterns (8)"), &asked.contrast);
    option(D_RADIO, T("Strong contrast only: AA / 00 / 55 / FF"), &asked.contrast)->low = 1;
    if (!whole) {
        option(D_CHECK, T("Also format these tracks (helps when the drive cannot find a sector)"), &asked.allow_format);
        put_item(D_GRAY, T("Some drives may erase other tracks while formatting, and without a scan there is no copy of them."));
    }
    if (!run_dialog(T("Force mode"), T("Bombard"), force_refresh)) return;
    options = asked;
    run_force(G.scan ? NULL : scan_new(s->geo, "Scan", ""), &options, chosen, picked);
}

/* The scan did not match the disk in the drive: offer to work on the selected sectors without it. */
static void force_other_disk(Geo geo, Options options, const BYTE *only)
{
    if (message(T("The disk in the drive is not the one that was scanned.\n\nRun force mode on the selected sectors anyway? The "
                  "program will first read their tracks and save a copy of them."),
                MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2) != IDYES) return;
    options.allow_format = 0;
    run_force(scan_new(geo, "Scan", ""), &options, only, 1);
}

/* ---- formatting */

static void pool_step(void *unused)
{
    format_pool(W.base ? W.base : W.in, W.pool, GetTickCount() * 2654435761u, &W.layout, W.dropped);
}

static void format_job(void)
{
    static const BYTE NONE[MAX_SECTORS];
    int i;
    Scan *base;
    Options options;
    memset(&options, 0, sizeof options);
    options.only = NONE;
    open_drive(1, &W.in->geo);
    if (scan_complete(W.in) && !renew_copy(&options)) return;
    base = W.in;
    if (W.low) {
        base = W.base = low_format(W.in, W.tries, W.times);
        for (i = 0; i < MAX_SECTORS; i++) W.pool[i] = W.pool[i] && base->status[i] == OK;
        if (attempt(pool_step, NULL)) {         /* the physical format is still worth showing */
            W.fs_failed = 1;
            strcpy(W.problem, job.error);
            store_save(base);
            return;
        }
    } else pool_step(NULL);
    G.writing = 0;
    W.out = verify_format(base, &W.layout, W.tries);
    if (scan_complete(W.out)) store_save(W.out);
}

static void format_done(void)
{
    char text[2000], list[400];
    int i, wrong = 0, retired = 0, times = W.times;
    if (stopped_early()) return;
    if (W.fs_failed) {
        put(text, sizeof text, T("The disk is physically formatted, but a file system could not be created on it.\n\n{0}"), W.problem);
        W.out = W.base;
        W.base = NULL;
        scanned(W.out);
        message(text, MB_ICONWARNING);
        return;
    }
    scanned(W.out);
    if (!scan_complete(G.scan)) return;
    for (i = 0; i < TOTAL(G.scan->geo); i++) retired += G.state[i] == RETIRED;
    put(text, sizeof text, T("The disk is formatted. Space for files: {0:.0f} KB, unused sectors: {1}."), N(W.layout.space / 2), N(retired));
    if (times) add(text, sizeof text, T(" Each track was refreshed with strong contrast, writes: {0}."), N(times));
    for (list[0] = 0, i = 0; i < MAX_SECTORS; i++)
        if (W.dropped[i]) add(list, sizeof list, list[0] ? ", {0}" : "{0}", N(i));
    if (list[0]) add(text, sizeof text, T("\n\nSectors that did not accept the FAT and were marked as unusable: {0}."), list);
    for (list[0] = 0, i = 0; i < TOTAL(G.scan->geo); i++)
        if (W.layout.system[i] && (G.scan->status[i] == BAD || memcmp(G.scan->data + i * SECTOR, W.layout.image + i * SECTOR, SECTOR))) {
            wrong++;
            add(list, sizeof list, list[0] ? ", {0}" : "{0}", N(i));
        }
    if (wrong) add(text, sizeof text, T("\n\nWarning: the check found errors in the system area (sectors {0}). Select sectors "
                                        "without them and format again."), list);
    log_line(text);
    message(text, wrong ? MB_ICONWARNING : MB_ICONINFORMATION);
}

static struct {
    Scan *scan;
    BYTE marked[MAX_SECTORS], faulty[MAX_SECTORS];
    int low, pound, writes, skip, good, whole;
    Item *low_item, *pound_item, *writes_item, *skip_item, *summary;
} F;

static void chosen_pool(BYTE *pool)
{
    int i;
    for (i = 0; i < MAX_SECTORS; i++) pool[i] = F.marked[i] && !(F.skip && F.faulty[i]);
}

static void format_refresh(void)
{
    char text[TEXT_SIZE];
    BYTE pool[MAX_SECTORS];
    Layout layout;
    int i, wasted = 0, zero;
    F.low_item->off = !F.good;
    F.pound_item->off = !F.low;
    F.writes_item->off = !F.low || !F.pound;
    if (F.skip_item) F.skip_item->off = F.low;
    if (F.low) {
        put(text, sizeof text, T("Every track gets new sectors, and the program checks all of them. The file system will use "
                                 "only those that hold data well"));
        add(text, sizeof text, F.whole ? "." : T(" and belong to the selection."));
        if (F.pound) add(text, sizeof text, T(" Before the check, each track is written {0} times with alternating AA / 00 / 55 "
                                              "/ FF patterns, which adds about {1} min."), N(F.writes),
                         N(((F.writes + 1) * TRACKS(F.scan->geo) * 3 / 10 + 30) / 60));
        change_item(F.summary, text);
        return;
    }
    chosen_pool(pool);
    zero = pool[0];
    pool[0] = 1;
    if (!pool_layout(F.scan->geo, pool, 0, &layout, text, sizeof text)) {
        change_item(F.summary, text);
        D.ok = 0;
        return;
    }
    put(text, sizeof text, T("Space for files: {0:.0f} KB. The FAT and the root directory will take sectors {1}-{2}."),
        N(layout.space / 2), N(layout.fat_start), N(layout.data_start - 1));
    for (i = 1; i < layout.fat_start; i++) wasted += pool[i];
    if (wasted) add(text, sizeof text, T(" Selected sectors before them ({0}) will not be used."), N(wasted));
    if (layout.nfats == 1) add(text, sizeof text, T(" Only one copy of the FAT fits in this selection instead of two."));
    if (layout.root_entries < standard_root(F.scan->geo))
        add(text, sizeof text, T(" The root directory will hold at most {0} entries, so use subfolders if you have many files."), N(layout.root_entries));
    if (!zero) add(text, sizeof text, T(" Sector 0 will be used too, because the system starts reading there."));
    change_item(F.summary, text);
    layout_free(&layout);
}

/* `scan` is the current scan, or an empty one when the user formats without scanning. */
static void format_dialog(Scan *scan)
{
    char text[TEXT_SIZE];
    int i, files = 0, faulty = 0, total = TOTAL(scan->geo), count, complete = scan_complete(scan);
    memset(&F, 0, sizeof F);
    F.scan = scan;
    if (scan == G.scan) memcpy(F.marked, map_marks(map), sizeof F.marked);
    if (!flags(F.marked)) memset(F.marked, 1, total);
    for (i = 0; i < total; i++)
        faulty += F.faulty[i] = F.marked[i] && (scan->status[i] == BAD || scan->status[i] == WEAK);
    count = flags(F.marked);
    F.whole = count == total;
    F.good = scan_count(scan, OK);
    F.low = !F.good || (F.whole && faulty);
    F.writes = 8;
    F.skip = 1;
    if (F.whole) put(text, sizeof text, T("Whole disk: {0}"), format_name(scan->geo));
    else put(text, sizeof text, T("Selected sectors: {0} of {1}"), N(count), N(total));
    put_item(D_BOLD, text);
    if (!F.whole) put_item(D_TEXT, T("The system will store files only in the selected sectors. The rest will be marked as unusable."));
    F.low_item = option(D_CHECK, T("First format the whole disk physically (from scratch, takes a few minutes)"), &F.low);
    F.pound_item = option(D_CHECK, T("Refresh the surface with strong contrast"), &F.pound);
    F.pound_item->indent = 20;
    F.writes_item = option(D_NUMBER, T("Writes per track:"), &F.writes);
    F.writes_item->indent = 40;
    F.writes_item->low = 1;
    F.writes_item->high = 200;
    if (faulty && F.good) {
        put(text, sizeof text, T("Skip sectors that are bad or weak now: {0}"), N(faulty));
        F.skip_item = option(D_CHECK, text, &F.skip);
    }
    F.summary = put_item(D_TEXT, "");
    F.summary->lines = 5;
    for (i = 0; G.vol && scan == G.scan && i < G.vol->files; i++) files += !G.vol->file[i].is_dir;
    if (!complete) put(text, sizeof text, T("The disk was not scanned, so there is no copy of it. Everything on it will be lost."));
    else if (!F.good) put(text, sizeof text, T("There will be no copy, because the drive cannot read anything from this disk. If it "
                                               "holds data from another computer, that data will be lost for good."));
    else {
        put(text, sizeof text, files ? T("All files on the disk will be erased ({0}). ") : T("The current contents of the disk will be erased. "), N(files));
        add(text, sizeof text, T("A copy of everything that could be read stays in {0}."), history);
    }
    put_item(D_RED, text);
    if (!run_dialog(T("Format as FAT"), T("Format"), format_refresh)) {
        if (scan != G.scan) scan_free(scan);
        return;
    }
    prepare();
    W.in = scan;
    W.low = F.low;
    W.times = F.low && F.pound ? F.writes : 0;
    if (F.low) memcpy(W.pool, F.marked, sizeof W.pool);
    else chosen_pool(W.pool);
    start_job(format_job, format_done, 1);
}

/* Without a scan the disk type is enough, because everything is created from scratch. */
static void type_job(void)
{
    Geo geo = W.geo;
    open_drive(0, NULL);
    if (!W.forced && !job.drive->geometry(job.drive, &geo)) geo = job.drive->largest;
    W.out = scan_new(geo, "Scan", job.drive->name);
}

static void type_done(void) { format_dialog(W.out); }

static void start_format(void)
{
    if (G.scan && scan_complete(G.scan)) { format_dialog(G.scan); return; }
    prepare();
    start_job(type_job, type_done, 0);
}

/* The scan did not match the disk in the drive: offer to format without it. */
static void format_other_disk(Geo geo, int times)
{
    if (message(T("The disk in the drive is not the one that was scanned.\n\nFormat it from scratch without scanning? "
                  "Everything on it will be lost, and there will be no copy."),
                MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2) != IDYES) return;
    prepare();
    W.in = scan_new(geo, "Scan", "");
    W.low = 1;
    W.times = times;
    memset(W.pool, 1, TOTAL(geo));
    start_job(format_job, format_done, 1);
}

/* ---- images and files */

static int ask_path(int save, const char *title, const char *folder, char *path)
{
    OPENFILENAMEA o;
    char filter[120];
    int n;
    memset(&o, 0, sizeof o);
    path[0] = 0;
    n = sprintf(filter, "%s (*.img, *.ima)", T("Raw disk image")) + 1;
    memcpy(filter + n, "*.img;*.ima\0", 13);
    o.lStructSize = 76;                         /* the size that Windows 95 knows */
    o.hwndOwner = window;
    o.lpstrFilter = filter;
    o.lpstrFile = path;
    o.nMaxFile = MAX_PATH;
    o.lpstrTitle = title;
    o.lpstrInitialDir = folder;
    o.lpstrDefExt = "img";
    o.Flags = OFN_HIDEREADONLY | OFN_NOCHANGEDIR | (save ? OFN_OVERWRITEPROMPT | OFN_PATHMUSTEXIST : OFN_FILEMUSTEXIST);
    return save ? GetSaveFileNameA(&o) : GetOpenFileNameA(&o);
}

/* A raw image has no header, so its size alone tells the disk format. */
static BYTE *load_image(const char *path, Geo *geo)
{
    HANDLE f = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    DWORD size, done;
    BYTE *data = NULL;
    char text[MAX_PATH + 100];
    int i;
    if (f != INVALID_HANDLE_VALUE) {
        size = GetFileSize(f, NULL);
        for (i = 0; i < 3 && size != (DWORD)TOTAL(FORMATS[i]) * SECTOR; i++);
        if (i == 3) {
            CloseHandle(f);
            message(T("This file is not a complete 720 KB, 1.2 MB or 1.44 MB disk image."), MB_ICONERROR);
            return NULL;
        }
        *geo = FORMATS[i];
        data = malloc(size);
        if (data && (!ReadFile(f, data, size, &done, NULL) || done != size)) { free(data); data = NULL; }
        CloseHandle(f);
    }
    if (!data) {
        put(text, sizeof text, T("The file could not be read: {0}"), path);
        message(text, MB_ICONERROR);
    }
    return data;
}

static void save_image_to(const char *path)
{
    char text[MAX_PATH + 300], extra[150];
    int missing = scan_count(G.scan, BAD) + scan_count(G.scan, UNREAD);
    if (!write_file(path, G.scan->data, TOTAL(G.scan->geo) * SECTOR)) {
        put(text, sizeof text, T("The file could not be written: {0}"), path);
        message(text, MB_ICONERROR);
        return;
    }
    extra[0] = 0;
    if (missing) put(extra, sizeof extra, T(" Unreadable sectors filled with zeros: {0}."), N(missing));
    put(text, sizeof text, T("Image saved: {0}.{1}"), path, extra);
    log_line(text);
    put(text, sizeof text, T("Image saved.{0}"), extra);
    message(text, MB_ICONINFORMATION);
}

/* Shows an image file as if it were a scanned disk; no drive is needed. */
static void show_image(const char *path)
{
    Geo geo;
    BYTE *data = load_image(path, &geo);
    const char *name = strrchr(path, '\\');
    char text[MAX_PATH + 60];
    Scan *s;
    if (!data) return;
    s = scan_new(geo, "IMG file", name ? name + 1 : path);
    memcpy(s->data, data, TOTAL(geo) * SECTOR);
    memset(s->status, OK, TOTAL(geo));
    free(data);
    show_scan(s);
    show_page(0);
    put(text, sizeof text, T("Image file: {0}"), path);
    say_status(text);
    put(text, sizeof text, T("Image opened: {0}"), path);
    log_line(text);
}

static void write_job(void)
{
    open_drive(1, NULL);
    write_image(W.image, W.geo, W.image_format, W.part ? W.pool : NULL);
    G.writing = 0;
    W.out = scan_disk(W.geo, W.tries, "After writing", 1, NULL, NULL);
    if (scan_complete(W.out)) store_save(W.out);
}

static void write_done(void)
{
    char text[300];
    int i, wrong = 0;
    scanned(W.out);
    if (!scan_complete(G.scan)) return;
    for (i = 0; i < TOTAL(G.scan->geo); i++) wrong += (!W.part || W.pool[i]) && memcmp(G.scan->data + i * SECTOR, W.image + i * SECTOR, SECTOR) != 0;
    if (wrong) {
        put(text, sizeof text, T("Sectors that do not match the image: {0}. Use another disk."), N(wrong));
        message(text, MB_ICONWARNING);
    } else message(T("The image was written. The verification read matches completely."), MB_ICONINFORMATION);
}

static void start_write(void)
{
    char path[MAX_PATH], drive[60], text[1200];
    const char *name;
    Geo geo;
    BYTE *image, part[MAX_SECTORS];
    Scan *saved;
    int answer, i;
    if (!ask_path(0, T("Choose an image to write"), history, path) || !(image = load_image(path, &geo))) return;
    name = strrchr(path, '\\');
    GetWindowTextA(drive_box, drive, sizeof drive);
    memset(part, 0, sizeof part);
    saved = store_beside(path);
    if (saved && !scan_complete(saved))         /* from force mode without a scan: most of it is missing */
        for (i = 0; i < TOTAL(geo); i++) part[i] = saved->status[i] != UNREAD;
    scan_free(saved);
    if (flags(part)) {
        put(text, sizeof text, T("The image {0} holds only {1} sectors, because the rest of that disk was not scanned. Only they "
                                 "will be written to the disk in drive {2}. Make sure that it is the same disk."),
            name ? name + 1 : path, N(flags(part)), drive);
        answer = message(text, MB_OKCANCEL | MB_ICONWARNING | MB_DEFBUTTON2) == IDOK ? IDNO : IDCANCEL;
    } else {
        put(text, sizeof text, T("Everything on the disk in drive {0} will be replaced with the image {1} ({2}).\n\nFormat the disk "
                                 "first?\n\nYes: format and write (new or damaged disk)\nNo: write only\nCancel: do nothing"),
            drive, name ? name + 1 : path, format_name(geo));
        answer = message(text, MB_YESNOCANCEL | MB_ICONWARNING | MB_DEFBUTTON3);
    }
    if (answer != IDYES && answer != IDNO) { free(image); return; }
    prepare();
    W.image = image;
    W.geo = geo;
    W.image_format = answer == IDYES;
    W.part = flags(part) > 0;
    memcpy(W.pool, part, sizeof W.pool);
    start_job(write_job, write_done, 1);
}

static void extract_files(void)
{
    BROWSEINFOA b;
    LPITEMIDLIST chosen;
    char folder[MAX_PATH], text[MAX_PATH + 500], line[MAX_PATH + 600];
    int count, damaged;
    memset(&b, 0, sizeof b);
    b.hwndOwner = window;
    b.lpszTitle = T("Where should the files from the disk be saved?");
    b.ulFlags = BIF_RETURNONLYFSDIRS;
    chosen = SHBrowseForFolderA(&b);
    if (!chosen) return;
    count = SHGetPathFromIDListA(chosen, folder);
    CoTaskMemFree(chosen);
    if (!count) return;
    SetCursor(LoadCursorA(NULL, (LPCSTR)IDC_WAIT));
    count = store_extract(G.scan, folder, &damaged);
    SetCursor(LoadCursorA(NULL, (LPCSTR)IDC_ARROW));
    if (count < 0) {
        put(text, sizeof text, T("The file could not be written: {0}"), folder);
        add(text, sizeof text, "\n\n");
        add(text, sizeof text, T("Files saved in {0} before the error stay there."), folder);
        message(text, MB_ICONERROR);
        return;
    }
    put(text, sizeof text, T("Files saved: {0}."), N(count));
    if (damaged) add(text, sizeof text, T("\nIncomplete: {0}. Missing parts were filled with zeros; the list is in "
                                          "INCOMPLETE_FILES.txt."), N(damaged));
    put(line, sizeof line, T("Extracted to {0}. {1}"), folder, text);
    log_line(line);
    message(text, MB_ICONINFORMATION);
}

/* ---- the window */

static void layout(void)
{
    RECT r;
    int x, y = 8, w, h, line = G.line, box = line + 8, i, page, top, part, list_height, hint_height, legend_height = line + 5;
    char text[100];
    GetClientRect(window, &r);
    if (r.right < 100 || !status_bar) return;
    SendMessageA(status_bar, WM_SIZE, 0, 0);
    {
        RECT s;
        int parts[2];
        GetWindowRect(status_bar, &s);
        h = s.bottom - s.top;
        parts[0] = r.right - 190;
        parts[1] = -1;
        SendMessageA(status_bar, SB_SETPARTS, 2, (LPARAM)parts);
        SendMessageA(status_bar, SB_GETRECT, 1, (LPARAM)&s);
        MoveWindow(meter, s.left + 2, s.top + 2, s.right - s.left - 18, s.bottom - s.top - 3, TRUE);
        r.bottom -= h;
    }
    for (x = 8, i = 0; i < 3; i++) {
        GetWindowTextA(bar_labels[i], text, sizeof text);
        w = text_width(font_normal, text);
        MoveWindow(bar_labels[i], x, y + 4, w + 2, line + 2, TRUE);
        x += w + 5;
        if (i == 0) { w = r.right < 700 ? 118 : 150; MoveWindow(drive_box, x, y, w, 160, TRUE); x += w + 10; }
        if (i == 1) { MoveWindow(format_box, x, y, 76, 160, TRUE); x += 86; }
        if (i == 2) {
            MoveWindow(tries_edit, x, y, 42, box, TRUE);
            SendMessageA(tries_spin, UDM_SETBUDDY, (WPARAM)tries_edit, 0);
            x += 52;
        }
    }
    GetWindowTextA(thorough, text, sizeof text);
    w = text_width(font_normal, text) + 24;
    MoveWindow(thorough, x, y + 2, w, line + 4, TRUE);
    x += w + 8;
    GetWindowTextA(reset_button, text, sizeof text);
    w = text_width(font_normal, text) + 20;
    ShowWindow(reset_button, x + w + 8 <= r.right ? SW_SHOW : SW_HIDE);      /* it is in the menu too */
    MoveWindow(reset_button, r.right - w - 8, y - 1, w, line + 11, TRUE);
    place_buttons();
    y = 2 * line + 40;
    MoveWindow(tabs, 6, y, r.right - 12, r.bottom - y - 4, TRUE);
    page = SendMessageA(tabs, TCM_GETCURSEL, 0, 0);
    top = y + line + 14;
    x = 14;
    w = r.right - 28;
    h = r.bottom - 10 - top;                    /* the room inside the tabs */
    if (page == 0) {
        hint_height = h > 420 ? text_height(T("Selecting: click, Ctrl+click, drag, Shift+drag (whole tracks). + and - zoom, the "
                                              "right button moves the disk."), font_normal, w) : 0;
        list_height = max(5 * line + 34, min(h * 3 / 10, 190));
        MoveWindow(headline, x, top, w, line + 3, TRUE);
        MoveWindow(legend, x, top + line + 4, w, legend_height, TRUE);
        y = top + 2 * line + 11;
        part = h - (y - top) - list_height - 6 - (hint_height ? hint_height + 4 : 0);
        MoveWindow(map, x, y, w, max(60, part), TRUE);
        y += max(60, part) + 6;
        MoveWindow(lists, x, y, w, list_height, TRUE);
        MoveWindow(bad_list, x + 4, y + line + 11, w - 8, list_height - line - 16, TRUE);
        MoveWindow(file_list, x + 4, y + line + 11, w - 8, list_height - line - 16, TRUE);
        MoveWindow(hint, x, y + list_height + 4, w, hint_height, TRUE);
    } else if (page == 1) {
        int half = (w - 8) / 2;
        for (i = 0; i < 2; i++) {
            int left = x + i * (half + 8), label;
            GetWindowTextA(cmp_label[i], text, sizeof text);
            label = text_width(font_bold, text) + 6;
            MoveWindow(cmp_label[i], left, top + 4, label, line + 2, TRUE);
            MoveWindow(cmp_box[i], left + label, top, half - label, 260, TRUE);
        }
        MoveWindow(cmp_text, x, top + box + 6, w, line + 3, TRUE);
        MoveWindow(cmp_legend, x, top + box + line + 10, w, legend_height, TRUE);
        y = top + box + 2 * line + 18;
        list_height = max(5 * line + 16, min(h * 3 / 10, 200));
        part = max(60, h - (y - top) - list_height - 6);
        for (i = 0; i < 2; i++) MoveWindow(cmp_map[i], x + i * (half + 8), y, half, part, TRUE);
        MoveWindow(change_list, x, y + part + 6, half, list_height, TRUE);
        MoveWindow(file_changes, x + half + 8, y + part + 6, half, list_height, TRUE);
    } else MoveWindow(log_box, x, top, w, h, TRUE);
}

static void show_page(int page)
{
    HWND first[8], second[10];
    int i, files = SendMessageA(lists, TCM_GETCURSEL, 0, 0) == 1;
    first[0] = headline; first[1] = legend; first[2] = map; first[3] = lists; first[4] = hint;
    second[0] = cmp_label[0]; second[1] = cmp_label[1]; second[2] = cmp_box[0]; second[3] = cmp_box[1]; second[4] = cmp_text;
    second[5] = cmp_legend; second[6] = cmp_map[0]; second[7] = cmp_map[1]; second[8] = change_list; second[9] = file_changes;
    SendMessageA(tabs, TCM_SETCURSEL, page, 0);
    layout();
    for (i = 0; i < 5; i++) ShowWindow(first[i], page == 0 ? SW_SHOW : SW_HIDE);
    ShowWindow(bad_list, page == 0 && !files ? SW_SHOW : SW_HIDE);
    ShowWindow(file_list, page == 0 && files ? SW_SHOW : SW_HIDE);
    for (i = 0; i < 10; i++) ShowWindow(second[i], page == 1 ? SW_SHOW : SW_HIDE);
    ShowWindow(log_box, page == 2 ? SW_SHOW : SW_HIDE);
}

static void item(HMENU menu, int id, const char *text) { AppendMenuA(menu, id ? MF_STRING : MF_SEPARATOR, id, text); }

static void build_menu(void)
{
    HMENU bar = CreateMenu(), disk = CreatePopupMenu(), image = CreatePopupMenu(), select = CreatePopupMenu();
    HMENU view = CreatePopupMenu(), language = CreatePopupMenu(), help = CreatePopupMenu(), old = GetMenu(window);
    item(disk, CMD_SCAN, T("1. Scan"));
    item(disk, CMD_RESCUE, T("2. Rescue data..."));
    item(disk, CMD_REPAIR, T("3. Repair all..."));
    item(disk, CMD_SECTORS, T("Repair selected..."));
    item(disk, CMD_FORCE, T("Force mode..."));
    item(disk, CMD_FORMAT, T("Format FAT..."));
    item(disk, CMD_STOP, T("Stop"));
    item(disk, 0, NULL);
    item(disk, CMD_RESET, T("Reset"));
    item(disk, 0, NULL);
    item(disk, CMD_EXIT, T("E&xit"));
    item(image, CMD_READ, T("Read disk to IMG..."));
    item(image, CMD_WRITE, T("Write IMG to disk..."));
    item(image, 0, NULL);
    item(image, CMD_OPEN, T("Open IMG..."));
    item(image, CMD_SAVE, T("Save this scan as IMG..."));
    item(image, 0, NULL);
    item(image, CMD_EXTRACT, T("Extract files..."));
    item(select, CMD_GOOD, T("All good sectors"));
    item(select, CMD_ALL, T("Whole disk"));
    item(select, CMD_SIDE0, T("All of side 0"));
    item(select, CMD_SIDE1, T("All of side 1"));
    item(select, CMD_INVERT, T("Invert selection"));
    item(select, CMD_NONE, T("Clear selection"));
    item(view, CMD_DISK, T("Disk"));
    item(view, CMD_GRID, T("Grid"));
    item(view, 0, NULL);
    item(view, CMD_IN, T("Zoom in\t+"));
    item(view, CMD_OUT, T("Zoom out\t-"));
    item(view, CMD_WHOLE, T("Whole map\t0"));
    item(language, CMD_ENGLISH, "English");
    item(language, CMD_POLISH, "Polski");
    item(help, CMD_ABOUT, T("About..."));
    AppendMenuA(bar, MF_POPUP, (UINT)disk, T("&Disk"));
    AppendMenuA(bar, MF_POPUP, (UINT)image, T("&IMG and files"));
    AppendMenuA(bar, MF_POPUP, (UINT)select, T("&Select"));
    AppendMenuA(bar, MF_POPUP, (UINT)view, T("&View"));
    AppendMenuA(bar, MF_POPUP, (UINT)language, "&Language");
    AppendMenuA(bar, MF_POPUP, (UINT)help, T("&Help"));
    CheckMenuRadioItem(language, CMD_ENGLISH, CMD_POLISH, polish ? CMD_POLISH : CMD_ENGLISH, MF_BYCOMMAND);
    CheckMenuRadioItem(view, CMD_DISK, CMD_GRID, G.round_view ? CMD_DISK : CMD_GRID, MF_BYCOMMAND);
    SetMenu(window, bar);
    if (old) DestroyMenu(old);
}

static void refresh_drives(void)
{
    char old[60], text[8];
    int i;
    GetWindowTextA(drive_box, old, sizeof old);
    G.drives = list_floppies(G.letters);
    SendMessageA(drive_box, CB_RESETCONTENT, 0, 0);
    for (i = 0; i < G.drives; i++) {
        sprintf(text, "%c:", G.letters[i]);
        SendMessageA(drive_box, CB_ADDSTRING, 0, (LPARAM)text);
    }
    SendMessageA(drive_box, CB_ADDSTRING, 0, (LPARAM)T("Demo (simulated disk)"));
    if (!old[0] || SendMessageA(drive_box, CB_SELECTSTRING, (WPARAM)-1, (LPARAM)old) == CB_ERR) SendMessageA(drive_box, CB_SETCURSEL, 0, 0);
}

/* Sets every text in the chosen language. */
static void name_everything(void)
{
    static const char *BUTTON[BUTTONS] = {"1. Scan", "2. Rescue data...", "3. Repair all...", "Repair selected...", "Force mode...", "Format FAT...", "Stop"};
    int i, drive = SendMessageA(drive_box, CB_GETCURSEL, 0, 0), format = SendMessageA(format_box, CB_GETCURSEL, 0, 0);
    build_menu();
    SetWindowTextA(bar_labels[0], T("Drive:"));
    SetWindowTextA(bar_labels[1], T("Format:"));
    SetWindowTextA(bar_labels[2], T("Tries per sector:"));
    SetWindowTextA(thorough, T("Thorough scan (3x slower)"));
    SetWindowTextA(reset_button, T("Reset"));
    for (i = 0; i < BUTTONS; i++) SetWindowTextA(buttons[i], T(BUTTON[i]));
    refresh_drives();
    SendMessageA(drive_box, CB_SETCURSEL, max(0, min(drive, G.drives)), 0);
    SendMessageA(format_box, CB_RESETCONTENT, 0, 0);
    SendMessageA(format_box, CB_ADDSTRING, 0, (LPARAM)T("detect"));
    for (i = 0; i < 3; i++) SendMessageA(format_box, CB_ADDSTRING, 0, (LPARAM)format_name(FORMATS[i]));
    SendMessageA(format_box, CB_SETCURSEL, max(0, format), 0);
    name_tab(tabs, 0, T("Disk status"));
    name_tab(tabs, 1, T("Before / after"));
    name_tab(tabs, 2, T("Log"));
    name_tab(lists, 1, T("Files"));
    SetWindowTextA(hint, T("Selecting: click, Ctrl+click, drag, Shift+drag (whole tracks). + and - zoom, the right button moves the disk."));
    column(bad_list, 0, T("Sector"), 60);
    column(bad_list, 1, T("Cylinder / side / no."), 120);
    column(bad_list, 2, T("Status"), 130);
    column(bad_list, 3, T("Tries"), 45);
    column(bad_list, 4, T("Last error"), 160);
    column(bad_list, 5, T("Contains"), 200);
    column(file_list, 0, T("File"), 250);
    column(file_list, 1, T("Size"), 80);
    column(file_list, 2, T("Status"), 260);
    SetWindowTextA(cmp_label[0], T("Before:"));
    SetWindowTextA(cmp_label[1], T("After:"));
    column(change_list, 0, T("Sector (cyl. / side / no.)"), 140);
    column(change_list, 1, T("Change"), 130);
    column(change_list, 2, T("Contains"), 150);
    column(file_changes, 0, T("File"), 120);
    column(file_changes, 1, T("Before"), 110);
    column(file_changes, 2, T("After"), 90);
    column(file_changes, 3, T("Result"), 90);
}

static void welcome(void)
{
    say_status(on_windows_9x() ? T("Insert a disk and choose \"Scan\".") :
               T("This version reads real drives only on Windows 95, 98 and Me. Here you can use the demo disk and IMG files."));
}

static void set_view(int disk)
{
    G.round_view = disk;
    map_view(map, disk);
    map_view(cmp_map[0], disk);
    map_view(cmp_map[1], disk);
    CheckMenuRadioItem(GetMenu(window), CMD_DISK, CMD_GRID, disk ? CMD_DISK : CMD_GRID, MF_BYCOMMAND);
}

static int small_screen(void) { return GetSystemMetrics(SM_CYSCREEN) < 600; }

/* Puts the window back to its initial state. Saved scans and the log stay. */
static void reset(void)
{
    if (G.demo) { free(G.demo->image); free(G.demo); G.demo = NULL; }
    SendMessageA(format_box, CB_SETCURSEL, 0, 0);
    SetWindowTextA(tries_edit, "3");
    SendMessageA(thorough, BM_SETCHECK, 0, 0);
    set_view(!small_screen());
    show_scan(NULL);
    SendMessageA(cmp_box[0], CB_SETCURSEL, (WPARAM)-1, 0);
    SendMessageA(cmp_box[1], CB_SETCURSEL, (WPARAM)-1, 0);
    clear_comparison();
    SendMessageA(lists, TCM_SETCURSEL, 0, 0);
    show_page(0);
    refresh_drives();
    refresh_history();
    welcome();
    log_line(T("--- Program state was reset ---"));
}

static void change_language(int to_polish)
{
    BYTE mark[MAX_SECTORS];
    int picked[2], k;
    if (polish == to_polish) return;
    memcpy(mark, map_marks(map), sizeof mark);
    for (k = 0; k < 2; k++) picked[k] = SendMessageA(cmp_box[k], CB_GETCURSEL, 0, 0);
    set_polish(to_polish);
    name_everything();
    show_scan(G.scan);
    map_mark(map, mark);
    mirror_selection();
    refresh_history();
    for (k = 0; k < 2; k++) SendMessageA(cmp_box[k], CB_SETCURSEL, picked[k], 0);
    show_comparison();
    welcome();
    layout();
    store_language(1);
    InvalidateRect(window, NULL, TRUE);
}

static void create(void)
{
    static const char *NOTHING_YET = "";
    int i;
    TEXTMETRICA tm;
    HDC dc = GetDC(window);
    LOGFONTA f;
    font_normal = GetStockObject(DEFAULT_GUI_FONT);
    if (!font_normal) font_normal = GetStockObject(ANSI_VAR_FONT);
    GetObjectA(font_normal, sizeof f, &f);
    f.lfWeight = FW_BOLD;
    font_bold = CreateFontIndirectA(&f);
    f.lfWeight = FW_NORMAL;
    f.lfHeight = -9;
    strcpy(f.lfFaceName, "Arial");
    font_small = CreateFontIndirectA(&f);
    SelectObject(dc, font_normal);
    GetTextMetricsA(dc, &tm);
    G.line = tm.tmHeight;
    SelectObject(dc, GetStockObject(SYSTEM_FONT));
    ReleaseDC(window, dc);
    tabs = control(WC_TABCONTROLA, WS_VISIBLE | WS_CLIPSIBLINGS | WS_TABSTOP, ID_TABS, window);
    for (i = 0; i < 3; i++) bar_labels[i] = control("STATIC", WS_VISIBLE, 0, window);
    drive_box = control("COMBOBOX", WS_VISIBLE | WS_TABSTOP | WS_VSCROLL | CBS_DROPDOWNLIST, ID_DRIVE, window);
    format_box = control("COMBOBOX", WS_VISIBLE | WS_TABSTOP | WS_VSCROLL | CBS_DROPDOWNLIST, ID_FORMAT, window);
    tries_edit = control("EDIT", WS_VISIBLE | WS_TABSTOP | ES_NUMBER, ID_TRIES, window);
    SendMessageA(tries_edit, EM_LIMITTEXT, 2, 0);
    tries_spin = CreateWindowExA(0, UPDOWN_CLASSA, NOTHING_YET, WS_CHILD | WS_VISIBLE | UDS_ALIGNRIGHT | UDS_SETBUDDYINT | UDS_ARROWKEYS, 0, 0, 10, 10, window, NULL, instance, NULL);
    SendMessageA(tries_spin, UDM_SETBUDDY, (WPARAM)tries_edit, 0);
    SendMessageA(tries_spin, UDM_SETRANGE, 0, MAKELONG(50, 1));
    SendMessageA(tries_spin, UDM_SETPOS, 0, 3);
    thorough = control("BUTTON", WS_VISIBLE | WS_TABSTOP | BS_AUTOCHECKBOX, ID_THOROUGH, window);
    reset_button = control("BUTTON", WS_VISIBLE | WS_TABSTOP, CMD_RESET, window);
    for (i = 0; i < BUTTONS; i++) buttons[i] = control("BUTTON", WS_VISIBLE | WS_TABSTOP, CMD_SCAN + i, window);
    lists = control(WC_TABCONTROLA, WS_CLIPSIBLINGS | WS_TABSTOP, ID_LISTS, window);
    headline = control("STATIC", SS_LEFTNOWORDWRAP | SS_NOPREFIX, 0, window);
    legend = control("SDLegend", 0, 0, window);
    map = CreateWindowExA(WS_EX_CLIENTEDGE, "SDMap", NOTHING_YET, WS_CHILD, 0, 0, 10, 10, window, (HMENU)ID_MAP, instance, &G);
    bad_list = list(ID_BAD, window);
    file_list = list(ID_FILES, window);
    hint = control("STATIC", SS_NOPREFIX, 0, window);
    for (i = 0; i < 2; i++) {
        cmp_label[i] = control("STATIC", 0, 0, window);
        cmp_box[i] = control("COMBOBOX", WS_TABSTOP | WS_VSCROLL | CBS_DROPDOWNLIST, ID_BEFORE + i, window);
        cmp_map[i] = control("SDMap", 0, ID_MAP_A + i, window);
        SendMessageA(cmp_label[i], WM_SETFONT, (WPARAM)font_bold, 0);
    }
    cmp_text = control("STATIC", SS_LEFTNOWORDWRAP | SS_NOPREFIX, 0, window);
    cmp_legend = control("SDLegend", 0, 0, window);
    change_list = list(ID_CHANGES, window);
    file_changes = list(ID_FILE_CHANGES, window);
    log_box = control("EDIT", WS_VSCROLL | WS_TABSTOP | ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL, 0, window);
    status_bar = CreateWindowExA(0, STATUSCLASSNAMEA, NOTHING_YET, WS_CHILD | WS_VISIBLE | SBARS_SIZEGRIP, 0, 0, 0, 0, window, NULL, instance, NULL);
    meter = CreateWindowExA(0, PROGRESS_CLASSA, NOTHING_YET, WS_CHILD | WS_VISIBLE, 0, 0, 10, 10, status_bar, NULL, instance, NULL);
    SendMessageA(meter, PBM_SETRANGE, 0, MAKELONG(0, 1000));
    SendMessageA(headline, WM_SETFONT, (WPARAM)font_bold, 0);
    SendMessageA(cmp_text, WM_SETFONT, (WPARAM)font_bold, 0);
    SetWindowPos(lists, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE);
    SetWindowPos(tabs, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE);
    name_everything();
    name_tab(lists, 0, T("Bad sectors"));
    name_tab(lists, 1, T("Files"));
    set_view(!small_screen());
    show_scan(NULL);
    refresh_history();
    clear_comparison();
    show_page(0);
    welcome();
}

static void finish_job(int failed)
{
    int kind = job.kind, low = W.low, times = W.times, picked = W.picked;
    Geo geo = W.in ? W.in->geo : W.geo;
    SendMessageA(meter, PBM_SETPOS, 0, 0);
    say_status(failed ? T("Stopped because of an error.") : T("Done."));
    if (failed) {
        Scan *live = G.live;
        G.live = NULL;
        show_scan(G.scan);                      /* lets go of the unfinished scan */
        if (live && live != W.out && live != W.base && live != W.in) scan_free(live);
        if (W.out) { scan_free(W.out); W.out = NULL; }
        if (W.in && W.in != G.scan) { scan_free(W.in); W.in = NULL; }
    }
    G.busy = G.writing = 0;
    if (G.closing) { DestroyWindow(window); return; }
    update_buttons();
    if (failed) {
        char text[TEXT_SIZE + 40];
        put(text, sizeof text, T("ERROR: {0}"), job.error);
        log_line(text);
        if (kind == E_CHANGED && low) format_other_disk(geo, times);
        else if (kind == E_CHANGED && picked) {
            BYTE only[MAX_SECTORS];
            memcpy(only, W.only, sizeof only);
            force_other_disk(geo, W.opt, only);
        }
        else message(job.error, MB_ICONERROR);
    } else {
        Scan *own = W.in != G.scan ? W.in : NULL;       /* asked now, because done() replaces the current scan */
        G.live = NULL;
        W.done();
        if (own && (!G.busy || own != W.in)) { if (own == W.in) W.in = NULL; scan_free(own); }
    }
    if (G.self_test[0]) PostMessageA(window, WM_CLOSE, 0, 0);
}

static void show_progress(void)
{
    char text[400];
    int part;
    EnterCriticalSection(&guard);
    strcpy(text, progress_text);
    part = progress_part;
    progress_sent = 0;
    LeaveCriticalSection(&guard);
    if (!G.busy) return;
    say_status(text);
    SendMessageA(meter, PBM_SETPOS, part, 0);
    if (G.live) {
        map_update(map);
        legend_show(legend, map_states(map), TOTAL(G.live->geo));
    }
}

static void hover_text(HWND from)
{
    int lba = map_hover(from), which = from == cmp_map[1];
    const Scan *s = from == map ? mapped() : G.shown[which];
    const Fat *vol = from == map ? G.vol : G.shown_vol[which];
    char text[700], part[MAX_PATH + 40];
    if (G.busy) return;
    if (lba < 0 || !s) { say_status(""); return; }
    put(text, sizeof text, T("Cylinder {0}, side {1}, sector {2}  (no. {3})"), N(lba / s->geo.spt / s->geo.heads),
        N(lba / s->geo.spt % s->geo.heads), N(lba % s->geo.spt + 1), N(lba));
    add(text, sizeof text, ". ");
    add(text, sizeof text, T("Status: {0}"), T(STATE_NAME[map_states(from)[lba]]));
    if (s->error[lba] && map_states(from)[lba] != OK && map_states(from)[lba] != LOST) {
        error_text(s->error[lba], part, sizeof part);
        add(text, sizeof text, " ({0})", part);
    }
    if (vol) {
        fat_describe(vol, lba, part, sizeof part);
        add(text, sizeof text, ". ");
        add(text, sizeof text, T("Contains: {0}"), part);
    }
    say_status(text);
}

static void command(int id, int code, HWND from)
{
    char path[MAX_PATH], text[300];
    switch (id) {
    case ID_MAP:
        if (code == MAP_PICKED && !G.busy) mirror_selection();      /* fall through */
    case ID_MAP_A: case ID_MAP_B:
        if (code == MAP_HOVER) hover_text(from);
        return;
    case ID_DRIVE: if (code == CBN_DROPDOWN && !G.busy) refresh_drives(); return;
    case ID_FORMAT: if (code == CBN_SELCHANGE && !G.busy && !G.scan) show_scan(NULL); return;
    case ID_BEFORE: case ID_AFTER: if (code == CBN_SELCHANGE) show_comparison(); return;
    case CMD_STOP:
        if (!G.busy) return;
        job.cancel = 1;
        say_status(T("Stopping after the current drive operation..."));
        return;
    case CMD_EXIT: SendMessageA(window, WM_CLOSE, 0, 0); return;
    case CMD_DISK: case CMD_GRID: set_view(id == CMD_DISK); return;
    case CMD_IN: map_zoom(map, 2, NULL); return;
    case CMD_OUT: map_zoom(map, -2, NULL); return;
    case CMD_WHOLE: map_zoom(map, 0, NULL); return;
    case CMD_ABOUT:
        put(text, sizeof text, T("Version {0} for Windows 95, 98 and Me\n\nhttps://github.com/bialasik/sloppy-doctor"), VERSION);
        message(text, MB_ICONINFORMATION);
        return;
    }
    if (G.busy) return;
    switch (id) {
    case CMD_SCAN: start_scan(NULL); break;
    case CMD_RESCUE: start_rescue(); break;
    case CMD_REPAIR: start_repair(); break;
    case CMD_SECTORS: start_sector_repair(); break;
    case CMD_FORCE: start_force(); break;
    case CMD_FORMAT: start_format(); break;
    case CMD_RESET: reset(); break;
    case CMD_READ: if (ask_path(1, T("Where should the image be saved?"), NULL, path)) start_scan(path); break;
    case CMD_WRITE: start_write(); break;
    case CMD_OPEN: if (ask_path(0, T("Open IMG"), NULL, path)) show_image(path); break;
    case CMD_SAVE: if (G.scan && ask_path(1, T("Where should the image be saved?"), NULL, path)) save_image_to(path); break;
    case CMD_EXTRACT: if (G.scan && G.vol) extract_files(); break;
    case CMD_ENGLISH: case CMD_POLISH: change_language(id == CMD_POLISH); break;
    default: if (id >= CMD_GOOD && id <= CMD_NONE) pick(id);
    }
}

static LRESULT CALLBACK window_proc(HWND h, UINT msg, WPARAM wp, LPARAM lp)
{
    switch (msg) {
    case WM_CREATE: window = h; create(); return 0;
    case WM_SIZE: if (wp != SIZE_MINIMIZED) layout(); return 0;
    case WM_GETMINMAXINFO:
        ((MINMAXINFO *)lp)->ptMinTrackSize.x = 600;
        ((MINMAXINFO *)lp)->ptMinTrackSize.y = 420;
        return 0;
    case WM_COMMAND: command(LOWORD(wp), HIWORD(wp), (HWND)lp); return 0;
    case WM_NOTIFY: {
        NMHDR *n = (NMHDR *)lp;
        if (n->code == TCN_SELCHANGE) show_page(SendMessageA(tabs, TCM_GETCURSEL, 0, 0));
        else if (n->code == LVN_GETDISPINFOA) {
            LVITEMA *item = &((NMLVDISPINFOA *)lp)->item;
            static char text[600];
            if (item->mask & LVIF_TEXT) {
                cell_text(n->idFrom, item->iItem, item->iSubItem, text, sizeof text);
                lstrcpynA(item->pszText, text, item->cchTextMax);
            }
        } else if (n->code == LVN_ITEMCHANGED && !G.filling && !G.busy) {
            NMLISTVIEW *v = (NMLISTVIEW *)lp;
            if (v->uChanged & LVIF_STATE && (v->uNewState ^ v->uOldState) & LVIS_SELECTED) list_selected(n->idFrom);
        }
        return 0;
    }
    case WM_PROGRESS: show_progress(); return 0;
    case WM_LIVE:
        G.live = (Scan *)lp;
        map_show(map, G.live, NULL);
        set_text(headline, T("Reading..."));
        G.wrong = G.files = 0;
        rows(bad_list, 6, 0);
        rows(file_list, 3, 0);
        show_page(0);
        return 0;
    case WM_DONE: finish_job((int)wp); return 0;
    case WM_QUERYNEWPALETTE:
        if (realize_palette(h)) RedrawWindow(h, NULL, NULL, RDW_INVALIDATE | RDW_ALLCHILDREN);
        return TRUE;
    case WM_PALETTECHANGED:
        if ((HWND)wp != h && realize_palette(h)) RedrawWindow(h, NULL, NULL, RDW_INVALIDATE | RDW_ALLCHILDREN);
        return 0;
    case WM_CTLCOLORSTATIC:
        if ((HWND)lp == hint) {
            SetTextColor((HDC)wp, GetSysColor(COLOR_GRAYTEXT));
            SetBkMode((HDC)wp, TRANSPARENT);
            return (LRESULT)GetSysColorBrush(COLOR_BTNFACE);
        }
        if ((HWND)lp == log_box) {
            SetBkColor((HDC)wp, GetSysColor(COLOR_WINDOW));
            return (LRESULT)GetSysColorBrush(COLOR_WINDOW);
        }
        break;
    case WM_CLOSE:
        if (G.busy) {
            if (message(G.writing ? T("The program is writing to the disk. Stop after the current track and quit?") :
                        T("The program is reading the disk. Stop and quit?"), MB_YESNO | MB_ICONQUESTION) != IDYES) return 0;
            if (G.busy) { G.closing = 1; job.cancel = 1; return 0; }
        }
        DestroyWindow(h);
        return 0;
    case WM_QUERYENDSESSION: return !G.busy;
    case WM_DESTROY:
        if (G.self_test[0]) {
            char text[700];
            GetWindowTextA(headline, text, 600);
            strcat(text, "\r\n");
            write_file(G.self_test, text, strlen(text));
        }
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcA(h, msg, wp, lp);
}

/* The wheel and the zoom keys work wherever the focus is; the wheel needs the pointer over a map. */
static int zoom_message(const MSG *msg, UINT old_wheel)
{
    char kind[20];
    POINT p;
    HWND under;
    int turn = msg->message == WHEEL ? (short)HIWORD(msg->wParam) : (int)msg->wParam;
    if (!IsWindowEnabled(window)) return 0;
    if (msg->message == WHEEL || (old_wheel && msg->message == old_wheel)) {
        GetCursorPos(&p);
        under = WindowFromPoint(p);
        if (under != map && under != cmp_map[0] && under != cmp_map[1]) return 0;
        ScreenToClient(under, &p);
        map_zoom(under, turn > 0 ? 1 : -1, &p);
        return 1;
    }
    if (msg->message != WM_KEYDOWN) return 0;
    GetClassNameA(msg->hwnd, kind, sizeof kind);
    if (!lstrcmpiA(kind, "EDIT") || !lstrcmpiA(kind, "COMBOBOX")) return 0;
    switch (msg->wParam) {
    case VK_ADD: case 0xBB: command(CMD_IN, 0, NULL); return 1;
    case VK_SUBTRACT: case 0xBD: command(CMD_OUT, 0, NULL); return 1;
    case VK_NUMPAD0: case '0': command(CMD_WHOLE, 0, NULL); return 1;
    }
    return 0;
}

int WINAPI WinMain(HINSTANCE self, HINSTANCE previous, LPSTR line, int show)
{
    WNDCLASSA c;
    MSG msg;
    UINT old_wheel;
    int w, h;
    RECT desk;
    instance = self;
    InitCommonControls();
    InitializeCriticalSection(&guard);
    text_init();
    store_init();
    if (!strncmp(line, "--self-test ", 12)) {           /* scans the simulated disk and writes the verdict */
        char *p = line + 12;
        if (*p == '"') p++;
        lstrcpynA(G.self_test, p, MAX_PATH);
        if ((p = strchr(G.self_test, '"')) != NULL) *p = 0;
        GetTempPathA(MAX_PATH, history);
    } else store_language(0);
    job.progress = on_progress;
    job.live = on_live;
    colors_init();
    map_register(self);
    memset(&c, 0, sizeof c);
    c.hInstance = self;
    c.hCursor = LoadCursorA(NULL, (LPCSTR)IDC_ARROW);
    c.hbrBackground = (HBRUSH)(COLOR_BTNFACE + 1);
    c.lpfnWndProc = dialog_proc;
    c.lpszClassName = "SDDialog";
    RegisterClassA(&c);
    c.hIcon = LoadIconA(self, "SLOPPY");
    c.lpfnWndProc = window_proc;
    c.lpszClassName = "SloppyDoctor";
    RegisterClassA(&c);
    SystemParametersInfoA(SPI_GETWORKAREA, 0, &desk, 0);
    w = min(1100, desk.right - desk.left);
    h = min(800, desk.bottom - desk.top);
    CreateWindowExA(0, "SloppyDoctor", APP, WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN, desk.left + (desk.right - desk.left - w) / 2,
                    desk.top + (desk.bottom - desk.top - h) / 2, w, h, NULL, NULL, self, NULL);
    if (!window) return 1;
    ShowWindow(window, GetSystemMetrics(SM_CXSCREEN) <= 800 && show == SW_SHOWNORMAL ? SW_SHOWMAXIMIZED : show);
    old_wheel = RegisterWindowMessageA("MSWHEEL_ROLLMSG");
    if (G.self_test[0]) PostMessageA(window, WM_COMMAND, CMD_SCAN, 0);
    while (GetMessageA(&msg, NULL, 0, 0) > 0) {
        if (zoom_message(&msg, old_wheel) || IsDialogMessageA(window, &msg)) continue;
        TranslateMessage(&msg);
        DispatchMessageA(&msg);
    }
    return 0;
}
