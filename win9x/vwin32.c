/* Floppy access on Windows 95, 98 and Me.
   These systems have no \\.\A: device. The way in is VWIN32.VXD, which carries out BIOS and MS-DOS
   calls for Win32 programs (MSDN "Using VWIN32 to Carry Out MS-DOS Functions", KB 137176, 174569):
   - INT 13h, the BIOS disk service, for drives on a floppy controller. It names the exact error.
   - INT 25h/26h (or INT 21h/7305h) for drives the BIOS does not know, such as USB ones.
   - INT 21h/440Dh for locking the volume and formatting tracks, with INT 13h/05h as a fallback. */
#include "sd.h"
#include "vwin32.h"

typedef struct {
    Drive base;
    int unit;               /* 0 = A: */
    int bios;               /* 1 = INT 13h, 0 = MS-DOS sector calls */
    int extended;           /* INT 21h/7305h instead of INT 25h/26h */
    int writing, locks, format_lock;
    int chunk;              /* how many sectors one call can carry */
    int used, last_good;    /* whether the disk has answered yet, and a sector that was readable */
    Geo geo;
    DevParams old, now;
    int have_old, changed;
    int method;             /* formatting: 0 = not known yet, 1 = MS-DOS, 2 = BIOS */
    int asked, wrong;       /* MS-DOS calls: whether the driver takes the disk for another format */
    int kept, aside;        /* the cylinder that Windows holds in memory, and one to read instead */
    BYTE seen[MAX_SECTORS]; /* sectors that the next read would get from memory */
    DWORD last;
} Drive9x;

static HANDLE vxd = INVALID_HANDLE_VALUE;

static BOOL real_call(int service, Regs *r)
{
    DWORD got;
    return DeviceIoControl(vxd, service, r, sizeof *r, r, sizeof *r, &got, NULL);
}
VwinCall vwin_call = real_call;

int on_windows_9x(void) { return vwin_call != real_call || (GetVersion() & 0x80000000) != 0; }

/* ---- calls */

#define NO_SERVICE 0x100

/* Returns the BIOS status: 0 = success. */
static int int13(Drive9x *d, int function, int count, int cyl, int head, int sector, const void *data)
{
    Regs r;
    int status;
    memset(&r, 0, sizeof r);
    r.eax = function << 8 | count;
    r.ebx = (DWORD)data;
    r.ecx = (cyl & 0xFF) << 8 | (cyl >> 2 & 0xC0) | sector;
    r.edx = head << 8 | d->unit;
    r.flags = 1;
    if (!vwin_call(VWIN32_INT13, &r)) return NO_SERVICE;
    status = r.eax >> 8 & 0xFF;
    return r.flags & 1 ? (status ? status : 0x20) : 0;
}

/* INT 21h/440Dh. Returns the MS-DOS error, 0 = success. */
static int ioctl(int function, int bx, const void *block, int dx)
{
    Regs r;
    memset(&r, 0, sizeof r);
    r.eax = 0x440D;
    r.ebx = bx;
    r.ecx = 0x0800 | function;
    r.edx = block ? (DWORD)block : (DWORD)dx;
    r.flags = 1;
    if (!vwin_call(VWIN32_IOCTL, &r)) return 1;
    return r.flags & 1 ? (r.eax & 0xFFFF ? r.eax & 0xFFFF : 31) : 0;
}

static int bios_error(int status)
{
    switch (status) {
    case 0x02: return 1122;         /* address mark not found */
    case 0x03: return 19;
    case 0x04: return 27;
    case 0x06: return 1110;
    case 0x08: case 0x09: return 1117;
    case 0x0C: return 1785;
    case 0x10: return 23;
    case 0x31: return 1112;
    case 0x40: return 25;
    case 0x80: return 21;
    }
    return 31;
}

/* INT 25h/26h put the BIOS status in AH and the MS-DOS error in AL. */
static int dos_error(int ax)
{
    static const short LOW[16] = {19, 31, 21, 31, 23, 31, 25, 1785, 27, 31, 29, 30, 31, 31, 31, 1110};
    int high = ax >> 8 & 0xFF, low = ax & 0xFF;
    if (high == 0x02 || high == 0x03 || high == 0x04 || high == 0x10 || high == 0x40) return bios_error(high);
    if (low == 0x02) return 21;
    if (high == 0x80) return 121;
    return low < 16 ? LOW[low] : 31;
}

/* ---- reading and writing */

static int spot13(Drive9x *d, int function, int lba, int count, const BYTE *data)
{
    int track = lba / d->geo.spt;
    return int13(d, function, count, track / d->geo.heads, track % d->geo.heads, lba % d->geo.spt + 1, data);
}

/* One transfer within a track. Returns -1 when it should be split into smaller ones. */
static int transfer_bios(Drive9x *d, int function, int lba, int count, const BYTE *data)
{
    int tries, status, resting = GetTickCount() - d->last > 1500;
    for (tries = 0; ; tries++) {
        status = spot13(d, function, lba, count, data);
        d->last = GetTickCount();
        if (!status) {
            d->used = 1;
            d->last_good = lba;
            return 0;
        }
        int13(d, 0, 0, 0, 0, 0, NULL);                  /* a reset is required after every error */
        if (status == 0x03) return 19;
        if (status == 0x0A) return function == 3 ? 29 : 30;     /* Windows 98 says this about any bad sector */
        if (count > 1 && (status == 0x01 || status == 0x09 || status == NO_SERVICE)) return -1;
        if (status == 0x06) {                           /* reported once after a disk is inserted */
            if (d->used && d->writing) return 1110;
            if (tries < 3) continue;
        }
        if (status == 0x80 || status == 0x31) {
            BYTE test[SECTOR];
            if (tries < 2) continue;
            /* No disk, or a spot so bad that the controller gave up? */
            if (d->last_good >= 0 && d->last_good != lba && !spot13(d, 2, d->last_good, 1, test)) return 121;
            return bios_error(status);
        }
        if (resting && tries < 2) continue;             /* the motor may not be up to speed yet */
        return bios_error(status);
    }
}

/* MS-DOS numbers sectors according to the format it has recognized, so with another one in mind the
   same number would be a different place on the disk. */
static int wrong_format(Drive9x *d)
{
    DevParams p;
    if (!d->asked) {
        d->asked = 1;
        d->wrong = 0;
        memset(&p, 0, sizeof p);
        p.special = 1;                                  /* describe the disk, not the drive */
        if (!d->changed && !ioctl(0x60, d->unit + 1, &p, 0) && p.bpb[1] == 2)
            d->wrong = p.bpb[13] != d->geo.spt;
    }
    return d->wrong;
}

static int transfer_dos(Drive9x *d, int write, int lba, int count, const BYTE *data)
{
    Regs r;
    DiskIo io;
    int failed;
    if (wrong_format(d)) return 1785;
    memset(&r, 0, sizeof r);
    io.start = lba;
    io.count = (WORD)count;
    io.data = (DWORD)data;
    r.ebx = (DWORD)&io;
    r.flags = 1;
    if (d->extended) {
        r.eax = 0x7305;
        r.ecx = 0xFFFFFFFF;
        r.edx = d->unit + 1;
        r.esi = write ? 0x6001 : 0;
        failed = !vwin_call(VWIN32_DRIVEINFO, &r);
    } else {
        r.eax = d->unit;
        r.ecx = 0xFFFF;
        failed = !vwin_call(write ? VWIN32_INT26 : VWIN32_INT25, &r);
    }
    if (failed) return 1;
    if (!(r.flags & 1)) { d->used = 1; return 0; }
    /* 7305h returns extended MS-DOS errors, which are the same numbers as in Windows. */
    if (d->extended) return (r.eax & 0xFFFF) >= 19 && (r.eax & 0xFFFF) <= 31 ? r.eax & 0xFFFF : 31;
    return dos_error(r.eax);
}

static int lock9x(Drive *base);
static void force9x(Drive *base, Geo geo);

/* Windows answers from memory when it can. Measured on Windows 98 SE: INT 13h keeps the last cylinder,
   INT 25h the whole disk, and even a ruined sector seems to hold what was just written to it. So
   before a sector is read again, Windows has to forget it. */
static void forget(Drive9x *d, int cyl)
{
    BYTE data[SECTOR];
    memset(d->seen, 0, sizeof d->seen);
    if (d->bios) {                          /* another cylinder takes the place of this one */
        if (d->aside == cyl || d->aside < 0 || d->aside >= d->geo.cyls) d->aside = cyl ? cyl - 1 : 1;
        if (spot13(d, 2, d->aside * d->geo.heads * d->geo.spt, 1, data)) {
            int13(d, 0, 0, 0, 0, 0, NULL);  /* this works too, but the next time try a better place */
            d->aside = (d->aside + 7) % d->geo.cyls;
        }
    } else {                                /* the end of a lock for formatting means a new disk */
        int locked = d->locks, format_lock = d->format_lock;
        if (!locked && !ioctl(0x4A, d->unit + 1, NULL, 0)) d->locks++;
        if (!format_lock && !ioctl(0x4A, d->unit + 1, NULL, 4)) d->locks++;
        for (; d->locks > 0; d->locks--) ioctl(0x6A, d->unit + 1, NULL, 0);
        if (locked) lock9x(&d->base);
        if (format_lock && !ioctl(0x4A, d->unit + 1, NULL, 4)) d->locks++;
        if (d->changed) ioctl(0x40, d->unit + 1, &d->now, 0);
    }
}

/* Called before each transfer within a track. */
static void avoid_memory(Drive9x *d, int write, int lba, int count)
{
    int cyl = lba / d->geo.spt / d->geo.heads;
    if (d->bios && cyl != d->kept) memset(d->seen, 0, sizeof d->seen);
    if (!write && memchr(d->seen + lba, 1, count)) forget(d, cyl);
    d->kept = cyl;
}

static int transfer(Drive9x *d, int write, int lba, int count, const BYTE *data)
{
    while (count > 0) {
        int run = d->geo.spt - lba % d->geo.spt, e;
        if (run > count) run = count;
        if (run > d->chunk) run = d->chunk;
        avoid_memory(d, write, lba, run);
        e = d->bios ? transfer_bios(d, write ? 3 : 2, lba, run, data) : transfer_dos(d, write, lba, run, data);
        if (e < 0) { d->chunk = d->chunk > 8 ? 8 : 1; continue; }
        if (!e || write) memset(d->seen + lba, 1, run);
        if (e) return e == 1 ? 31 : e;
        lba += run;
        count -= run;
        data += run * SECTOR;
    }
    return 0;
}

static int read9x(Drive *d, int lba, int count, BYTE *data) { return transfer((Drive9x *)d, 0, lba, count, data); }
static int write9x(Drive *d, int lba, int count, const BYTE *data) { return transfer((Drive9x *)d, 1, lba, count, data); }

/* ---- formatting */

static void set_params(Drive9x *d, Geo geo)
{
    static const BYTE TYPE[3] = {7, 2, 1};
    BYTE boot[SECTOR];
    DevParams *p = &d->now;
    int i, k = format_index(geo);
    if (k < 0 || !d->have_old || (d->changed && p->track_sectors == geo.spt)) return;
    *p = d->old;
    standard_boot(geo, boot);
    p->special = 5;                     /* use this BPB from now on; all sectors have one size */
    p->type = d->base.largest.spt == 18 && k == 2 ? 7 : TYPE[k];
    p->cylinders = (WORD)geo.cyls;
    p->media = 0;
    memcpy(p->bpb, boot + 11, 25);
    memset(p->bpb + 25, 0, 6);
    p->track_sectors = (WORD)geo.spt;
    for (i = 0; i < geo.spt; i++) {
        p->sector[i].number = (WORD)(i + 1);
        p->sector[i].size = SECTOR;
    }
    if (!ioctl(0x40, d->unit + 1, p, 0)) d->changed = 1;
}

static int format9x(Drive *base, Geo geo, int track)
{
    Drive9x *d = (Drive9x *)base;
    int cyl = track / geo.heads, head = track % geo.heads, first = track * geo.spt, i, e, claimed = 0;
    BYTE data[SECTOR], fields[MAX_SPT * 4];
    if (!d->format_lock) {              /* a second lock of level 0 allows formatting */
        d->format_lock = 1;
        if (!ioctl(0x4A, d->unit + 1, NULL, 4)) d->locks++;
    }
    force9x(base, geo);
    if (d->method != 2) {
        FormatBlock block;
        BYTE before[SECTOR];
        int readable = 0;
        memset(&block, 0, sizeof block);
        block.head = (WORD)head;
        block.cylinder = (WORD)cyl;
        block.tracks = 1;
        if (!d->method) readable = !read9x(base, first, 1, before);
        /* Windows 98 forgets the parameters when it fails to read a blank disk, and then refuses. */
        set_params(d, geo);
        e = ioctl(0x42, d->unit + 1, &block, 0);
        if (e == 5 && d->changed) {
            d->now.track_sectors = 0;
            set_params(d, geo);
            e = ioctl(0x42, d->unit + 1, &block, 0);
        }
        d->last = GetTickCount();
        memset(d->seen + first, 1, geo.spt);
        if (e == 19 || e == 21) return e;
        if (d->method) return e >= 23 && e <= 31 ? e : e ? 31 : 0;
        /* Some versions report success without touching the disk (KB 174569 describes that for track
           reads and writes), so trust this method only after the contents have really changed. A track
           that was empty before looks the same after formatting: then the BIOS gets a try too. */
        if (!e && !read9x(base, first, 1, data) && (!readable || memcmp(before, data, SECTOR))) {
            d->method = 1;
            return 0;
        }
        if (!d->bios) return !e ? 0 : e == 1 || e == 5 ? 50 : e >= 23 && e <= 31 ? e : 31;
        claimed = !e;
    }
    int13(d, 0x18, 0, geo.cyls - 1, 0, geo.spt, NULL);          /* media type for the data rate */
    for (i = 0; i < geo.spt; i++) {
        fields[i * 4] = (BYTE)cyl;
        fields[i * 4 + 1] = (BYTE)head;
        fields[i * 4 + 2] = (BYTE)(i + 1);
        fields[i * 4 + 3] = 2;                                  /* 512 bytes */
    }
    for (i = 0; ; i++) {
        e = int13(d, 5, geo.spt, cyl, head, 1, fields);
        d->last = GetTickCount();
        d->kept = cyl;
        memset(d->seen + first, 1, geo.spt);
        if (!e) break;
        int13(d, 0, 0, 0, 0, 0, NULL);
        if (e == 0x01 || e == NO_SERVICE) return claimed ? 0 : 50;
        if (claimed) return 0;                                  /* the check that follows will tell */
        if (i == 2 || e == 0x03) return bios_error(e);
    }
    d->method = 2;
    return 0;
}

/* ---- the rest */

static int lock9x(Drive *base)
{
    Drive9x *d = (Drive9x *)base;
    int e;
    if (d->locks) return 0;
    e = ioctl(0x4A, d->unit + 1, NULL, 0);          /* level 0: nobody else may use the disk */
    if (e == 1) return 0;                           /* no locking here, and floppies do not need it */
    if (e) fatal(E_DRIVE, T("Another program is using the disk. Close any file manager windows and files "
                            "opened from it, then try again."));
    d->locks++;
    return 0;
}

static int retries9x(Drive *d, int count) { return -1; }

static void force9x(Drive *d, Geo geo)
{
    Drive9x *own = (Drive9x *)d;
    if (!same_geo(own->geo, geo)) memset(own->seen, 1, sizeof own->seen);      /* the numbers mean other places now */
    own->geo = geo;
    own->asked = 0;
}

static long now9x(Drive *d)
{
    static LARGE_INTEGER rate;
    LARGE_INTEGER t;
    if (!rate.QuadPart && !QueryPerformanceFrequency(&rate)) return GetTickCount();
    QueryPerformanceCounter(&t);
    return (long)(t.QuadPart * 1000 / rate.QuadPart);
}

/* The format according to the boot sector, without asking the system about the disk. */
static int geometry9x(Drive *base, Geo *geo)
{
    BYTE b[SECTOR];
    int i;
    Drive9x *d = (Drive9x *)base;
    if (!d->bios) {                             /* only the driver of the drive knows for sure */
        DevParams p;
        memset(&p, 0, sizeof p);
        p.special = 1;
        if (!ioctl(0x60, d->unit + 1, &p, 0) && p.bpb[1] == 2)
            for (i = 0; i < 3; i++)
                if (p.bpb[13] == FORMATS[i].spt) { *geo = FORMATS[i]; return 1; }
    }
    if (read9x(base, 0, 1, b)) return 0;
    for (i = 0; i < 3; i++)
        if ((b[11] | b[12] << 8) == SECTOR && (b[19] | b[20] << 8) == TOTAL(FORMATS[i]) &&
            b[24] == FORMATS[i].spt && b[26] == 2) {
            *geo = FORMATS[i];
            return 1;
        }
    return 0;
}

static void close9x(Drive *base)
{
    Drive9x *d = (Drive9x *)base;
    if (d->changed) {
        d->old.special = 4;
        ioctl(0x40, d->unit + 1, &d->old, 0);
    }
    while (d->locks-- > 0) ioctl(0x6A, d->unit + 1, NULL, 0);
    if (vxd != INVALID_HANDLE_VALUE) CloseHandle(vxd);
    vxd = INVALID_HANDLE_VALUE;
    free(d);
}

static int open_vxd(void)
{
    if (vwin_call != real_call || vxd != INVALID_HANDLE_VALUE) return 1;
    vxd = CreateFileA("\\\\.\\vwin32", 0, 0, NULL, 0, FILE_FLAG_DELETE_ON_CLOSE, NULL);
    return vxd != INVALID_HANDLE_VALUE;
}

/* The drive type from its device parameters: -1 when it is not a floppy drive. */
static int floppy_type(int unit, DevParams *p)
{
    memset(p, 0, sizeof *p);
    if (ioctl(0x60, unit + 1, p, 0)) return unit < 2 ? 7 : -1;
    return p->type == 0 || p->type == 1 || p->type == 2 || p->type == 7 || p->type == 9 ? p->type : -1;
}

int list_floppies(char letters[26])
{
    DWORD drives = vwin_call != real_call ? 1 : GetLogicalDrives();
    char root[] = "A:\\";
    DevParams p;
    int i, n = 0, opened = vxd == INVALID_HANDLE_VALUE;
    if (!on_windows_9x() || !open_vxd()) return 0;
    for (i = 0; i < 26; i++) {
        root[0] = (char)('A' + i);
        if (drives >> i & 1 && (vwin_call != real_call || GetDriveTypeA(root) == DRIVE_REMOVABLE) &&
            floppy_type(i, &p) >= 0) letters[n++] = root[0];
    }
    if (opened && vxd != INVALID_HANDLE_VALUE) { CloseHandle(vxd); vxd = INVALID_HANDLE_VALUE; }
    return n;
}

/* An error that proves that there is a disk: some sector could not be read from it. */
#define SPECIFIC(e) (is_media_code(e) && (e) != 31)

Drive *vwin32_open(char letter, int write)
{
    Drive9x *d = calloc(1, sizeof(Drive9x));
    BYTE data[SECTOR];
    int e = 21, type;
    if (!d) fatal(E_DRIVE, T("Not enough memory for the buffer."));
    if (!open_vxd()) { free(d); fatal(E_DRIVE, T("The system denied access to the drive.")); }
    sprintf(d->base.name, "%c:", letter);
    d->base.read = read9x; d->base.write = write9x; d->base.format_track = format9x;
    d->base.lock = lock9x; d->base.set_retries = retries9x; d->base.geometry = geometry9x;
    d->base.needs_boot = 1;                         /* measured on Windows 98 SE, both with INT 13h and INT 25h */
    d->base.set_geometry = force9x; d->base.now = now9x; d->base.close = close9x;
    d->unit = letter - 'A';
    d->writing = write;
    d->last_good = -1;
    d->chunk = MAX_SPT;
    d->geo = FORMATS[0];
    d->asked = 1;                                   /* sector 0 is in the same place in every format */
    type = floppy_type(d->unit, &d->old);
    d->have_old = d->old.bpb[1] == 2;               /* 512 bytes per sector: the block was filled in */
    d->base.largest = FORMATS[type == 1 ? 2 : type == 0 || type == 2 ? 1 : 0];
    d->kept = d->aside = -1;
    if (d->unit < 2) {
        d->bios = 1;
        e = read9x(&d->base, 0, 1, data);
    }
    if (e && !(d->bios && SPECIFIC(e))) {
        int bios_said = e, other;                   /* the BIOS may not know this drive */
        d->bios = 0;
        e = read9x(&d->base, 0, 1, data);
        if (e && !SPECIFIC(e)) {
            d->extended = 1;
            other = read9x(&d->base, 0, 1, data);
            if (!other || SPECIFIC(other)) e = other;
            else d->extended = 0;
        }
        if (e && !SPECIFIC(e)) {
            close9x(&d->base);
            if (e == 31 && bios_said == 31) raise_for(e);
            fatal(E_DRIVE, T("There is no disk in the drive, or the drive is not ready."));
        }
    }
    if (!d->bios) memset(d->seen, 1, sizeof d->seen);       /* from before, for example from Explorer */
    d->used = d->asked = 0;
    return &d->base;
}
