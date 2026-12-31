/* The format of saved scans. Every state of a disk is a pair of files: .img (contents) and .json
   (sector verdicts). All versions of the program read and write the same files, so the history can be
   copied between computers. */
#include "sd.h"

static int same_letters(const char *a, const char *b, int n)
{
    int i;
    for (i = 0; i < n; i++)
        if ((a[i] >= 'a' && a[i] <= 'z' ? a[i] - 32 : a[i]) != b[i]) return 0;
    return 1;
}

/* A name that every system accepts as a file name. */
void safe_name(const char *name, char *out, int size)
{
    static const char *RESERVED[6] = {"CON", "PRN", "AUX", "NUL", "COM", "LPT"};
    char *base = out + 1;
    int n = 1, i;
    while (*name == ' ' || *name == '.') name++;
    out[0] = '_';                                       /* room for a prefix */
    for (; *name && n < size - 1; name++)
        out[n++] = (BYTE)*name < 32 || strchr("<>:\"/\\|?*", *name) ? '_' : *name;
    while (n > 1 && (out[n - 1] == ' ' || out[n - 1] == '.')) n--;
    out[n] = 0;
    if (n == 1) return;
    for (n = 0; n < 6; n++) {
        i = n < 4 ? 3 : 4;
        if (same_letters(base, RESERVED[n], 3) && (n < 4 || (base[3] >= '1' && base[3] <= '9')) &&
            (!base[i] || base[i] == '.')) return;
    }
    memmove(out, base, strlen(base) + 1);
}

/* The name of both files, without the suffix. */
void scan_file_name(const Scan *s, char out[160])
{
    char label[60], source[84], text[84];
    int n;
    put(text, sizeof text, "{0}", s->source);
    n = strlen(text);
    if (n && text[n - 1] == ':') text[n - 1] = 0;
    safe_name(text, source, sizeof source);
    safe_name(s->label, label, sizeof label);
    sprintf(out, "%.10s_%.2s%.2s%.2s_%s (%s)", s->created, s->created + 11, s->created + 14, s->created + 17, label, source);
}

static void json_text(char **p, const char *text)
{
    *(*p)++ = '"';
    while (*text) {
        unsigned c = get_char(&text);
        if (c == '"' || c == '\\') *(*p)++ = '\\';
        if (c >= 32 && c < 127) *(*p)++ = (char)c;
        else if (c < 0x10000) *p += sprintf(*p, "\\u%04x", c);
        else *p += sprintf(*p, "\\u%04x\\u%04x", 0xD800 | (c - 0x10000) >> 10, 0xDC00 | (c & 0x3FF));
    }
    *(*p)++ = '"';
}

static void json_list(char **p, const char *key, const WORD *v, int count)
{
    int i;
    *p += sprintf(*p, ", \"%s\": [", key);
    for (i = 0; i < count; i++) *p += sprintf(*p, i ? ", %d" : "%d", v[i]);
    *(*p)++ = ']';
}

char *scan_json(const Scan *s, int *length)
{
    int i, n, total = TOTAL(s->geo);
    char *out = malloc(total * 30 + 4000), *p = out;
    if (!out) return NULL;
    p += sprintf(p, "{\"version\": 1, \"label\": ");
    json_text(&p, s->label);
    p += sprintf(p, ", \"created\": \"%s\", \"source\": ", s->created);
    json_text(&p, s->source);
    p += sprintf(p, ", \"geometry\": [%d, %d, %d], \"status\": \"", s->geo.cyls, s->geo.heads, s->geo.spt);
    for (i = 0; i < total; i++) *p++ = (char)('0' + s->status[i]);
    *p++ = '"';
    json_list(&p, "tries", s->tries, total);
    json_list(&p, "ms", s->ms, total);
    p += sprintf(p, ", \"errors\": {");
    for (n = 0, i = 0; i < total; i++)
        if (s->error[i]) p += sprintf(p, n++ ? ", \"%d\": %d" : "\"%d\": %d", i, s->error[i]);
    p += sprintf(p, "}, \"lost\": [");
    for (n = 0, i = 0; i < total; i++)
        if (s->lost[i]) p += sprintf(p, n++ ? ", %d" : "%d", i);
    p += sprintf(p, "]}");
    *length = p - out;
    return out;
}

/* The value that follows "key": in our own JSON files. */
static const char *json_find(const char *text, const char *key)
{
    char quoted[24];
    const char *p;
    sprintf(quoted, "\"%s\"", key);
    p = strstr(text, quoted);
    if (!p) return "";
    for (p += strlen(quoted); *p == ':' || *p == ' '; p++);
    return p;
}

/* XXXX in \uXXXX, or -1. */
static long json_code(const char *p)
{
    static const char HEX[] = "0123456789abcdef0123456789ABCDEF";
    long c = 0;
    int i;
    for (i = 0; i < 4; i++) {
        const char *digit = p[i] ? strchr(HEX, p[i]) : NULL;
        if (!digit) return -1;
        c = c << 4 | ((digit - HEX) & 15);
    }
    return c;
}

static void json_string(const char *p, char *out, int size)
{
    int n = 0;
    if (*p == '"') p++;
    for (; *p && *p != '"' && n < size - 5; p++) {
        long c, low;
        if (*p != '\\') { out[n++] = *p; continue; }
        if (*++p != 'u') { if (!*p) break; out[n++] = *p; continue; }
        if ((c = json_code(p + 1)) < 0) break;
        p += 4;
        if (c >= 0xD800 && c < 0xDC00 && p[1] == '\\' && p[2] == 'u' && (low = json_code(p + 3)) >= 0xDC00) {
            c = 0x10000 + ((c & 0x3FF) << 10) + (low & 0x3FF);
            p += 6;
        }
        n += put_char((unsigned)c, out + n);
    }
    out[n] = 0;
}

static int json_numbers(const char *p, WORD *out, int count)
{
    int n = 0;
    if (*p == '[') p++;
    while (n < count && *p >= '0' && *p <= '9') {
        unsigned long v = strtoul(p, (char **)&p, 10);
        out[n++] = (WORD)(v > 65535 ? 65535 : v);
        while (*p == ',' || *p == ' ' || *p == '\r' || *p == '\n') p++;
    }
    return n;
}

Scan *scan_parse(const char *json, const BYTE *image, DWORD size, const char *name)
{
    Scan *s = calloc(1, sizeof(Scan));
    WORD g[3], *lost = malloc(MAX_SECTORS * sizeof(WORD));
    const char *p;
    int i, n = 0, good = 0;
    if (s && lost && json_numbers(json_find(json, "geometry"), g, 3) == 3) {
        s->geo.cyls = g[0]; s->geo.heads = g[1]; s->geo.spt = g[2];
        if (format_index(s->geo) >= 0) n = TOTAL(s->geo);
    }
    if (n && size == (DWORD)n * SECTOR && (s->data = malloc(size)) != NULL) {
        memcpy(s->data, image, size);
        json_string(json_find(json, "label"), s->label, sizeof s->label);
        json_string(json_find(json, "created"), s->created, sizeof s->created);
        json_string(json_find(json, "source"), s->source, sizeof s->source);
        put(s->name, sizeof s->name, "{0}", name);
        p = json_find(json, "status");
        if (*p == '"') p++;
        for (i = 0; i < n && p[i] >= '0' && p[i] <= '3'; i++) s->status[i] = (BYTE)(p[i] - '0');
        good = i == n && json_numbers(json_find(json, "tries"), s->tries, n) == n &&
               json_numbers(json_find(json, "ms"), s->ms, n) == n;
        p = json_find(json, "errors");
        if (*p == '{') p++;
        while (*p == '"') {
            unsigned long at = strtoul(p + 1, (char **)&p, 10), code;
            while (*p == '"' || *p == ':' || *p == ' ') p++;
            code = strtoul(p, (char **)&p, 10);
            if (at < (DWORD)n) s->error[at] = (WORD)code;
            while (*p == ',' || *p == ' ') p++;
        }
        for (i = json_numbers(json_find(json, "lost"), lost, MAX_SECTORS) - 1; i >= 0; i--)
            if (lost[i] < n) s->lost[lost[i]] = 1;
    }
    free(lost);
    if (good) return s;
    scan_free(s);
    return NULL;
}

/* How a history entry is shown on the list: time, label and drive. */
void history_title(const char *name, char *out, int size)
{
    char label[160], *open, *close;
    if (strlen(name) < 19 || name[10] != '_' || name[17] != '_') { put(out, size, "{0}", name); return; }
    put(label, sizeof label, "{0}", name + 18);
    open = strstr(label, " (");
    close = strrchr(label, ')');
    sprintf(out, "%.10s %.2s:%.2s:%.2s  ", name, name + 11, name + 13, name + 15);
    if (!open || !close || close < open) { add(out, size, "{0}", label); return; }
    *open = *close = 0;
    add(out, size, "{0} ({1}){2}", T(english_of(label)), T(english_of(open + 2)), close + 1);
}
