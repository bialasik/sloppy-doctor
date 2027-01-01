/* Runs the engine on a simulated disk, for check.py. The disk is reached directly ("sim") or through
   vwin32.c and a pretended BIOS and MS-DOS ("bios" and its variants), which follows the documentation
   and refuses calls that a real one would refuse.

   sdtest MODE IMAGE FAULTS SPT OUT OPERATION [ARGUMENTS] */
#include "sd.h"
#include "vwin32.h"
#include "store.h"

static SimDrive *disk;
static const char *mode;
static int locks, format_locks, changed = 1, needs_reset, params_set, refused, max_count = 99;
static DevParams params;
/* Like Windows 98, which answers from memory when it can: INT 13h from the last cylinder, MS-DOS calls
   from everything since the disk was locked for formatting. Checks need the disk itself, so reading a
   sector again while it is in memory counts as a mistake. */
static int kept_cyl = -1;
static BYTE kept[MAX_SECTORS];

static int is(const char *name) { return !strcmp(mode, name); }

/* Windows 98 has to recognize a disk first, and without the first sector it refuses all the others. */
static int hidden(void) { return is("win98") && disk->fault[0] && disk->fault[0] != 'w'; }

static void remember(int lba, int count, int write, int failed)
{
    if (!write && memchr(kept + lba, 1, count)) refused++;
    if (!failed || write) memset(kept + lba, 1, count);
}

static int status_of(int e)
{
    switch (e) {
    case 0: return 0;
    case 19: return 0x03;
    }
    if (is("win98")) return 0x0A;           /* the same for every kind of damage */
    switch (e) {
    case 23: return 0x10;
    case 27: return 0x04;
    case 1785: return 0x02;
    }
    return 0x20;
}

static BOOL answer(Regs *r, int status, int ah)
{
    if (status) { r->eax = ah ? status << 8 : status; r->flags |= 1; }
    else { r->eax = 0; r->flags &= ~1; }
    return TRUE;
}

static BOOL bios(Regs *r)
{
    int ah = r->eax >> 8 & 0xFF, al = r->eax & 0xFF, sector = r->ecx & 0x3F, head = r->edx >> 8 & 0xFF;
    int cyl = (r->ecx >> 8 & 0xFF) | (r->ecx & 0xC0) << 2, spt = disk->geo.spt, lba, i, e;
    if (is("usb") || is("ext")) return answer(r, 0x01, 1);
    if (ah == 0) { needs_reset = 0; return answer(r, 0, 1); }
    if ((r->edx & 0xFF) != 0) return answer(r, 0x80, 1);
    if (is("nodisk")) { needs_reset = 1; return answer(r, 0x80, 1); }
    if (needs_reset) { refused++; return answer(r, 0x20, 1); }
    if (changed && ah != 0x18) { changed = 0; needs_reset = 1; return answer(r, 0x06, 1); }
    lba = (cyl * 2 + head) * spt + sector - 1;
    if (ah == 2 || ah == 3) {
        if (al > max_count) { needs_reset = 1; return answer(r, 0x09, 1); }
        if (!al || !sector || cyl > 79 || head > 1) { refused++; return answer(r, 0x01, 1); }
        if (sector + al - 1 > spt) { needs_reset = 1; return answer(r, 0x04, 1); }
        if (hidden()) { needs_reset = 1; params_set = 0; return answer(r, 0x0A, 1); }
        e = ah == 2 ? disk->base.read(&disk->base, lba, al, (BYTE *)r->ebx) :
                      disk->base.write(&disk->base, lba, al, (const BYTE *)r->ebx);
        needs_reset = e != 0;
        if (cyl != kept_cyl) memset(kept, 0, sizeof kept);
        kept_cyl = cyl;
        remember(lba, al, ah == 3, e);
        return answer(r, status_of(e), 1);
    }
    if (ah == 0x18) return answer(r, sector == spt && cyl == 79 ? 0 : 0x0C, 1);
    if (ah == 5) {
        const BYTE *f = (const BYTE *)r->ebx;
        if (is("win98")) { needs_reset = 1; return answer(r, 0x0A, 1); }
        for (i = 0; i < al; i++)
            if (f[i * 4] != cyl || f[i * 4 + 1] != head || f[i * 4 + 2] != i + 1 || f[i * 4 + 3] != 2) refused++;
        if (al != spt) refused++;
        return answer(r, status_of(disk->base.format_track(&disk->base, disk->geo, cyl * 2 + head)), 1);
    }
    return answer(r, 0x01, 1);
}

static BOOL ioctl(Regs *r)
{
    int function = r->ecx & 0xFF, drive = r->ebx & 0xFF, level = r->ebx >> 8 & 0xFF, e;
    if ((r->eax & 0xFFFF) != 0x440D || (r->ecx >> 8 & 0xFF) != 8) { refused++; return answer(r, 1, 0); }
    if (drive != 1) return answer(r, 15, 0);
    switch (function) {
    case 0x60: {
        BYTE boot[SECTOR];
        DevParams *p = (DevParams *)r->edx;
        if (p->special & 1 && hidden()) return answer(r, 5, 0);
        standard_boot(p->special & 1 ? disk->geo : FORMATS[0], boot);
        memset(p, 0, 7 + 31);
        p->type = 7; p->cylinders = 80;
        memcpy(p->bpb, boot + 11, 25);
        return answer(r, 0, 0);
    }
    case 0x40:
        params = *(DevParams *)r->edx;
        params_set = params.special == 5;
        if (params.special == 5 && (params.track_sectors != disk->geo.spt || params.sector[0].number != 1 ||
            params.sector[params.track_sectors - 1].size != SECTOR || (params.bpb[13] | params.bpb[14] << 8) != disk->geo.spt)) refused++;
        return answer(r, 0, 0);
    case 0x4A:
        if (is("busy")) return answer(r, 32, 0);
        if (level) return answer(r, 1, 0);
        if ((r->edx & 0xFFFF) == 4) {
            if (!locks) return answer(r, 5, 0);
            format_locks++;
        }
        locks++;
        return answer(r, 0, 0);
    case 0x6A:
        if (!locks) { refused++; return answer(r, 5, 0); }
        locks--;
        if (format_locks && !locks) {           /* the disk is recognized anew */
            format_locks = params_set = 0;
            memset(kept, 0, sizeof kept);
        }
        return answer(r, 0, 0);
    case 0x42: {
        const FormatBlock *b = (const FormatBlock *)r->edx;
        if (is("no42")) return answer(r, 1, 0);
        if (!format_locks || !params_set) return answer(r, 5, 0);
        if (is("silent42")) return answer(r, 0, 0);
        e = disk->base.format_track(&disk->base, disk->geo, b->cylinder * 2 + b->head);
        if (!e && disk->fault[(b->cylinder * 2 + b->head) * disk->geo.spt] == 'x') e = 27;     /* it verifies too */
        return answer(r, e, 0);
    }
    }
    refused++;
    return answer(r, 1, 0);
}

static BOOL pretend(int service, Regs *r)
{
    const DiskIo *io = (const DiskIo *)r->ebx;
    int write, e;
    if (service == VWIN32_INT13) return bios(r);
    if (service == VWIN32_IOCTL) return ioctl(r);
    write = service == VWIN32_INT26;
    if (is("nodisk")) return answer(r, 0x8002, 0);
    if (service == VWIN32_DRIVEINFO) {
        if ((r->eax & 0xFFFF) != 0x7305 || r->ecx != 0xFFFFFFFF || r->edx != 1) refused++;
        write = r->esi & 1;
    } else {
        if (is("ext")) return answer(r, 0x0001, 0);
        if (r->eax != 0 || (r->ecx & 0xFFFF) != 0xFFFF) refused++;
    }
    if (io->start + io->count > (DWORD)TOTAL(disk->geo)) { refused++; return answer(r, 0x0408, 0); }
    if (write && !locks) refused++;
    e = write ? disk->base.write(&disk->base, io->start, io->count, (const BYTE *)io->data) :
                disk->base.read(&disk->base, io->start, io->count, (BYTE *)io->data);
    remember(io->start, io->count, write, e);
    if (service == VWIN32_DRIVEINFO) return answer(r, e == 1785 ? 26 : e, 0);
    return answer(r, e == 19 ? 0x0300 : e == 23 ? 0x1004 : e == 27 ? 0x0408 : e ? 0x0207 : 0, 0);
}

/* ---- */

static FILE *out;

static void dump_flags(const char *name, const BYTE *set)
{
    int i;
    fprintf(out, "%s", name);
    for (i = 0; i < MAX_SECTORS; i++) if (set[i]) fprintf(out, " %d", i);
    fprintf(out, "\n");
}

static void dump_scan(const char *name, const Scan *s)
{
    int i, n = TOTAL(s->geo);
    fprintf(out, "%s.status ", name);
    for (i = 0; i < n; i++) fprintf(out, "%d", s->status[i]);
    fprintf(out, "\n%s.tries", name);
    for (i = 0; i < n; i++) fprintf(out, " %d", s->tries[i]);
    fprintf(out, "\n%s.ms", name);
    for (i = 0; i < n; i++) fprintf(out, " %d", s->ms[i]);
    fprintf(out, "\n%s.error", name);
    for (i = 0; i < n; i++) fprintf(out, " %d", s->error[i]);
    fprintf(out, "\n");
}

static void dump_data(const char *path, const char *suffix, const BYTE *data, int size)
{
    char name[MAX_PATH];
    sprintf(name, "%s.%s", path, suffix);
    write_file(name, data, size);
}

static BYTE *load(const char *path, int size)
{
    FILE *f = fopen(path, "rb");
    BYTE *data = calloc(size, 1);
    if (!f || (int)fread(data, 1, size, f) != size) { printf("cannot read %s\n", path); exit(2); }
    fclose(f);
    return data;
}

static void dump_report(const Report *r)
{
    int i;
    dump_flags("rewritten", r->rewritten);
    dump_flags("formatted", r->formatted);
    dump_flags("revived", r->revived);
    dump_flags("defects", r->defect);
    dump_flags("skipped", r->skipped);
    dump_flags("retired", r->retired);
    dump_flags("lost", r->lost);
    fprintf(out, "moved");
    for (i = 0; i < MAX_SECTORS; i++) if (r->moved[i] >= 0) fprintf(out, " %d:%d", i, r->moved[i]);
    fprintf(out, "\nnotes %s\n", r->notes);
}

static void dump_compare(const Scan *a, const Scan *b)
{
    BYTE change[MAX_SECTORS];
    Fat *va = scan_volume(a), *vb = scan_volume(b);
    FileChange *files;
    char x[200];
    int i, count;
    compare(a, va, b, vb, change);
    fprintf(out, "changes");
    for (i = 0; i < MAX_SECTORS; i++) if (change[i]) fprintf(out, " %d:%d", i, change[i]);
    fprintf(out, "\n");
    files = compare_files(a, va, b, vb, &count);
    for (i = 0; i < count; i++) fprintf(out, "file %s|%s|%s|%s\n", files[i].path, files[i].before, files[i].after, files[i].verdict);
    free(files);
    fprintf(out, "described");
    for (i = 0; vb && i < TOTAL(b->geo); i += 7) { fat_describe(vb, i, x, sizeof x); fprintf(out, " <%s>", x); }
    fprintf(out, "\n");
    fat_close(va);
    fat_close(vb);
}

int main(int argc, char **argv)
{
    int total, i, lba, chance, all;
    char kind, line[80];
    const char *op, *path;
    FILE *f;
    Geo geo = {80, 2, 18}, found;
    Scan *scan, *after;
    if (argc < 7) return 2;
    text_init();
    mode = argv[1];
    geo.spt = atoi(argv[4]);
    path = argv[5];
    op = argv[6];
    total = TOTAL(geo);
    disk = sim_open(load(argv[2], total * SECTOR), geo);
    f = fopen(argv[3], "r");
    while (f && fgets(line, sizeof line, f))
        if (sscanf(line, "%d %c %d", &lba, &kind, &chance) == 3) { disk->fault[lba] = kind; disk->chance[lba] = (BYTE)chance; }
    if (f) fclose(f);
    {
        char name[MAX_PATH];
        sprintf(name, "%s.txt", path);
        out = fopen(name, "w");
    }
    job.to = 1000;
    if (!is("sim")) {
        disk->recognized = 0;
        disk->forced = geo;
        vwin_call = pretend;
        if (is("limit8")) max_count = 8;
        if (is("limit1")) max_count = 1;
    }
    if (setjmp(job.escape)) {
        fprintf(out, "fatal %d %s\n", job.kind, job.error);
        dump_data(path, "disk", disk->image, total * SECTOR);
        if (job.drive) job.drive->close(job.drive);
        fprintf(out, "state %d %d %d\n", locks, params_set, refused);
        fclose(out);
        return 0;
    }
    job.drive = is("sim") ? &disk->base : vwin32_open('A', strcmp(op, "scan") != 0);
    if (!detect_format(&found)) fprintf(out, "nothing readable\n");
    fprintf(out, "found %d\n", found.spt);
    if (!strcmp(op, "low")) scan = blank_scan(geo, "x");
    else if (!strcmp(op, "force")) scan = scan_new(geo, "Scan", "");
    else scan = scan_disk(geo, 3, "Scan", argc > 7 && !strcmp(op, "scan") ? atoi(argv[7]) : 1, NULL, NULL);
    dump_scan("scan", scan);
    dump_data(path, "scan", scan->data, total * SECTOR);
    if (!strcmp(op, "rescue")) {
        fprintf(out, "rescued %d\n", rescue(scan, atoi(argv[7])));
        dump_scan("after", scan);
    } else if (!strcmp(op, "repair")) {         /* fix_weak allow_format mark_bad overwrite_lost force contrast [only] */
        Options o;
        BYTE only[MAX_SECTORS];
        Report *r;
        memset(&o, 0, sizeof o);
        memset(only, 0, sizeof only);
        o.fix_weak = atoi(argv[7]); o.allow_format = atoi(argv[8]); o.mark_bad = atoi(argv[9]);
        o.overwrite_lost = atoi(argv[10]); o.force = atoi(argv[11]); o.contrast = atoi(argv[12]);
        for (i = 13; i < argc; i++) only[atoi(argv[i])] = 1;
        if (argc > 13) o.only = only;
        r = repair(scan, &o);
        dump_report(r);
        after = argc > 13 ? verify_sectors(scan, r, only, 3) : verify(scan, r, 3, 1);
        dump_scan("after", after);
        dump_compare(scan, after);
    } else if (!strcmp(op, "force")) {          /* without a scan: allow_format sectors */
        Options o;
        BYTE only[MAX_SECTORS];
        Report *r;
        memset(&o, 0, sizeof o);
        memset(only, 0, sizeof only);
        o.allow_format = atoi(argv[7]);
        o.force = 6;
        for (i = 8; i < argc; i++) only[atoi(argv[i])] = 1;
        o.only = only;
        scan = renew(scan, &o, 3);
        dump_scan("copy", scan);
        r = repair(scan, &o);
        dump_report(r);
        after = verify_sectors(scan, r, only, 3);
        dump_scan("after", after);
        dump_compare(scan, after);
    } else if (!strcmp(op, "low")) {
        after = low_format(scan, 3, atoi(argv[7]));
        dump_scan("after", after);
    } else if (!strcmp(op, "pool") || !strcmp(op, "full")) {    /* serial, sectors left out */
        BYTE pool[MAX_SECTORS], dropped[MAX_SECTORS];
        Layout layout;
        memset(pool, 0, sizeof pool);
        memset(pool, 1, total);
        for (i = 8; i < argc; i++) {
            int from, to;
            if (sscanf(argv[i], "%d-%d", &from, &to) == 2) memset(pool + from, 0, to - from + 1);
        }
        format_pool(scan, pool, strtoul(argv[7], NULL, 0), &layout, dropped);
        fprintf(out, "layout %d %d %d %d %d\n", layout.fat_start, layout.data_start, layout.nfats, layout.root_entries, layout.space);
        dump_flags("dropped", dropped);
        after = verify_format(scan, &layout, 3);
        dump_scan("after", after);
        dump_compare(scan, after);
    } else if (!strcmp(op, "image")) {
        BYTE *image = load(argv[7], total * SECTOR);
        all = write_image(image, geo, atoi(argv[8]), NULL);
        fprintf(out, "failed %d\n", all);
        after = scan_disk(geo, 3, "After writing", 1, NULL, NULL);
        dump_scan("after", after);
    } else if (!strcmp(op, "store")) {
        char (*names)[160], title[200];
        int damaged;
        lstrcpynA(history, argv[7], MAX_PATH);
        fprintf(out, "saved %d %s\n", store_save(scan), scan->name);
        all = store_list(&names);
        for (i = 0; i < all; i++) {
            history_title(names[i], title, sizeof title);
            after = store_load(names[i]);
            fprintf(out, "entry %s|%s|%d\n", names[i], title, after != NULL);
            if (after) dump_scan(names[i], after);
        }
        i = store_extract(scan, argv[8], &damaged);
        fprintf(out, "extracted %d %d\n", i, damaged);
    }
    dump_data(path, "disk", disk->image, total * SECTOR);
    job.drive->close(job.drive);
    fprintf(out, "state %d %d %d\n", locks, params_set, refused);
    fclose(out);
    return 0;
}
