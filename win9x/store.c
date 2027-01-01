/* The history folder and file extraction. ../engine/history.c knows the format of the files. */
#include "sd.h"
#include "store.h"

char history[MAX_PATH];

/* The history lives next to the program, or in the root of the Windows drive when the program runs
   from a floppy disk, a CD or another place that cannot be written to. */
void store_init(void)
{
    char root[4], *p;
    GetModuleFileNameA(NULL, history, MAX_PATH - 20);
    p = strrchr(history, '\\');
    strcpy(p ? p : history, "\\History");
    lstrcpynA(root, history, 4);
    if (GetDriveTypeA(root) == DRIVE_FIXED) {
        DWORD kind;
        CreateDirectoryA(history, NULL);
        kind = GetFileAttributesA(history);
        if (kind != 0xFFFFFFFF && kind & FILE_ATTRIBUTE_DIRECTORY) return;
    }
    GetWindowsDirectoryA(history, MAX_PATH - 20);
    strcpy(history + 3, "SloppyDoctor");
    CreateDirectoryA(history, NULL);
}

int write_file(const char *path, const void *data, DWORD size)
{
    DWORD done = 0;
    HANDLE f = CreateFileA(path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    int good;
    if (f == INVALID_HANDLE_VALUE) return 0;
    good = WriteFile(f, data, size, &done, NULL) && done == size && FlushFileBuffers(f);
    if (!CloseHandle(f)) good = 0;
    if (!good) DeleteFileA(path);
    return good;
}

static void path_of(const char *name, const char *suffix, char *out)
{
    _snprintf(out, MAX_PATH - 1, "%s\\%s%s", history, name, suffix);
    out[MAX_PATH - 1] = 0;
}

static int exists(const char *path) { return GetFileAttributesA(path) != 0xFFFFFFFF; }

int store_save(Scan *s)
{
    char stem[160], path[MAX_PATH], other[MAX_PATH], *text;
    int n, length, good;
    scan_file_name(s, stem);
    strcpy(s->name, stem);
    for (n = 2; ; n++) {
        path_of(s->name, ".img", path);
        path_of(s->name, ".json", other);
        if (!exists(path) && !exists(other)) break;
        sprintf(s->name, "%.150s_%d", stem, n);
    }
    /* Image first, description last: a history entry appears only once the data is safe. */
    text = scan_json(s, &length);
    good = text && write_file(path, s->data, TOTAL(s->geo) * SECTOR);
    if (good && !write_file(other, text, length)) { DeleteFileA(path); good = 0; }
    free(text);
    if (!good) s->name[0] = 0;
    return good;
}

static char *read_text(const char *path, DWORD *size)
{
    HANDLE f = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    DWORD done = 0;
    char *data = NULL;
    if (f == INVALID_HANDLE_VALUE) return NULL;
    *size = GetFileSize(f, NULL);
    if (*size < 4000000 && (data = malloc(*size + 1)) != NULL) {
        if (!ReadFile(f, data, *size, &done, NULL) || done != *size) { free(data); data = NULL; }
        else data[*size] = 0;
    }
    CloseHandle(f);
    return data;
}

/* A name with letters from another language, such as Polish ones on an English system, comes back
   changed and does not open the file. Its short 8.3 name always does. */
static void path_of_saved(const char *name, const char *suffix, char *out)
{
    char full[200];
    WIN32_FIND_DATAA found;
    HANDLE h;
    path_of(name, suffix, out);
    if (exists(out)) return;
    _snprintf(full, sizeof full - 1, "%.17s*", name);           /* the date and time */
    full[sizeof full - 1] = 0;
    path_of(full, suffix, out);
    h = FindFirstFileA(out, &found);
    path_of(name, suffix, out);
    if (h == INVALID_HANDLE_VALUE) return;
    _snprintf(full, sizeof full - 1, "%s%s", name, suffix);
    do {
        if (!strcmp(found.cFileName, full) && found.cAlternateFileName[0]) {
            path_of(found.cAlternateFileName, "", out);
            break;
        }
    } while (FindNextFileA(h, &found));
    FindClose(h);
}

Scan *store_load(const char *name)
{
    char path[MAX_PATH], *json, *image;
    DWORD size;
    Scan *s = NULL;
    path_of_saved(name, ".json", path);
    json = read_text(path, &size);
    path_of_saved(name, ".img", path);
    image = json ? read_text(path, &size) : NULL;
    if (image) s = scan_parse(json, (BYTE *)image, size, name);
    free(json);
    free(image);
    return s;
}

Scan *store_beside(const char *image)
{
    char path[MAX_PATH + 8], *dot, *json, *data;
    DWORD size;
    Scan *s = NULL;
    lstrcpynA(path, image, MAX_PATH);
    dot = strrchr(path, '.');
    strcpy(dot && dot > strrchr(path, '\\') ? dot : path + strlen(path), ".json");
    json = read_text(path, &size);
    data = json ? read_text(image, &size) : NULL;
    if (data) s = scan_parse(json, (BYTE *)data, size, "");
    free(json);
    free(data);
    return s;
}

static int newest_first(const void *a, const void *b) { return strcmp((const char *)b, (const char *)a); }

/* Names of the history entries, newest first. */
int store_list(char (**names)[160])
{
    char pattern[MAX_PATH];
    WIN32_FIND_DATAA found;
    HANDLE h;
    int n = 0, room = 0;
    *names = NULL;
    path_of("*", ".json", pattern);
    h = FindFirstFileA(pattern, &found);
    if (h == INVALID_HANDLE_VALUE) return 0;
    do {
        int len = strlen(found.cFileName) - 5;
        if (len < 1 || len > 158) continue;
        if (n == room) {
            void *more = realloc(*names, (room + 50) * 160);
            if (!more) break;
            *names = more;
            room += 50;
        }
        lstrcpynA((*names)[n++], found.cFileName, len + 1);
    } while (FindNextFileA(h, &found));
    FindClose(h);
    if (n) qsort(*names, n, 160, newest_first);
    return n;
}

void store_language(int save)
{
    char path[MAX_PATH], *text;
    DWORD size;
    path_of("language", ".txt", path);
    if (save) { write_file(path, polish ? "pl" : "en", 2); return; }
    text = read_text(path, &size);
    set_polish(text && !strncmp(text, "pl", 2));
    free(text);
}

/* Saves the files from the image to a folder. Returns their number, -1 when one cannot be written. */
int store_extract(const Scan *s, const char *folder, int *damaged)
{
    Fat *v = scan_volume(s);
    char path[MAX_PATH * 2], part[MAX_PATH], state[200], *report = NULL;
    int i, n, count = 0, used;
    *damaged = 0;
    if (!v) return 0;
    report = calloc(1, v->files * 500 + 1);
    for (i = 0; i < v->files && count >= 0; i++) {
        const File *file = &v->file[i];
        const char *p = file->path, *slash;
        BYTE *data;
        DWORD have = file->clusters * v->spc * SECTOR;
        lstrcpynA(path, folder, MAX_PATH);
        n = strlen(path);
        if (n && path[n - 1] == '\\') path[n - 1] = 0;
        for (;;) {                                      /* folders are created on the way */
            char piece[MAX_PATH];
            slash = strchr(p, '\\');
            lstrcpynA(piece, p, slash ? slash - p + 1 : MAX_PATH);
            safe_name(piece, part, sizeof part);
            if (strlen(path) + strlen(part) + 12 > MAX_PATH) break;
            strcat(path, "\\");
            strcat(path, part);
            if (!slash && !file->is_dir) break;
            CreateDirectoryA(path, NULL);
            if (!slash) break;
            p = slash + 1;
        }
        if (file->is_dir) continue;
        if (exists(path)) {                             /* never overwrite anything */
            char *dot = strrchr(path, '.'), suffix[MAX_PATH], *name = strrchr(path, '\\');
            suffix[0] = 0;
            if (dot && dot > name) { strcpy(suffix, dot); *dot = 0; }
            n = strlen(path);
            for (used = 2; ; used++) {
                sprintf(path + n, " (%d)%s", used, suffix);
                if (!exists(path)) break;
            }
        }
        data = fat_read_file(v, file);
        if (!data || !write_file(path, data, file->size < have ? file->size : have)) count = -1;
        else count++;
        free(data);
        describe_file(s, v, file, state, sizeof state);
        if (count > 0 && strcmp(state, "OK")) {
            (*damaged)++;
            if (report) add(report, v->files * 500 + 1, "{0}: {1}\r\n", file->path, state);
        }
    }
    if (*damaged && report && count > 0) {
        for (n = 1; ; n++) {
            char name[80];
            put(name, sizeof name, n == 1 ? T("INCOMPLETE_FILES.txt") : T("INCOMPLETE_FILES ({0}).txt"), N(n));
            _snprintf(path, MAX_PATH - 1, "%s\\%s", folder, name);
            if (!exists(path)) break;
        }
        write_file(path, report, strlen(report));
    }
    free(report);
    fat_close(v);
    return count;
}
