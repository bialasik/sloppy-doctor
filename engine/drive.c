/* Error codes and the simulated drive. */
#include "sd.h"
#if defined(_WIN32) && !defined(WIN9X)
__declspec(dllimport) void __stdcall Sleep(unsigned long ms);
#elif !defined(_WIN32)
#include <unistd.h>
#define Sleep(ms) usleep((ms) * 1000)
#endif

/* Only these codes describe a damaged spot on the disk. Any other code stops the work, so that an
   empty drive does not look like 2880 bad sectors. */
int is_media_code(int code)
{
    static const short CODES[] = {23, 25, 27, 29, 30, 31, 121, 1117, 1122, 1123, 1785, 0};
    int i;
    for (i = 0; CODES[i]; i++)
        if (CODES[i] == code) return 1;
    return 0;
}

void error_text(int code, char *out, int size)
{
    const char *text = NULL;
    switch (code) {
    case 5: text = T("access denied"); break;
    case 19: text = T("the disk is write-protected"); break;
    case 21: text = T("the drive is not ready (no disk?)"); break;
    case 23: text = T("data error (CRC)"); break;
    case 25: text = T("the head cannot find the track"); break;
    case 27: text = T("sector not found"); break;
    case 29: text = T("write error"); break;
    case 30: text = T("read error"); break;
    case 31: text = T("the device reports a failure"); break;
    case 121: text = T("the drive timed out"); break;
    case 1110: text = T("the disk was changed"); break;
    case 1112: text = T("no disk in the drive"); break;
    case 1117: text = T("I/O error"); break;
    case 1122: text = T("sector header not found"); break;
    case 1123: text = T("wrong track number in the sector header"); break;
    case 1785: text = T("unrecognized or unformatted disk"); break;
    }
    if (text) put(out, size, text);
    else put(out, size, T("system error {0}"), N(code));
}

int explain(int code, char *out, int size)
{
    char text[TEXT_SIZE];
    const char *rest = text;
    unsigned first;
    int n;
    if (code == 19) {
        put(out, size, T("The disk is write-protected. Close the write-protect tab in the corner of the disk and "
                         "try again."));
        return E_PROTECTED;
    }
    if (code == 5) { put(out, size, T("The system denied access to the drive.")); return E_DENIED; }
    if (code == -1) { put(out, size, "{0}", job.reason); return E_DRIVE; }
    error_text(code, text, sizeof text);
    first = get_char(&rest);
    if (first >= 'a' && first <= 'z') first -= 32;
    n = put_char(first, out);
    put(out + n, size - n, "{0}.", rest);
    return E_DRIVE;
}

/* ---- simulator. Kinds of faults:
   d - damaged data (CRC); rewriting removes the fault
   w - reads succeed only sometimes; rewriting removes the fault
   h - destroyed sector header; only formatting the track helps
   s - worn surface; comes back to life after many writes (SOFT_WRITES)
   x - physically damaged surface; nothing helps */
#define SOFT_WRITES 90

static int spend(SimDrive *d, long us)
{
    d->clock += us;
    if (d->speed) Sleep(us / 1000 * d->speed / 100);
    if (d->unplug_after >= 0 && --d->unplug_after < 0) { d->unplug_after = 0; return 55; }
    return 0;
}

static int lucky(const SimDrive *d, int lba)
{
    static DWORD seed = 1;          /* the same luck on every system */
    if (d->chance[lba] >= 100 || !d->chance[lba]) return d->chance[lba] != 0;
    seed = seed * 214013 + 2531011;
    return (seed >> 16 & 0x7FFF) % 100 < d->chance[lba];
}

static int sim_read(Drive *base, int lba, int count, BYTE *data)
{
    SimDrive *d = (SimDrive *)base;
    Geo seen = d->forced.spt || !d->recognized ? d->forced : d->geo;
    int i, e;
    if (!same_geo(seen, d->geo)) return 1785;
    for (i = lba; i < lba + count; i++)
        if (d->fault[i] && !lucky(d, i)) {
            e = spend(d, 1200000);
            return e ? e : d->fault[i] == 'h' ? 27 : 23;
        }
    if ((e = spend(d, 80000 + 11000L * count)) != 0) return e;
    memcpy(data, d->image + lba * SECTOR, count * SECTOR);
    return 0;
}

static int sim_write(Drive *base, int lba, int count, const BYTE *data)
{
    SimDrive *d = (SimDrive *)base;
    int i, e;
    if (d->protect) return 19;
    if ((e = spend(d, 80000 + 11000L * count)) != 0) return e;
    for (i = lba; i < lba + count; i++, data += SECTOR) {
        if (d->fault[i] == 'h') return 27;
        if (d->fault[i] == 's') d->hits[i]++;
        if (d->fault[i] == 'd' || d->fault[i] == 'w' || d->hits[i] >= SOFT_WRITES) d->fault[i] = 0;
        memcpy(d->image + i * SECTOR, data, SECTOR);
    }
    return 0;
}

static int sim_format(Drive *base, Geo geo, int track)
{
    SimDrive *d = (SimDrive *)base;
    int i, e, first = track * geo.spt, end = first + geo.spt;
    if (d->protect) return 19;
    if (!d->format_supported) return 50;
    if ((e = spend(d, 400000)) != 0) return e;
    d->forced = geo;
    if (d->wipes_all) { first = 0; end = TOTAL(geo); }
    for (i = first; i < end; i++) {
        memset(d->image + i * SECTOR, 0xF6, SECTOR);
        if (d->fault[i] != 'x' && d->fault[i] != 's') d->fault[i] = 0;
    }
    return 0;
}

static int sim_lock(Drive *d) { return ((SimDrive *)d)->protect ? 19 : 0; }
static int sim_retries(Drive *d, int count) { return 3; }
static void sim_force(Drive *d, Geo geo) { ((SimDrive *)d)->forced = geo; }
static long sim_now(Drive *d) { return ((SimDrive *)d)->clock / 1000; }
static void sim_close(Drive *d) { }             /* the simulated disk outlives a job */

static int sim_geometry(Drive *d, Geo *geo)
{
    *geo = ((SimDrive *)d)->geo;
    return ((SimDrive *)d)->recognized;
}

SimDrive *sim_open(BYTE *image, Geo geo)
{
    SimDrive *d = calloc(1, sizeof(SimDrive));
    if (!d || !image) { free(d); return NULL; }
    strcpy(d->base.name, "Simulation");
    d->base.read = sim_read; d->base.write = sim_write; d->base.format_track = sim_format;
    d->base.lock = sim_lock; d->base.set_retries = sim_retries; d->base.geometry = sim_geometry;
    d->base.set_geometry = sim_force; d->base.now = sim_now; d->base.close = sim_close;
    d->base.largest = geo.spt >= 15 ? FORMATS[0] : FORMATS[1];
    d->geo = geo;
    d->image = image;
    d->recognized = d->format_supported = 1;
    d->unplug_after = -1;
    return d;
}

static void fault(SimDrive *d, int lba, char kind, int chance)
{
    d->fault[lba] = kind;
    d->chance[lba] = (BYTE)chance;
}

static int demo_sector(const Fat *f, const char *path, int index)
{
    int i;
    for (i = 0; i < f->files; i++)
        if (!strcmp(f->file[i].path, path)) return fat_first(f, f->file[i].cluster[index]);
    return 0;
}

SimDrive *demo_open(void)
{
    SimDrive *d = sim_open(make_demo_disk(), FORMATS[0]);
    Fat *f = d ? fat_open(d->image, FORMATS[0], NULL) : NULL;
    int i;
    if (!f) return d;
    d->speed = 12;
    fault(d, 4, 'd', 0); fault(d, 2300, 'd', 0); fault(d, 2301, 'd', 0);
    fault(d, 2419, 'h', 0); fault(d, 2600, 'x', 0);
    for (i = 100; i < 109; i++) fault(d, demo_sector(f, "PHOTO.BMP", i), 'w', 45);
    for (i = 60; i < 64; i++) fault(d, demo_sector(f, "THESIS.DOC", i), 'd', 18);
    fault(d, 2700, 's', 0); fault(d, 2701, 's', 0);
    fault(d, demo_sector(f, "GAME.EXE", 500), 's', 0);
    fault(d, demo_sector(f, "GAME.EXE", 300), 'x', 30);
    fault(d, demo_sector(f, "BUDGET.XLS", 20), 'd', 0);
    fat_close(f);
    return d;
}
