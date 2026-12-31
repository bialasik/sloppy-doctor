/* Interface languages. The source text is English; build.py makes texts.h from
   ../sloppydoctor/polish.py. */
#include "sd.h"
#include <stdarg.h>
#include "texts.h"

int polish;
static char *translated[TEXTS];

#ifdef WIN9X
static CRITICAL_SECTION guard;

/* Windows without the Central European code page would show wrong letters, so it gets plain ones. */
static char plain(char c)
{
    static const char FROM[] = "\xB9\xE6\xEA\xB3\xF1\xF3\x9C\x9F\xBF\xA5\xC6\xCA\xA3\xD1\xD3\x8C\x8F\xAF";
    static const char TO[] = "acelnoszzACELNOSZZ";
    const char *p = c ? strchr(FROM, c) : NULL;
    return p ? TO[p - FROM] : c;
}

unsigned get_char(const char **p)
{
    WCHAR wide = (BYTE)**p;
    MultiByteToWideChar(CP_ACP, 0, (*p)++, 1, &wide, 1);
    return wide;
}

int put_char(unsigned c, char *out)
{
    WCHAR wide = c > 0xFFFF ? '?' : (WCHAR)c;
    return WideCharToMultiByte(CP_ACP, 0, &wide, 1, out, 4, NULL, NULL);
}

unsigned oem_char(BYTE c)
{
    WCHAR wide = c;
    MultiByteToWideChar(CP_OEMCP, 0, (char *)&c, 1, &wide, 1);
    return wide;
}

void text_init(void)
{
    int i, central = GetACP() == 1250;
    InitializeCriticalSection(&guard);
    for (i = 0; i < TEXTS; i++) {
        char *p = translated[i] = strdup(CATALOG[i].polish);
        if (!central && p)
            for (; *p; p++) *p = plain(*p);
    }
}

static int next_slot(void)
{
    static int at;
    int slot;
    EnterCriticalSection(&guard);
    slot = at = (at + 1) % 60;
    LeaveCriticalSection(&guard);
    return slot;
}

#else
void text_init(void)
{
    int i;
    for (i = 0; i < TEXTS; i++) translated[i] = (char *)CATALOG[i].polish;
}

unsigned get_char(const char **p)
{
    const BYTE *s = (const BYTE *)*p;
    int more = s[0] >= 0xF0 ? 3 : s[0] >= 0xE0 ? 2 : s[0] >= 0xC0 ? 1 : 0, i;
    unsigned c = more ? s[0] & 0x3F >> more : s[0];
    for (i = 1; i <= more && (s[i] & 0xC0) == 0x80; i++) c = c << 6 | (s[i] & 0x3F);
    *p += i;
    return c;
}

int put_char(unsigned c, char *out)
{
    int more = c < 0x80 ? 0 : c < 0x800 ? 1 : c < 0x10000 ? 2 : 3, i;
    if (c >= 0xD800 && c < 0xE000) { c = 0xFFFD; more = 2; }        /* half of a pair */
    for (i = more; i > 0; i--, c >>= 6) out[i] = (char)(0x80 | (c & 0x3F));
    out[0] = (char)(more ? (0xFF00 >> (more + 1) & 0xFF) | c : c);
    return more + 1;
}

unsigned oem_char(BYTE c) { return c < 128 ? c : CP852[c - 128]; }

static int next_slot(void)
{
    static unsigned at;
    return __atomic_add_fetch(&at, 1, __ATOMIC_RELAXED) % 60;
}
#endif

void set_polish(int on) { polish = on; }

const char *T(const char *english)
{
    int low = 0, high = TEXTS - 1;
    const char *shown = strchr(english, '|');
    while (polish && low <= high) {
        int mid = (low + high) / 2, order = strcmp(english, CATALOG[mid].english);
        if (!order) return translated[mid] ? translated[mid] : english;
        if (order < 0) high = mid - 1;
        else low = mid + 1;
    }
    return shown ? shown + 1 : english;
}

const char *english_of(const char *label)
{
    int i;
    for (i = 0; i < TEXTS; i++)
        if (!strcmp(label, CATALOG[i].polish)) return CATALOG[i].english;
    return label;
}

const char *N(long number)
{
    static char ring[60][24];
    char *out = ring[next_slot()];
    sprintf(out, "%ld", number);
    return out;
}

static void fill(char *out, int size, const char *text, va_list list)
{
    const char *arg[10], *p;
    int top = -1, i, n = 0;
    for (p = text; *p; p++)
        if (p[0] == '{' && p[1] >= '0' && p[1] <= '9' && p[1] - '0' > top) top = p[1] - '0';
    for (i = 0; i <= top; i++) arg[i] = va_arg(list, const char *);
    for (p = text; *p && n < size - 1; p++) {
        if (p[0] == '{' && p[1] >= '0' && p[1] <= '9' && strchr(p, '}')) {
            const char *s = arg[p[1] - '0'];
            while (*s && n < size - 1) out[n++] = *s++;
            p = strchr(p, '}');
        } else out[n++] = *p;
    }
    out[n] = 0;
}

void put(char *out, int size, const char *text, ...)
{
    va_list list;
    va_start(list, text);
    fill(out, size, text, list);
    va_end(list);
}

void add(char *out, int size, const char *text, ...)
{
    int n = strlen(out);
    va_list list;
    va_start(list, text);
    if (n < size - 1) fill(out + n, size - n, text, list);
    va_end(list);
}
