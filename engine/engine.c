/* Scanning, data rescue, repair and comparison of floppy disks. */
#include "sd.h"
#ifndef WIN9X
#include <time.h>
#endif

Job job;

/* ---- errors, progress and the drive */

void fatal(int kind, const char *message)
{
    char text[TEXT_SIZE];
    put(text, sizeof text, "{0}", message);         /* `message` may be job.error itself */
    if (job.context[0]) put(job.error, sizeof job.error, job.context, text);
    else strcpy(job.error, text);
    job.context[0] = 0;
    job.kind = kind;
    longjmp(job.escape, 1);
}

int attempt(void (*work)(void *), void *arg)
{
    jmp_buf outer;
    int failed;
    memcpy(outer, job.escape, sizeof outer);
    failed = setjmp(job.escape);
    if (!failed) work(arg);
    memcpy(job.escape, outer, sizeof outer);
    return failed;
}

void raise_for(int code)
{
    char text[TEXT_SIZE];
    int kind = explain(code, text, sizeof text);
    fatal(kind, text);
}

/* These return 0 or the code of an error in one spot; anything else ends the job. */
static int read_at(int lba, int count, BYTE *data)
{
    int e = job.drive->read(job.drive, lba, count, data);
    if (e && !is_media_code(e)) raise_for(e);
    return e;
}

static int write_at(int lba, int count, const BYTE *data)
{
    int e = job.drive->write(job.drive, lba, count, data);
    if (e && !is_media_code(e)) raise_for(e);
    return e;
}

#define UNSUPPORTED(e) ((e) == 1 || (e) == 50 || (e) == 87)
static int format_at(Geo geo, int track)
{
    int e = job.drive->format_track(job.drive, geo, track);
    if (e && !is_media_code(e) && !UNSUPPORTED(e)) raise_for(e);
    return e;
}

static int cancelled(void) { return job.cancel || (job.poll && job.poll()); }
static void lock_drive(void)
{
    int e = job.drive->lock(job.drive);
    if (e) raise_for(e);
}

static void show(long part, long whole, const char *text, int first, int end)
{
    if (part > whole) part = whole;
    if (job.progress) job.progress(job.from + (int)((job.to - job.from) * part / (whole ? whole : 1)), text, first, end);
}

static int same(const BYTE *a, const BYTE *b) { return !memcmp(a, b, SECTOR); }

int flags(const BYTE *set)
{
    int i, n = 0;
    for (i = 0; i < MAX_SECTORS; i++) n += set[i] != 0;
    return n;
}

/* Twice the median, so that it stays a whole number. */
static int median2(const int *v, int n)
{
    static int s[MAX_SECTORS];
    int i, k;
    for (i = 0; i < n; i++) {
        for (k = i; k > 0 && s[k - 1] > v[i]; k--) s[k] = s[k - 1];
        s[k] = v[i];
    }
    return s[n / 2] + s[(n - 1) / 2];
}

/* ---- scans */

static void stamp(char *out)
{
#ifdef WIN9X
    SYSTEMTIME t;
    GetLocalTime(&t);
    sprintf(out, "%04d-%02d-%02dT%02d:%02d:%02d", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond);
#else
    time_t now = time(NULL);
    strftime(out, 24, "%Y-%m-%dT%H:%M:%S", localtime(&now));
#endif
}

Scan *scan_new(Geo geo, const char *label, const char *source)
{
    Scan *s = calloc(1, sizeof(Scan));
    if (s && !(s->data = calloc(TOTAL(geo), SECTOR))) { free(s); s = NULL; }
    if (!s) fatal(E_DRIVE, T("Not enough memory for the buffer."));
    s->geo = geo;
    strncpy(s->label, label, sizeof s->label - 1);
    strncpy(s->source, source, sizeof s->source - 1);
    stamp(s->created);
    return s;
}

Scan *scan_copy(const Scan *from, const char *label)
{
    Scan *s = scan_new(from->geo, label, from->source);
    memcpy(s->data, from->data, TOTAL(s->geo) * SECTOR);
    memcpy(s->status, from->status, sizeof s->status);
    memcpy(s->lost, from->lost, sizeof s->lost);
    memcpy(s->tries, from->tries, sizeof s->tries);
    memcpy(s->ms, from->ms, sizeof s->ms);
    memcpy(s->error, from->error, sizeof s->error);
    return s;
}

void scan_free(Scan *s)
{
    if (s) free(s->data);
    free(s);
}

int scan_count(const Scan *s, int status)
{
    int i, n = 0;
    for (i = 0; i < TOTAL(s->geo); i++) n += s->status[i] == status;
    return n;
}

int scan_complete(const Scan *s) { return !scan_count(s, UNREAD); }

Fat *scan_volume(const Scan *s)
{
    BYTE unread[MAX_SECTORS];
    int i;
    for (i = 0; i < MAX_SECTORS; i++) unread[i] = s->status[i] == BAD || s->status[i] == UNREAD;
    return fat_open(s->data, s->geo, unread);
}

/* The state of every sector as shown on the map. */
void looks(const Scan *s, const Fat *vol, BYTE *state)
{
    int i;
    for (i = 0; i < TOTAL(s->geo); i++) {
        state[i] = s->status[i];
        if (s->lost[i] && (state[i] == OK || state[i] == WEAK)) state[i] = LOST;
        if (vol && state[i] != UNREAD && fat_is_retired(vol, i)) state[i] = RETIRED;
    }
}

static int count_in_file(const Fat *vol, const File *file, const BYTE *values, int value)
{
    int k, n, count = 0;
    for (k = 0; k < file->clusters; k++)
        for (n = 0; n < vol->spc; n++) count += values[fat_first(vol, file->cluster[k]) + n] == value;
    return count;
}

void describe_file(const Scan *s, const Fat *vol, const File *file, char *out, int size)
{
    int bad, unread, lost;
    out[0] = 0;
    if (!file) { put(out, size, T("none")); return; }
    bad = count_in_file(vol, file, s->status, BAD);
    unread = count_in_file(vol, file, s->status, UNREAD);
    lost = count_in_file(vol, file, s->lost, 1);
    if (bad) add(out, size, T("unreadable sectors: {0}"), N(bad));
    if (unread) { if (out[0]) add(out, size, ", "); add(out, size, T("sectors not read: {0}"), N(unread)); }
    if (lost) { if (out[0]) add(out, size, ", "); add(out, size, T("lost sectors: {0}"), N(lost)); }
    if (file->broken) { if (out[0]) add(out, size, ", "); add(out, size, T("broken FAT chain")); }
    if (!out[0]) put(out, size, "OK");
}

/* ---- reading. Measured on a Sony USB-FDU: a track takes 240-270 ms, a sector 208 ms (one
   revolution), and every retry made by the drive itself adds more revolutions of 200 ms each. */
enum { FIRST_TRACK_MS = 1500, SLOW_TRACK_MS = 700, SLOW_SECTOR_MS = 700 };

/* Moves the head away from the track. The next tries approach from different sides, and the drive
   cannot return data from its own buffer instead of the disk. */
static void move_head(Geo geo, int away_from, int variant, const Scan *s)
{
    BYTE data[SECTOR];
    int per = geo.heads * geo.spt, cyl = away_from / per, all[4], good[4], n = 0, i, target;
    all[0] = 0;
    all[1] = geo.cyls - 1;
    all[2] = cyl > 0 ? cyl - 1 : 0;
    all[3] = cyl < geo.cyls - 1 ? cyl + 1 : cyl;
    for (i = 0; i < 4; i++)                 /* reading from a dead area would take several seconds */
        if (!s || s->status[all[i] * per] != BAD) good[n++] = all[i];
    target = n ? good[variant % n] : all[variant % 4];
    if (target == cyl) target = cyl > geo.cyls / 2 ? 0 : geo.cyls - 1;
    read_at(target * per, 1, data);
}

/* Reads one sector up to `tries` times and stores the result in the scan. */
static int read_sector(Scan *s, int lba, int tries, int may_stop)
{
    int k, e;
    BYTE data[SECTOR];
    for (k = 0; k < tries; k++) {
        long start;
        if (k) {
            if (may_stop && cancelled()) break;
            move_head(s->geo, lba, s->tries[lba], s);
        }
        s->tries[lba]++;
        start = job.drive->now(job.drive);
        e = read_at(lba, 1, data);
        if (e) { s->error[lba] = (WORD)e; continue; }
        s->ms[lba] = (WORD)(job.drive->now(job.drive) - start);
        memcpy(s->data + lba * SECTOR, data, SECTOR);
        s->status[lba] = s->tries[lba] == 1 ? OK : WEAK;
        return 1;
    }
    s->status[lba] = BAD;
    return 0;
}

static int set_retries(int count) { return job.drive->set_retries(job.drive, count); }

/* Whether the last sector of the track can be read in any of the test spots: different cylinders on
   both sides, because often only the start of a disk is ruined. */
static int any_readable(Geo geo)
{
    static const BYTE CYLS[6] = {40, 79, 20, 60, 5, 30};
    BYTE data[SECTOR];
    int i, found = 0, old = set_retries(0);
    for (i = 0; i < 12 && !found && !cancelled(); i++)
        found = !read_at((CYLS[i / 2] * geo.heads + i % 2) * geo.spt + geo.spt - 1, 1, data);
    if (old >= 0) set_retries(old);
    return found;
}

/* Does not rely on the system recognizing the disk or on a FAT: it tries one format after another and
   checks whether the drive finds sectors. */
int detect_format(Geo *geo)
{
    char text[200];
    Geo first;
    int i;
    if (!job.drive->geometry(job.drive, &first)) first = job.drive->largest;
    for (i = -1; i < 3; i++) {
        *geo = i < 0 ? first : FORMATS[i];
        if (i >= 0 && same_geo(*geo, first)) continue;
        put(text, sizeof text, T("Detecting the disk format: {0}?"), format_name(*geo));
        show(0, 1, text, 0, 0);
        job.drive->set_geometry(job.drive, *geo);
        if (any_readable(*geo)) return 1;
        if (job.drive->fixed_format) break;
    }
    job.drive->set_geometry(job.drive, first);
    *geo = first;
    return 0;
}

/* State of a disk on which the drive finds no sectors at all. */
Scan *blank_scan(Geo geo, const char *source)
{
    Scan *s = scan_new(geo, "Scan", source);
    int i;
    for (i = 0; i < TOTAL(geo); i++) { s->status[i] = BAD; s->tries[i] = 1; s->error[i] = 1785; }
    return s;
}

static int normal_retries, hurried;
/* In a dead area the drive has nothing to retry, and every retry costs more revolutions. */
static void hurry(int on)
{
    if (normal_retries >= 0 && hurried != on) {
        hurried = on;
        set_retries(on ? 0 : normal_retries);
    }
}

/* Reads the whole disk. Tracks are read in one go; those that failed or were suspiciously slow are
   checked sector by sector. `passes` > 1 catches sectors that read only sometimes. With `base` and
   `tracks` only those tracks are read; the rest is copied from an earlier scan. */
Scan *scan_disk(Geo geo, int retries, const char *label, int passes, const Scan *base, const BYTE *tracks)
{
    Scan *s = base ? scan_copy(base, label) : scan_new(geo, label, job.drive->name);
    static int good_times[MAX_TRACKS];
    static BYTE data[MAX_SPT * SECTOR];
    BYTE probe[SECTOR];
    char text[300], detail[300];
    int spt = geo.spt, all = 0, done = 0, good = 0, dead = 0, track, i, k;
    for (track = 0; track < TRACKS(geo); track++) {
        if (tracks && !tracks[track]) continue;
        all++;
        for (i = track * spt; base && i < (track + 1) * spt; i++) {
            memset(s->data + i * SECTOR, 0, SECTOR);
            s->status[i] = UNREAD;
            s->tries[i] = s->ms[i] = s->error[i] = 0;
        }
    }
    if (job.live) job.live(s);
    read_at(0, 1, probe);                   /* spin up the motor so that it does not distort the timings */
    normal_retries = set_retries(1);
    if (normal_retries >= 0) set_retries(normal_retries);
    hurried = 0;
    for (track = 0; track < TRACKS(geo); track++) {
        int first = track * spt, end = first + spt, got = 0, ms = 0, limit;
        int failed[MAX_SPT + 2], n = 0, in_dead, more, bad;
        if (tracks && !tracks[track]) continue;
        if (cancelled()) break;
        put(text, sizeof text, T("Reading cylinder {0}, side {1}"), N(track / geo.heads), N(track % geo.heads));
        show(done, all, text, 0, 0);
        hurry(dead > 0);
        for (k = 0; k < (dead ? 0 : passes); k++) {     /* dead area: test sectors only */
            long start, took;
            if (k) move_head(geo, first, k, NULL);
            start = job.drive->now(job.drive);
            got = !read_at(first, spt, data);
            if (!got) break;
            took = job.drive->now(job.drive) - start;
            if (took > ms) ms = (int)took;
        }
        limit = good ? 5 * median2(good_times, good) / 4 : FIRST_TRACK_MS;
        if (good && limit < SLOW_TRACK_MS) limit = SLOW_TRACK_MS;
        if (got && ms <= limit) {
            good_times[good++] = ms;
            memcpy(s->data + first * SECTOR, data, spt * SECTOR);
            for (i = first; i < end; i++) { s->status[i] = OK; s->tries[i] = 1; s->ms[i] = (WORD)(ms / spt); }
            dead = 0;
        } else {
            /* First a quick pass with one try each. After a dead track the next one is probably dead
               too, so testing two of its sectors is enough. */
            int times[MAX_SPT], read = 0;
            in_dead = dead > 0;
            hurry(1);
            for (i = first; i < end; i += in_dead ? spt / 2 : 1) {
                if (cancelled() || (in_dead && i > first + spt / 2)) break;
                put(detail, sizeof detail, T("{0}, sector {1}"), text, N(i - first + 1));
                show(done, all, detail, 0, 0);
                read_sector(s, i, 1, 0);
            }
            if (in_dead) {
                int alive = 0;
                for (i = first; i < end; i++) alive |= s->status[i] == OK;
                for (i = first; i < end; i++) {
                    if (s->status[i] != UNREAD) continue;
                    if (cancelled()) break;
                    if (alive) read_sector(s, i, 1, 0);
                    else { s->status[i] = BAD; s->tries[i] = 1; s->error[i] = s->error[first]; }
                }
            }
            for (i = first; i < end; i++)
                if (s->status[i] == BAD) failed[n++] = i;
            if (n == spt && !in_dead) {         /* confirm with the full number of tries */
                failed[0] = first;
                failed[1] = first + spt / 2;
                n = 2;
            } else if (n == spt) n = 0;
            if (n) hurry(0);
            more = normal_retries >= 0 ? retries : retries - 1;
            for (k = 0; k < n && !cancelled(); k++) {   /* the list may grow while we go */
                put(detail, sizeof detail, T("{0}, sector {1}"), text, N(failed[k] - first + 1));
                show(done, all, detail, 0, 0);
                if (more && read_sector(s, failed[k], more, 1) && n == 2)
                    for (i = first; i < end; i++)
                        if (s->status[i] == BAD && i != failed[0] && i != failed[1]) failed[n++] = i;
            }
            for (bad = 0, i = first; i < end; i++) {
                bad += s->status[i] == BAD;
                if (s->status[i] == OK) times[read++] = s->ms[i];
            }
            dead = bad == spt ? dead + 1 : 0;
            hurry(dead > 0);
            if (read) {
                int slow = 2 * median2(times, read);
                if (slow < SLOW_SECTOR_MS) slow = SLOW_SECTOR_MS;
                for (i = first; i < end; i++)
                    if (s->status[i] == OK && s->ms[i] > slow) s->status[i] = WEAK;
            }
            /* On a track with errors a sector that was read at the first try may just have been
               lucky, so it is read two more times. */
            for (k = 0; !got && k < 2; k++)
                for (i = first; i < end && !cancelled(); i++) {
                    int e;
                    if (s->status[i] != OK) continue;
                    e = read_at(i, 1, probe);
                    if (e) { s->status[i] = WEAK; s->error[i] = (WORD)e; }
                    s->tries[i]++;
                }
        }
        show(++done, all, text, first, end);
    }
    hurry(0);
    return s;
}

static int telling(const Scan *s, int lba)      /* a sector with distinctive contents */
{
    const BYTE *p = s->data + lba * SECTOR;
    int i;
    for (i = 1; i < SECTOR; i++)
        if (p[i] != p[0]) return 1;
    return 0;
}

/* The FAT and all folders: every change of files shows here. */
static int is_index(const Fat *v, int lba) { return v->in_dir[lba] || (lba >= v->fat_start && lba < v->data_start); }

/* Whether the system may change the sector by itself. Mounting a disk is enough for that: macOS writes
   files such as .fseventsd, which also changes the FAT and the root directory. */
static int unstable(const Fat *v, int lba)
{
    static const char *OWN[3] = {"System Volume Information", "$RECYCLE.BIN", "RECYCLED"};
    const char *path;
    int i;
    if (!v || lba < v->fat_start) return 0;
    if (is_index(v, lba) || v->owner[lba] < 0) return 1;
    path = v->file[v->owner[lba]].path;
    for (i = 0; i < 3; i++)
        if (!strncmp(path, OWN[i], strlen(OWN[i]))) return 1;
    return path[0] == '.' || strstr(path, "\\.") != NULL;
}

/* In the boot sector Windows changes the name of the system and a flag when it mounts a disk. */
static int same_sector(int lba, const BYTE *a, const BYTE *b)
{
    return lba ? same(a, b) : !memcmp(a, b, 3) && !memcmp(a + 11, b + 11, 26) && !memcmp(a + 38, b + 38, SECTOR - 38);
}

static int known(const Scan *s, int lba) { return s->status[lba] == OK || s->status[lba] == WEAK; }

/* The same answer as for a blank disk can hide a good one, and formatting a track would ruin it. */
static void refuse_hidden_disk(const Scan *s)
{
    if (job.drive->needs_boot && !scan_count(s, OK) && !scan_count(s, WEAK))
        fatal(E_DRIVE, T("Windows cannot read any sector of this disk, so nothing was written. When the first sector is "
                         "damaged, Windows 95, 98 and Me refuse to read the rest, even if it is fine. Try to scan the "
                         "disk on a newer Windows or on a Mac."));
}

/* Prevents writing the data of one disk to another. Returns 1 when this is the same disk, but the
   system has changed something on it since the scan: then renew() brings the copy up to date. */
int check_same_disk(const Scan *s)
{
    static short pool[MAX_SECTORS];
    static BYTE data[MAX_SPT * SECTOR];
    int spt = s->geo.spt, total = TOTAL(s->geo), count = 0, matched = 0, changed = 0, other = 0, kind, i, k;
    int solid = 0;                                  /* matches outside the boot sector */
    Fat *v;
    if (!scan_count(s, OK) && !scan_count(s, WEAK)) {
        if (scan_complete(s) && any_readable(s->geo))
            fatal(E_CHANGED, T("The disk in the drive is not the one that was scanned: that one had no readable "
                               "sectors. Scan it again."));
        return 0;
    }
    v = scan_volume(s);
    /* The user's own files tell disks apart best. Without them any distinctive contents will do, and
       on a disk without any, whatever it holds. */
    for (kind = 0; kind < 3 && !matched && !other && !(kind == 2 && count); kind++) {
        int step, from, tries = 0;
        for (count = 0, i = 0; i < total; i++)
            if (known(s, i) && (kind == 2 || (telling(s, i) && (kind || !unstable(v, i))))) pool[count++] = (short)i;
        step = max(1, count / 6);
        for (from = 0; from < step; from++)         /* the next ones only when the first are unreadable */
            for (i = from; i < count && matched < 6 && tries < 16 && !other; i += step, tries++) {
                if (read_at(pool[i], 1, data)) continue;
                if (same_sector(pool[i], data, s->data + pool[i] * SECTOR)) { matched++; solid += pool[i] > 0; }
                else if (unstable(v, pool[i])) changed = 1;
                else other = 1;
            }
    }
    /* When a folder is unreadable, nobody knows whose the contents are, and disks from one box can have
       the same boot sector. The system changes only a few places, so the others have to agree. */
    if (v && matched && !solid && !other) {
        for (count = 0, i = v->data_start; i < total; i++)
            if (known(s, i) && telling(s, i) && !is_index(v, i) && v->owner[i] < 0) pool[count++] = (short)i;
        for (i = 0, k = 0; i < count && k < 6 && !solid; i += max(1, count / 6))
            if (!read_at(pool[i], 1, data)) { k++; solid = same_sector(pool[i], data, s->data + pool[i] * SECTOR); }
        other = k == 6 && !solid;
    }
    for (i = 0; v && matched && !changed && !other && i < total; i += spt) {
        int whole, needed = 0;
        for (k = i; k < i + spt; k++) needed |= is_index(v, k);
        if (!needed) continue;
        whole = !read_at(i, spt, data);
        for (k = i; k < i + spt; k++)
            if (unstable(v, k) && known(s, k) && (whole || !read_at(k, 1, data + (k - i) * SECTOR)))
                changed |= !same(data + (k - i) * SECTOR, s->data + k * SECTOR);
    }
    fat_close(v);
    if (other)
        fatal(E_CHANGED, T("The disk in the drive is not the one that was scanned, or its contents have "
                           "changed since the scan. Scan it again."));
    if (!matched) fatal(E_CHANGED, T("Cannot confirm that this is the same disk: none of the check sectors is "
                                     "readable."));
    return changed;
}

/* The same for work that relies on the whole copy. */
static void confirm_same_disk(const Scan *s)
{
    if (check_same_disk(s))
        fatal(E_CHANGED, T("The disk in the drive is not the one that was scanned, or its contents have "
                           "changed since the scan. Scan it again."));
}

/* Whether the cluster was given to another file, or freed, after the old scan. */
static int reassigned(const Fat *old, const Fat *now, int lba)
{
    int c = old && now ? fat_cluster_of(old, lba) : 0;
    return c && fat_entry(old, c) != fat_entry(now, c);
}

/* After reading `tracks` again: what was known before and cannot be read now stays known, unless the
   system may have put something else there. */
static void carry_over(const Scan *before, const Fat *old, Scan *fresh, const BYTE *tracks)
{
    Fat *now = NULL;
    int pass, i, k, n, other = 0;
    for (pass = 0; pass < 2; pass++) {              /* the FAT first: it tells who owns the other sectors */
        for (i = 0; i < TOTAL(fresh->geo) && !other; i++) {
            const BYTE *was = before->data + i * SECTOR;
            BYTE *data = fresh->data + i * SECTOR;
            int loose = unstable(old, i) || reassigned(old, now, i), keep = !loose;
            k = old ? fat_index(old, i) : -1;
            if (!tracks[i / fresh->geo.spt] || fresh->status[i] == UNREAD || (k >= 0) == pass) continue;
            if (k >= 0) {                           /* the other copy of the FAT is more up to date */
                for (keep = 1, n = 0; n < old->nfats; n++) keep &= !known(fresh, old->fat_start + n * old->spf + k);
            } else if (old && old->in_dir[i]) keep = !reassigned(old, now, i);
            if (known(fresh, i)) {
                other = known(before, i) && !loose && !same_sector(i, was, data);
                if (before->status[i] == WEAK || before->status[i] == BAD) fresh->status[i] = WEAK;
            } else if (known(before, i) && keep) {
                memcpy(data, was, SECTOR);
                fresh->status[i] = WEAK;
            }
            if (!same(was, data)) fresh->lost[i] = 0;
        }
        if (!pass) now = scan_volume(fresh);
    }
    fat_close(now);
    if (other)
        fatal(E_CHANGED, T("The disk in the drive is not the one that was scanned, or its contents have "
                           "changed since the scan. Scan it again."));
}

/* Prepares a copy of the disk that can be safely written back to it. Reads again what the system has
   changed since the scan. Force mode works also without a full scan: then its tracks, cylinder 0 and
   all folders are read now. Returns NULL when the scan is good as it is. */
Scan *renew(const Scan *s, const Options *o, int retries)
{
    BYTE done[MAX_TRACKS], tracks[MAX_TRACKS];
    const char *label = scan_complete(s) ? "Updated scan" : "Partial scan";
    int spt = s->geo.spt, changed, round, i, n = 1;
    Scan *copy, *next;
    Fat *old, *v;
    lock_drive();
    changed = check_same_disk(s);
    if (!changed && scan_complete(s)) return NULL;
    old = scan_volume(s);
    copy = scan_copy(s, label);
    memset(done, 0, sizeof done);
    for (round = 0; (n || round < 2) && !cancelled(); round++) {
        v = scan_volume(copy);
        memset(tracks, 0, sizeof tracks);
        for (n = 0, i = 0; i < TOTAL(s->geo); i++) {
            int wanted = i < s->geo.heads * spt || (v && is_index(v, i));
            if (done[i / spt] || (!changed && copy->status[i] != UNREAD)) continue;
            if (round)                              /* the system area is known by now */
                wanted |= reassigned(old, v, i) || (o->only ? o->only[i] : copy->status[i] == BAD || copy->status[i] == WEAK);
            if (wanted) { tracks[i / spt] = 1; n++; }
        }
        fat_close(v);
        if (!n) continue;
        for (i = 0; i < MAX_TRACKS; i++) done[i] |= tracks[i];
        next = scan_disk(s->geo, retries, label, 1, copy, tracks);
        carry_over(copy, old, next, tracks);
        scan_free(copy);
        copy = next;
    }
    fat_close(old);
    if (!cancelled()) refuse_hidden_disk(copy);
    return copy;
}

/* More attempts to read the bad sectors. Writes nothing to the disk. */
int rescue(Scan *s, int passes)
{
    static short todo[MAX_SECTORS];
    char text[300];
    int n = 0, i, k, step = 0, whole, recovered = 0;
    check_same_disk(s);
    for (i = 0; i < TOTAL(s->geo); i++)
        if (s->status[i] == BAD) todo[n++] = (short)i;
    whole = n * passes;
    for (k = 0; k < passes && n; k++) {
        /* Every other pass runs backwards: a different order of head moves may help. */
        int left = 0;
        for (i = 0; i < n; i++) {
            int lba = todo[k % 2 ? n - 1 - i : i];
            if (cancelled()) return recovered;
            put(text, sizeof text, T("Pass {0} of {1}, sector {2} (recovered: {3})"), N(k + 1), N(passes),
                N(lba), N(recovered));
            show(step++, whole, text, 0, 0);
            move_head(s->geo, lba, k, NULL);
            if (read_sector(s, lba, 1, 0)) {
                s->status[lba] = WEAK;
                recovered++;
                show(step, whole, T("Sector recovered"), lba, lba + 1);
            }
        }
        for (i = 0; i < n; i++)
            if (s->status[todo[i]] == BAD) todo[left++] = todo[i];
        n = left;
    }
    return recovered;
}

/* ---- repair plan */

void make_plan(const Scan *s, Plan *plan)
{
    int i, k, c, total = TOTAL(s->geo);
    memset(plan, 0, sizeof *plan);
    if (!(plan->want = malloc(total * SECTOR))) fatal(E_DRIVE, T("Not enough memory for the buffer."));
    memcpy(plan->want, s->data, total * SECTOR);
    plan->vol = scan_volume(s);
    for (i = 0; i < total; i++) {
        BYTE *want = plan->want + i * SECTOR;
        const Fat *v = plan->vol;
        if (s->status[i] == OK) continue;
        if (s->status[i] == WEAK) { plan->kind[i] = P_WEAK; continue; }
        if (v && (k = fat_index(v, i)) >= 0) {
            plan->kind[i] = P_FAT_LOST;
            for (c = 0; c < v->nfats && plan->kind[i] == P_FAT_LOST; c++) {
                int other = v->fat_start + c * v->spf + k;
                if (s->status[other] == BAD || s->status[other] == UNREAD) continue;
                memcpy(want, s->data + other * SECTOR, SECTOR);
                plan->kind[i] = P_FROM_FAT;
            }
        } else if (v && i == 0 && format_index(s->geo) >= 0) {
            plan->kind[i] = P_FROM_BOOT;
            standard_boot(s->geo, want);
        } else if (v && fat_is_retired(v, i)) plan->kind[i] = P_RETIRED;
        else {
            plan->kind[i] = v && fat_is_free(v, i) ? P_FREE : P_LOST;
            memset(want, 0, SECTOR);
            /* Zeros in a directory mean "end of list" and would hide the remaining files. */
            for (k = 0; v && v->in_dir[i] && plan->kind[i] == P_LOST && k < SECTOR; k += 32) want[k] = 0xE5;
        }
    }
    for (i = 0; i < total; i++) plan->count[plan->kind[i]]++;
}

void plan_free(Plan *plan)
{
    free(plan->want);
    fat_close(plan->vol);
    memset(plan, 0, sizeof *plan);
}

/* ---- repair. One repair runs at a time, so its state is global. */

/* Patterns with extremely dense and sparse flux changes: alternating them remagnetizes the surface,
   and they are hard to read, so a weak sector will not pass by accident. The first four are the
   "strong contrast": the sparsest (4 us) and the densest (2 us) changes that MFM writes. */
static const struct { int size; BYTE byte[3]; } PATTERNS[8] = {
    {1, {0xAA}}, {1, {0x00}}, {1, {0x55}}, {1, {0xFF}}, {3, {0x6D, 0xB6, 0xDB}}, {1, {0xF6}}, {1, {0x4E}},
    {3, {0x92, 0x49, 0x24}}};
enum { WRITES_PER_ROUND = 24 };

static struct {
    const Scan *scan;
    const Options *opt;
    Geo geo;
    Plan plan;
    BYTE *want;
    Report *report;
    int can_format, format_trusted;
    BYTE failed[MAX_SECTORS];
} R;

static int unknown(int lba) { return R.plan.kind[lba] == P_LOST || R.plan.kind[lba] == P_FAT_LOST; }
static const BYTE *content(int lba) { return R.want + lba * SECTOR; }

static void note(const char *text)
{
    if (R.report->notes[0]) add(R.report->notes, sizeof R.report->notes, "\n");
    add(R.report->notes, sizeof R.report->notes, "{0}", text);
}

static int matches(int lba)
{
    BYTE data[SECTOR];
    return !read_at(lba, 1, data) && same(data, content(lba));
}

/* Writes sectors, moves the head away and reads them back. Leaves in `lbas` those that failed. */
static int write_verified(short *lbas, int n)
{
    static BYTE good[MAX_SECTORS];
    int tries, i, k;
    for (tries = 0; tries < 2 && n; tries++) {
        int first = -1, left = 0;
        for (i = 0; i < n; i++) {
            good[lbas[i]] = !write_at(lbas[i], 1, content(lbas[i]));
            if (good[lbas[i]] && first < 0) first = lbas[i];
        }
        if (first >= 0) move_head(R.geo, first, tries, NULL);
        for (k = 0; k < 3; k++)             /* three reads: a ruined surface can return correct data once */
            for (i = 0; i < n; i++)
                if (good[lbas[i]]) good[lbas[i]] = (BYTE)matches(lbas[i]);
        for (i = 0; i < n; i++)
            if (!good[lbas[i]]) lbas[left++] = lbas[i];
        n = left;
    }
    return n;
}

/* Writes and checks consecutive sectors of one track. Returns how many failed and lists them. */
static int write_run(int first, int count, int reads, short *left)
{
    static BYTE data[MAX_SPT * SECTOR];
    int k, i;
    if (!write_at(first, count, content(first))) {
        move_head(R.geo, first, 0, NULL);
        for (k = 0; k < reads; k++)
            if (read_at(first, count, data) || memcmp(data, content(first), count * SECTOR)) break;
        if (k == reads) return 0;
    }
    for (i = 0; i < count; i++) left[i] = (short)(first + i);
    return write_verified(left, count);
}

static int write_track(int track, int reads, short *left)
{
    return write_run(track * R.geo.spt, R.geo.spt, reads, left);
}

/* Good sectors outside the track: one on the other side, one on another cylinder. */
static int find_witnesses(int track, int *found)
{
    int group, i, n = 0, spt = R.geo.spt, cyl = track / R.geo.heads, picks[2], count = 0;
    for (group = 0; group < 2; group++) {
        int pick = -1, plain = -1;
        for (i = 0; i < TOTAL(R.geo) && pick < 0; i++) {
            int near_it = i / spt / R.geo.heads == cyl;
            if (near_it != (group == 0) || i / spt == track || R.scan->status[i] != OK) continue;
            if (telling(R.scan, i)) pick = i;
            else if (plain < 0) plain = i;
        }
        if (pick < 0) pick = plain;
        if (pick >= 0) picks[n++] = pick;
    }
    for (i = 0; i < n; i++)
        if (matches(picks[i])) found[count++] = picks[i];
    return count;
}

/* The driver erased more than it was told to: restore the whole disk from memory. */
static void restore_everything(void)
{
    short left[MAX_SPT];
    int track, i, n;
    R.can_format = 0;
    if (scan_complete(R.scan))
        note(T("Formatting one track on this drive also erases others. The whole disk was rewritten from the "
               "saved copy, and further formatting was turned off."));
    else
        note(T("Formatting one track on this drive also erases others. Only the tracks that had been read were "
               "restored, because the disk was not scanned. Further formatting was turned off."));
    for (track = 0; track < TRACKS(R.geo); track++) {
        if (memchr(R.scan->status + track * R.geo.spt, UNREAD, R.geo.spt)) continue;
        show(track, TRACKS(R.geo), T("Restoring the whole disk from the saved copy"), 0, 0);
        n = write_track(track, 1, left);
        for (i = 0; i < n; i++) R.failed[left[i]] = 1;
    }
    for (i = 0; i < TOTAL(R.geo); i++)
        if (unknown(i) && R.scan->status[i] != UNREAD && !R.failed[i]) R.report->lost[i] = 1;
}

/* Formats a track and restores its contents. Returns the number of sectors that are still bad. */
static int format_track(int track, short *left)
{
    int spt = R.geo.spt, first = track * spt, witness[2], witnesses = 0, n = spt, i, k, e;
    if (!R.format_trusted) witnesses = find_witnesses(track, witness);
    for (i = 0; i < spt; i++) left[i] = (short)(first + i);
    put(job.context, sizeof job.context,
        T("{0}\n\nWork was interrupted while restoring track {1}/{2}. Its contents are safe in the scan saved "
          "before the repair: use \"Write IMG to disk\"."), "{0}", N(track / R.geo.heads), N(track % R.geo.heads));
    for (k = 0; k < 2 && n; k++) {
        int intact = 1;
        e = format_at(R.geo, track);
        if (UNSUPPORTED(e)) {
            R.can_format = 0;
            note(T("This drive cannot format single tracks, so that step was skipped."));
            n = write_track(track, 3, left);
            break;
        }
        for (i = 0; i < witnesses; i++) intact &= matches(witness[i]);
        if (!intact) {
            restore_everything();
            for (n = 0, i = first; i < first + spt; i++)
                if (R.failed[i]) left[n++] = (short)i;
            break;
        }
        if (witnesses) R.format_trusted = 1;
        n = write_track(track, 3, left);
    }
    job.context[0] = 0;
    return n;
}

/* ---- force mode */

/* Reads each of the sectors of a track several times, one round after another: reading the same sector
   twice in a row takes longer, because the system has to forget it first (see win9x/vwin32.c). */
static int bad_among(const short *lbas, int count, const BYTE *want, int first, int reads, short *bad)
{
    BYTE data[SECTOR], failed[MAX_SPT];
    int n = 0, i, k;
    memset(failed, 0, sizeof failed);
    for (k = 0; k < reads; k++)
        for (i = 0; i < count; i++)
            if (!failed[i] && (read_at(lbas[i], 1, data) || !same(data, want + (lbas[i] - first) * SECTOR))) failed[i] = 1;
    for (i = 0; i < count; i++)
        if (failed[i]) bad[n++] = lbas[i];
    return n;
}

/* Bad sectors of a track. Suspects first, because a bad sector takes long to read. */
static int bad_on_track(int track, const BYTE *want, const short *suspect, int suspects, int reads, short *bad)
{
    static BYTE data[MAX_SPT * SECTOR];
    short all[MAX_SPT];
    int spt = R.geo.spt, first = track * spt, n, i, k;
    n = bad_among(suspect, suspects, want, first, reads, bad);
    if (n) return n;
    for (k = 0; k < reads; k++)
        if (read_at(first, spt, data) || memcmp(data, want, spt * SECTOR)) break;
    if (k == reads) return 0;
    for (i = 0; i < spt; i++) all[i] = (short)(first + i);
    return bad_among(all, spt, want, first, reads, bad);
}

static void write_plain(int lba, const BYTE *data, int count)
{
    int i;
    if (!write_at(lba, count, data)) return;
    for (i = 0; i < count; i++) write_at(lba + i, 1, data + i * SECTOR);    /* at least some sectors */
}

/* Formats a track and overwrites it many times until all its sectors hold data. The contents come
   back from the copy at the end, also when stopped. Returns the number of sectors still bad. */
static int bombard(int track, const short *suspect, int suspects, int at, int tracks, short *left)
{
    static BYTE fill[MAX_SPT * SECTOR];
    int spt = R.geo.spt, first = track * spt, size = spt * SECTOR, witness[2], witnesses = 0;
    int bad = suspects, writes = 0, round, i, k, e, old, count = R.opt->contrast ? 4 : 8;
    char name[16], text[500], list[200];
    sprintf(name, "%d/%d", track / R.geo.heads, track % R.geo.heads);
    if (!R.format_trusted) witnesses = find_witnesses(track, witness);
    memcpy(left, suspect, suspects * sizeof(short));
    put(job.context, sizeof job.context,
        T("{0}\n\nWork was interrupted while track {1} held test patterns. Its contents are safe in the scan "
          "saved before the repair: use \"Write IMG to disk\"."), "{0}", name);
    old = set_retries(1);
    for (round = 0; round < R.opt->force && !cancelled(); round++) {
        list[0] = 0;
        for (i = 0; i < bad; i++) add(list, sizeof list, i ? ", {0}" : "{0}", N(left[i]));
        put(text, sizeof text, T("Track {0}: round {1} of up to {2}, writes: {3}, bad sectors: {4}"), name,
            N(round + 1), N(R.opt->force), N(writes), list);
        show((long)at * R.opt->force + round, (long)tracks * R.opt->force, text, 0, 0);
        if (R.can_format) {
            int intact = 1;
            e = format_at(R.geo, track);
            if (UNSUPPORTED(e)) {
                R.can_format = 0;
                note(T("This drive cannot format single tracks, so only writes were used."));
            }
            for (i = 0; i < witnesses; i++) intact &= matches(witness[i]);
            if (!intact) restore_everything();
            if (witnesses) R.format_trusted = 1;
            witnesses = 0;
        }
        for (k = 0; k < WRITES_PER_ROUND; k++) {
            int p = (round + k) % count;
            if (cancelled()) break;
            for (i = 0; i < size; i++) fill[i] = PATTERNS[p].byte[i % PATTERNS[p].size];
            write_at(first, spt, fill);
            writes++;
        }
        if (!writes) break;
        move_head(R.geo, first, 0, NULL);
        {
            short before[MAX_SPT];
            memcpy(before, left, bad * sizeof(short));
            bad = bad_on_track(track, fill, before, bad, 3, left);
        }
        if (!bad) {                         /* the pattern holds, but does the real content hold too? */
            write_plain(first, content(first), spt);
            move_head(R.geo, first, 0, NULL);
            bad = bad_on_track(track, content(first), suspect, suspects, 5, left);
            if (!bad) break;
        }
    }
    if (bad || !writes) {
        write_plain(first, content(first), spt);
        move_head(R.geo, first, 0, NULL);
        bad = bad_on_track(track, content(first), NULL, 0, 3, left);
    }
    if (old >= 0) set_retries(old);
    job.context[0] = 0;
    return bad;
}

/* Force mode: the contents of bad sectors are not protected. The user may also pick good ones. */
static int to_force(int lba)
{
    return R.opt->only ? R.opt->only[lba] : R.scan->status[lba] == BAD || R.scan->status[lba] == WEAK;
}

static void run_force(void)
{
    BYTE target[MAX_TRACKS];
    int track, tracks = 0, at = 0, spt = R.geo.spt, i, n;
    memset(target, 0, sizeof target);
    for (i = 0; i < TOTAL(R.geo); i++)
        if (to_force(i)) target[i / spt] = 1;
    for (track = 0; track < TRACKS(R.geo); track++) tracks += target[track];
    for (track = 0; track < TRACKS(R.geo); track++) {
        short suspect[MAX_SPT], left[MAX_SPT];
        BYTE still[MAX_SPT];
        int suspects = 0;
        if (!target[track]) continue;
        if (cancelled()) break;
        for (i = track * spt; i < (track + 1) * spt; i++)
            if (to_force(i) || R.scan->status[i] == BAD || R.scan->status[i] == WEAK) suspect[suspects++] = (short)i;
        n = bombard(track, suspect, suspects, at++, tracks, left);
        memset(still, 0, sizeof still);
        for (i = 0; i < n; i++) { still[left[i] % spt] = 1; R.failed[left[i]] = 1; }
        for (i = 0; i < suspects; i++)
            (R.scan->status[suspect[i]] == OK ? R.report->rewritten : R.report->revived)[suspect[i]] = !still[suspect[i] % spt];
        for (i = track * spt; i < (track + 1) * spt; i++)
            if (unknown(i) && !still[i % spt]) R.report->lost[i] = 1;
    }
    R.report->cancelled = cancelled();
    memcpy(R.report->defect, R.failed, sizeof R.failed);
}

/* ---- marking permanently damaged areas as unusable */

static void retire_defects(void)
{
    BYTE unusable[MAX_SECTORS], entry_update[MAX_SECTORS], changed[MAX_SECTORS], *before, *spare;
    static short list[MAX_SECTORS];
    Report *r = R.report;
    Fat *v;
    char text[600];
    int i, k, c, n, total = TOTAL(R.geo), blocked, next = 2;
    memset(entry_update, 0, sizeof entry_update);
    memset(changed, 0, sizeof changed);
    memset(unusable, 0, sizeof unusable);
    for (i = 0; i < total; i++) unusable[i] = R.failed[i] || (unknown(i) && !r->lost[i]);
    v = fat_open(R.want, R.geo, unusable);
    if (!v) { note(T("Damaged areas were not marked, because the disk has no readable FAT12 file system.")); return; }
    blocked = !v->boot_ok;
    for (i = 0; i < v->spf; i++) blocked |= v->missing[i];
    for (i = 0; i < v->root_start; i++) blocked |= unusable[i];
    before = malloc(MAX_SPF * SECTOR);
    spare = calloc(1, MAX_SECTORS + 2);
    if (blocked || !before || !spare) {
        note(T("Damaged areas were not marked, because the system area of the disk is itself damaged. Move the "
               "data to another disk."));
        fat_close(v); free(before); free(spare);
        return;
    }
    memcpy(before, v->fat, v->spf * SECTOR);
    for (c = 2; c < v->cluster_count + 2; c++) {
        spare[c] = fat_entry(v, c) == 0;
        for (k = 0; k < v->spc; k++) {
            i = fat_first(v, c) + k;
            if (unusable[i] || R.scan->status[i] != OK) spare[c] = 0;
        }
    }
    for (c = 2; c < v->cluster_count + 2; c++) {
        int old = fat_first(v, c), value = fat_entry(v, c), hit = 0, hidden = 0, target = 0, at;
        for (k = 0; k < v->spc; k++) {
            hit |= R.failed[old + k];
            hidden |= unknown(old + k) && !r->lost[old + k] && !R.failed[old + k];
        }
        if (!hit || value == BAD_CLUSTER) continue;
        if (value) {
            File *file = v->owner[old] >= 0 ? &v->file[v->owner[old]] : NULL;
            if (!file || file->is_dir) {
                put(text, sizeof text, T("Sector {0}: the damaged area holds a folder or data that belongs to no "
                                         "file, so it cannot be moved safely."), N(old));
                note(text);
                continue;
            }
            if (hidden) {       /* moving it would turn a read error into silent zeros inside the file */
                put(text, sizeof text, T("File {0}: the damaged area was not moved, because the sector next to it "
                                         "has unrecovered contents."), file->path);
                note(text);
                continue;
            }
            for (; next < v->cluster_count + 2 && !target; next++) {
                short lbas[8];
                if (!spare[next]) continue;
                memcpy(R.want + fat_first(v, next) * SECTOR, content(old), v->spc * SECTOR);
                for (k = 0; k < v->spc; k++) lbas[k] = (short)(fat_first(v, next) + k);
                if (!write_verified(lbas, v->spc)) target = next;
            }
            if (!target) {
                put(text, sizeof text, T("There is no free space to move a part of file {0}."), file->path);
                note(text);
                continue;
            }
            for (at = 0; file->cluster[at] != c; at++);
            fat_set(v, target, value);
            if (at) fat_set(v, file->cluster[at - 1], target);
            else {
                BYTE *e = R.want + file->entry_lba * SECTOR + file->entry_off + 26;
                e[0] = (BYTE)target;
                e[1] = (BYTE)(target >> 8);
                entry_update[file->entry_lba] = 1;
            }
            file->cluster[at] = (WORD)target;
            for (k = 0; k < v->spc; k++) r->moved[old + k] = (short)(fat_first(v, target) + k);
        }
        fat_set(v, c, BAD_CLUSTER);
        for (k = 0; k < v->spc; k++) r->retired[old + k] = 1;
    }
    if (memcmp(before, v->fat, v->spf * SECTOR)) {
        for (i = 0; i < v->spf; i++)
            for (k = 0; k < v->nfats && memcmp(before + i * SECTOR, v->fat + i * SECTOR, SECTOR); k++) {
                int lba = v->fat_start + k * v->spf + i;
                memcpy(R.want + lba * SECTOR, v->fat + i * SECTOR, SECTOR);
                changed[lba] = 1;
            }
        for (n = 0, i = 0; i < total; i++) if (changed[i]) list[n++] = (short)i;
        k = write_verified(list, n);
        for (n = 0, i = 0; i < total; i++) if (entry_update[i]) list[n++] = (short)i;
        if (k + write_verified(list, n))
            note(T("The FAT could not be written completely. Move the data to another disk."));
        for (i = 0; i < total; i++)
            if (r->moved[i] >= 0 && R.plan.kind[i] == P_LOST) r->lost[r->moved[i]] = 1;
    }
    fat_close(v);
    free(before);
    free(spare);
}

static void run_repair(void)
{
    BYTE target[MAX_SECTORS], track_target[MAX_TRACKS];
    const Options *opt = R.opt;
    Report *r = R.report;
    int total = TOTAL(R.geo), spt = R.geo.spt, tracks = 0, at = 0, track, i, n;
    char text[300];
    memset(target, 0, sizeof target);
    memset(track_target, 0, sizeof track_target);
    for (i = 0; i < total; i++) {
        int kind = R.plan.kind[i];
        target[i] = kind == P_FROM_FAT || kind == P_FROM_BOOT || kind == P_FREE ||
                    (kind == P_WEAK && opt->fix_weak) || (kind == P_LOST && opt->overwrite_lost) ||
                    (kind == P_NONE && opt->only);      /* good, but picked by hand: refresh it */
        /* Leave clusters marked as bad alone: somebody already found them faulty. */
        if (R.plan.vol && fat_is_retired(R.plan.vol, i)) target[i] = 0;
        if (opt->only && !opt->only[i]) target[i] = 0;
        if (target[i]) track_target[i / spt] = 1;
    }
    for (track = 0; track < TRACKS(R.geo); track++) tracks += track_target[track];
    for (track = 0; track < TRACKS(R.geo); track++) {
        short left[MAX_SPT], still[MAX_SPT];
        int first = track * spt, k, blocked = 0;
        if (!track_target[track]) continue;
        if (cancelled()) { r->cancelled = 1; break; }
        put(text, sizeof text, T("Repairing cylinder {0}, side {1}"), N(track / R.geo.heads), N(track % R.geo.heads));
        show(at++, tracks, text, 0, 0);
        for (n = 0, i = first; i < first + spt; i++) {
            if (target[i]) { left[n++] = (short)i; r->rewritten[i] = 1; }
            blocked |= unknown(i) && !target[i];
        }
        n = write_verified(left, n);
        for (i = 0; i < n; i++) r->rewritten[left[i]] = 0;
        if (n && R.can_format) {
            if (blocked) {
                put(text, sizeof text, T("Track {0}/{1} was not formatted: it holds sectors whose contents were not "
                                         "recovered, and formatting would erase them for good."),
                    N(track / R.geo.heads), N(track % R.geo.heads));
                note(text);
            } else {
                k = format_track(track, still);
                for (i = 0; i < n; i++) r->formatted[left[i]] = 1;
                for (i = 0; i < k; i++) r->formatted[still[i]] = 0;
                memcpy(left, still, k * sizeof(short));
                n = k;
            }
        }
        memset(R.failed + first, 0, spt);
        for (i = 0; i < n; i++) R.failed[left[i]] = 1;
    }
    for (i = 0; i < total; i++) {
        if (R.failed[i]) r->rewritten[i] = r->formatted[i] = 0;
        if (R.plan.kind[i] == P_LOST && (r->rewritten[i] || r->formatted[i])) r->lost[i] = 1;
        r->skipped[i] = unknown(i) && !target[i] && !r->lost[i] && (!opt->only || opt->only[i]);
        r->defect[i] = R.failed[i];
    }
    if (flags(r->defect) && opt->mark_bad && !r->cancelled) {
        show(1, 1, T("Marking damaged areas as unusable"), 0, 0);
        retire_defects();
    }
}

static void begin(const Scan *s, const Options *opt)
{
    static const Options NONE = {1, 1};
    plan_free(&R.plan);                         /* left over from a job that ended with an error */
    free(R.report);
    memset(&R, 0, sizeof R);
    if (!(R.report = calloc(1, sizeof(Report)))) fatal(E_DRIVE, T("Not enough memory for the buffer."));
    memset(R.report->moved, 0xFF, sizeof R.report->moved);
    memcpy(R.report->lost, s->lost, sizeof s->lost);
    R.scan = s;
    R.opt = opt ? opt : &NONE;
    R.geo = s->geo;
    R.can_format = R.opt->allow_format && format_index(s->geo) >= 0;
    make_plan(s, &R.plan);
    R.want = R.plan.want;
}

static Report *finish(void)
{
    Report *r = R.report;
    R.report = NULL;
    plan_free(&R.plan);
    return r;
}

/* Force mode needs only the tracks that it works on: see renew(). */
static int covers(const Scan *s, const Options *o)
{
    int i, spt = s->geo.spt;
    if (scan_complete(s)) return 1;
    if (!o->force || !o->only) return 0;
    for (i = 0; i < TOTAL(s->geo); i++)
        if (o->only[i] && memchr(s->status + i / spt * spt, UNREAD, spt)) return 0;
    return 1;
}

/* Repairs a disk. The caller must save the scan to a file first (a copy of the data). */
Report *repair(const Scan *s, const Options *options)
{
    int i;
    if (!covers(s, options)) fatal(E_DRIVE, T("The scan is incomplete. Scan the whole disk before repairing it."));
    refuse_hidden_disk(s);
    lock_drive();
    confirm_same_disk(s);
    begin(s, options);
    if (options->force) run_force();
    else run_repair();
    /* A worn sector that failed the check may still be read later, and then it must not pass for the
       original contents. */
    for (i = 0; i < TOTAL(s->geo); i++)
        if (R.failed[i] && unknown(i) && !R.report->retired[i]) R.report->lost[i] = 1;
    return finish();
}

static void take_lost(Scan *after, const Report *r)
{
    int i;
    for (i = 0; i < MAX_SECTORS; i++)
        after->lost[i] = r->lost[i] && (after->status[i] == OK || after->status[i] == WEAK);
}

/* An independent, full scan after the repair. This, not the report, shows the disk's state. */
Scan *verify(const Scan *before, const Report *report, int retries, int passes)
{
    Scan *after = scan_disk(before->geo, retries, "After repair", passes, NULL, NULL);
    take_lost(after, report);
    return after;
}

/* A quick check after repairing selected sectors. Reads their whole tracks three times, because a
   write may have harmed the neighbors, plus everything changed by marking areas as unusable. */
Scan *verify_sectors(const Scan *before, const Report *report, const BYTE *sectors, int retries)
{
    BYTE tracks[MAX_TRACKS];
    int i, spt = before->geo.spt;
    Scan *after;
    memset(tracks, 0, sizeof tracks);
    for (i = 0; i < TOTAL(before->geo); i++) {
        if (sectors[i]) tracks[i / spt] = 1;
        if (report->moved[i] >= 0) tracks[report->moved[i] / spt] = 1;
    }
    if (flags(report->retired)) {
        Fat *v = scan_volume(before);
        for (i = 0; v && i < v->data_start; i++) tracks[i / spt] = 1;
        for (i = 0; v && i < v->files; i++) tracks[v->file[i].entry_lba / spt] = 1;
        fat_close(v);
    }
    after = scan_disk(before->geo, retries, "After sector repair", 3, before, tracks);
    take_lost(after, report);
    return after;
}

/* ---- writing whole disks */

/* Remagnetizes a track: `writes` writes that alternate the sparsest and densest flux changes. Ends
   with zeros: their dense pattern is the hardest to read, which makes the scan stricter.
   Returns how many sectors accepted all the writes. */
static int refresh_track(int first, int spt, int writes)
{
    static BYTE fill[MAX_SPT * SECTOR];
    BYTE out[MAX_SPT];
    int n, i, left = spt;
    memset(out, 0, sizeof out);
    for (n = 0; n <= writes && left && !cancelled(); n++) {
        memset(fill, n == writes ? 0 : PATTERNS[n % 4].byte[0], spt * SECTOR);
        if (left == spt && !write_at(first, spt, fill)) continue;
        for (i = 0; i < spt; i++)               /* one sector rejects writes: refresh the others */
            if (!out[i] && write_at(first + i, 1, fill)) { out[i] = 1; left--; }
    }
    return left;
}

/* Formatting on a drive that cannot create tracks: every sector is written anew, which is enough for a
   disk that already has tracks of this format. Any other disk has to be formatted elsewhere. */
static int rewrite_all(Geo geo, long whole, long share)
{
    char text[400];
    Geo now;
    int track, accepted = 0, possible = job.drive->geometry(job.drive, &now) && same_geo(now, geo);
    for (track = 0; possible && track < TRACKS(geo); track++) {
        if (cancelled()) return -1;
        put(text, sizeof text, T("Writing cylinder {0}"), N(track / geo.heads));
        show(share * track, whole * TRACKS(geo), text, 0, 0);
        accepted += refresh_track(track * geo.spt, geo.spt, 0);
        /* Without cylinder 0 there is no file system, and a blank disk would refuse writes for hours. */
        if (track == geo.heads - 1) possible = accepted > 0;
    }
    if (!possible) {
        put(text, sizeof text, T("This disk is not formatted as {0} yet, and macOS cannot create new tracks. Format it "
                                 "once in Windows. After that it can also be formatted here."), format_name(geo));
        fatal(E_DRIVE, text);
    }
    return 0;
}

/* Formats every track. Returns 0, the code of an unsupported function, or -1 when stopped. */
static int format_all(Geo geo, long whole, long share, int name_side)
{
    char text[200];
    int track, e;
    if (job.drive->no_format) return rewrite_all(geo, whole, share);
    for (track = 0; track < TRACKS(geo); track++) {
        if (cancelled()) return -1;
        if (name_side) put(text, sizeof text, T("Formatting cylinder {0}, side {1}"), N(track / geo.heads), N(track % geo.heads));
        else put(text, sizeof text, T("Formatting cylinder {0}"), N(track / geo.heads));
        show(share * track, whole * TRACKS(geo), text, 0, 0);
        e = format_at(geo, track);
        if (UNSUPPORTED(e)) return e;           /* a damaged track shows up in the check that follows */
    }
    return 0;
}

/* Writes a whole image to a disk, or with `only` just the tracks that have all their sectors in it.
   Returns the number of sectors that could not be written. */
int write_image(BYTE *image, Geo geo, int format_first, const BYTE *only)
{
    Scan *blank;
    short left[MAX_SPT];
    char text[200];
    int track, failed = 0, e, tracks = TRACKS(geo);
    lock_drive();
    /* Format everything first, then write: this is safe even when the driver formats more than one
       track at a time. */
    if (format_first) {
        e = format_all(geo, 2, 1, 0);
        if (e < 0) fatal(E_DRIVE, T("Formatting was stopped. The disk does not hold complete data now."));
        if (e) fatal(E_DRIVE, T("This drive cannot format tracks. Format the disk with your system's own tool, "
                                "then write the image without formatting."));
    }
    job.drive->set_geometry(job.drive, geo);
    blank = scan_new(geo, "", "");
    memcpy(blank->data, image, tracks * geo.spt * SECTOR);
    memset(blank->status, OK, sizeof blank->status);
    begin(blank, NULL);
    for (track = 0; track < tracks; track++) {
        if (only && memchr(only + track * geo.spt, 0, geo.spt)) continue;
        if (cancelled()) fatal(E_DRIVE, T("Writing was stopped. The disk holds only part of the data."));
        put(text, sizeof text, T("Writing cylinder {0}"), N(track / geo.heads));
        show(track + (format_first ? tracks : 0), tracks * (format_first ? 2 : 1), text, 0, 0);
        failed += write_track(track, 1, left);
    }
    free(finish());
    scan_free(blank);
    return failed;
}

/* Physically formats the whole disk: every track gets new headers and sectors. Also works for new
   disks and disks from other systems. Returns a scan that shows what holds data. An incomplete scan
   means the user formats without scanning, so there is nothing to compare. `refresh` is the number
   of strong-contrast writes on every track before it is checked. */
Scan *low_format(const Scan *s, int retries, int refresh)
{
    Geo geo = s->geo;
    Scan *fresh;
    /* Shares of the progress bar: formatting and scanning each take about as long as 2 writes. */
    int whole = 4 + (refresh ? refresh + 1 : 0), track, e, from = job.from, to = job.to;
    char text[300];
    const char *stopped = T("Formatting was stopped. The disk has no file system now, so format it again.");
    lock_drive();
    if (scan_complete(s)) confirm_same_disk(s);
    e = format_all(geo, whole, 2, 1);
    if (e < 0) fatal(E_DRIVE, stopped);
    if (e) {
        put(text, sizeof text, T("This drive cannot format this disk as {0}. Choose another format at the top of the "
                                 "window and scan the disk again."), format_name(geo));
        fatal(E_DRIVE, text);
    }
    job.drive->set_geometry(job.drive, geo);
    for (track = 0; refresh && track < TRACKS(geo); track++) {
        put(text, sizeof text, T("Refreshing cylinder {0}, side {1} with strong contrast"), N(track / geo.heads),
            N(track % geo.heads));
        show(2L * TRACKS(geo) + (long)track * (refresh + 1), (long)whole * TRACKS(geo), text, 0, 0);
        refresh_track(track * geo.spt, geo.spt, refresh);
        if (cancelled()) fatal(E_DRIVE, stopped);
    }
    job.from = to - (to - from) * 2 / whole;
    fresh = scan_disk(geo, retries, "After full format", 2, NULL, NULL);
    job.from = from;
    if (!scan_complete(fresh))
        fatal(E_DRIVE, T("Checking was stopped. The disk is physically formatted but has no file system yet."));
    return fresh;
}

/* Creates an empty FAT12 in the sectors from `pool` only. The boot sector is always sector 0.
   `dropped` gets the pool sectors that rejected the FAT or directory. */
void format_pool(const Scan *s, const BYTE *pool, DWORD serial, Layout *layout, BYTE *dropped)
{
    BYTE chosen[MAX_SECTORS], bad[MAX_SECTORS];
    char why[TEXT_SIZE], text[TEXT_SIZE], list[300];
    Geo geo = s->geo;
    int i, k, track, total = TOTAL(geo), at, tracks, failed;
    if (!scan_complete(s)) fatal(E_DRIVE, T("The scan is incomplete. Scan the whole disk before formatting it."));
    memset(dropped, 0, MAX_SECTORS);
    memcpy(chosen, pool, sizeof chosen);
    chosen[0] = 1;
    if (!pool_layout(geo, chosen, serial, layout, why, sizeof why)) fatal(E_DRIVE, why);
    lock_drive();
    confirm_same_disk(s);
    begin(s, NULL);
    for (;;) {
        memset(bad, 0, sizeof bad);
        for (tracks = 0, i = 0, k = -1; i < total; i++)
            if (layout->system[i]) {
                memcpy(R.want + i * SECTOR, layout->image + i * SECTOR, SECTOR);
                if (i / geo.spt != k) { k = i / geo.spt; tracks++; }
            }
        for (failed = 0, at = 0, track = 0; track < TRACKS(geo); track++) {
            int first = track * geo.spt, end = first + geo.spt, started = 0;
            for (i = first; i < end; i++) {         /* a run of system sectors within the track */
                short left[MAX_SPT];
                int from = i, n;
                if (!layout->system[i]) continue;
                if (cancelled())
                    fatal(E_DRIVE, T("Formatting was stopped. The disk has no complete file system now. Format it "
                                     "again or write an image from a saved copy."));
                if (!started++) show(at++, tracks, T("Writing the FAT and the root directory"), 0, 0);
                while (i < end && layout->system[i]) i++;
                n = write_run(from, i - from, 3, left);
                for (k = 0; k < n; k++) bad[left[k]] = 1;
                failed += n;
            }
        }
        if (!failed) break;
        if (bad[0])
            fatal(E_DRIVE, T("Sector 0 does not hold data, and the system starts reading there, so the disk cannot "
                             "be formatted. Try force mode on that sector."));
        list[0] = 0;
        for (i = 0; i < total; i++)
            if (bad[i]) {
                add(list, sizeof list, list[0] ? ", {0}" : "{0}", N(i));
                dropped[i] = 1;
                chosen[i] = 0;
            }
        layout_free(layout);
        if (!pool_layout(geo, chosen, serial, layout, why, sizeof why)) {
            put(text, sizeof text, T("Sectors {0} did not accept the FAT, and without them: {1}"), list, why);
            fatal(E_DRIVE, text);
        }
    }
    free(finish());
}

/* Reads the tracks changed by formatting again. Other verdicts come from the previous scan. */
Scan *verify_format(const Scan *before, const Layout *layout, int retries)
{
    BYTE tracks[MAX_TRACKS];
    Scan *after;
    int i;
    memset(tracks, 0, sizeof tracks);
    for (i = 0; i < TOTAL(before->geo); i++)
        if (layout->system[i]) tracks[i / before->geo.spt] = 1;
    after = scan_disk(before->geo, retries, "After FAT format", 3, before, tracks);
    memset(after->lost, 0, sizeof after->lost);         /* the old files are gone anyway */
    return after;
}

/* ---- comparison */

const char *CHANGE_NAME[C_KINDS] = {"", "repaired", "working, contents lost", "not used", "no improvement",
                                    "worse", "contents changed"};

void compare(const Scan *a, const Fat *va, const Scan *b, const Fat *vb, BYTE *change)
{
    int i;
    memset(change, 0, MAX_SECTORS);
    for (i = 0; i < TOTAL(a->geo); i++) {
        int x = a->status[i], y = b->status[i];
        if (x == UNREAD || y == UNREAD) continue;
        if (b->lost[i] && !a->lost[i]) change[i] = C_LOST;
        else if (vb && fat_is_retired(vb, i) && (y != OK || !(va && fat_is_retired(va, i)))) change[i] = C_RETIRED;
        else if (y < x) change[i] = C_FIXED;
        else if (y > x) change[i] = C_WORSE;
        else if (x == WEAK || x == BAD) change[i] = C_STILL;
        else if (!same(a->data + i * SECTOR, b->data + i * SECTOR)) change[i] = C_CHANGED;
    }
}

/* Describes a file on both disks (NULL when it is missing) and returns the verdict. */
static const char *compare_file(const Scan *a, const Fat *va, const File *fa, const Scan *b, const Fat *vb,
                         const File *fb, char *before, char *after, int size)
{
    describe_file(a, va, fa, before, size);
    describe_file(b, vb, fb, after, size);
    if (!strcmp(before, "OK") && !strcmp(after, "OK")) {
        BYTE *x = fat_read_file(va, fa), *y = fat_read_file(vb, fb);
        int equal = x && y && fa->size == fb->size && !memcmp(x, y, fa->size);
        free(x);
        free(y);
        return equal ? T("unchanged") : T("contents changed");
    }
    if (!strcmp(after, "OK")) return fa ? T("file|repaired") : T("new");
    if (!fb) return T("gone");
    if (strcmp(before, after)) return T("incomplete");
    return !count_in_file(vb, fb, b->status, BAD) && count_in_file(vb, fb, b->status, UNREAD) ? T("not read") :
           T("no improvement");
}

static const File *same_file(const Fat *f, const char *path)
{
    int i;
    for (i = 0; f && i < f->files; i++)
        if (!f->file[i].is_dir && !strcmp(f->file[i].path, path)) return &f->file[i];
    return NULL;
}

static int by_path(const void *a, const void *b) { return strcmp(((const FileChange *)a)->path, ((const FileChange *)b)->path); }

/* Files from both disks, sorted by path. The caller frees the table. */
FileChange *compare_files(const Scan *a, const Fat *va, const Scan *b, const Fat *vb, int *count)
{
    FileChange *out = calloc((va ? va->files : 0) + (vb ? vb->files : 0) + 1, sizeof(FileChange));
    int side, i, n = 0;
    for (side = 1; side >= 0 && out; side--) {      /* files on the new disk, then those only on the old one */
        const Fat *here = side ? vb : va;
        for (i = 0; here && i < here->files; i++) {
            const File *f = &here->file[i], *other = same_file(side ? va : vb, f->path);
            if (f->is_dir || (!side && other)) continue;
            strcpy(out[n].path, f->path);
            out[n].verdict = compare_file(a, va, side ? other : f, b, vb, side ? f : NULL, out[n].before, out[n].after,
                                          sizeof out[n].before);
            n++;
        }
    }
    if (n) qsort(out, n, sizeof(FileChange), by_path);
    *count = n;
    return out;
}

/* ---- summaries */

/* One line about the whole disk. */
void describe_scan(const Scan *s, const Fat *vol, char *out, int size)
{
    BYTE state[MAX_SECTORS];
    int bad = 0, weak = 0, i, total = TOTAL(s->geo), files = 0, hurt = 0;
    char text[200];
    looks(s, vol, state);
    for (i = 0; i < total; i++) { bad += state[i] == BAD; weak += state[i] == WEAK; }
    if (bad == total) { put(out, size, T("No readable sectors. The disk can be formatted from scratch.")); return; }
    if (!scan_complete(s)) {
        put(out, size, T("Incomplete scan."));
        add(out, size, " ");
        add(out, size, T("Bad sectors: {0}, weak: {1}."), N(bad), N(weak));
        return;
    }
    if (bad) put(out, size, T("Bad sectors: {0}, weak: {1}."), N(bad), N(weak));
    else if (weak) put(out, size, T("Everything was read, but weak sectors: {0}. They are worth refreshing."), N(weak));
    else if (!strcmp(s->label, "IMG file")) put(out, size, T("Opened from an IMG file."));
    else put(out, size, T("The disk reads without errors."));
    if (!vol) { add(out, size, T(" No readable FAT12 file system.")); return; }
    for (i = 0; i < vol->files; i++) {
        if (vol->file[i].is_dir) continue;
        files++;
        describe_file(s, vol, &vol->file[i], text, sizeof text);
        hurt += strcmp(text, "OK") != 0;
    }
    add(out, size, T(" Files: {0}, incomplete: {1}."), N(files), N(hurt));
    if (vol->mismatch) add(out, size, T(" Warning: the two FAT copies differ."));
}

static void line(char *out, int size, const char *text, int count, int more)
{
    if (out[0]) add(out, size, "\n");
    add(out, size, text, N(count), N(more));
}

/* What a repair did, one result per line. */
void describe_report(const Report *r, const Options *o, char *out, int size)
{
    int moved = 0, i, defects = flags(r->defect), lost = 0, skipped = flags(r->skipped);
    out[0] = 0;
    for (i = 0; i < MAX_SECTORS; i++) {
        moved += r->moved[i] >= 0;
        lost += r->lost[i] && !r->defect[i];
    }
    if (o->force) {
        line(out, size, T("Revived sectors: {0}"), flags(r->revived), 0);
        if (flags(r->rewritten)) line(out, size, T("Good sectors written again: {0}"), flags(r->rewritten), 0);
        line(out, size, T("Still bad: {0}"), defects, 0);
        if (lost) line(out, size, T("Working, but without their old contents: {0}"), lost, 0);
        if (r->cancelled) line(out, size, T("Stopped before the end."), 0, 0);
        else if (defects) line(out, size, T("\nYou can repeat this with more rounds. If that does not help, there is probably "
                                            "dirt or a scratch in that spot. Clean the drive head and try again."), 0, 0);
    } else {
        line(out, size, T("Repaired by rewriting: {0}"), flags(r->rewritten), 0);
        if (o->allow_format) {
            line(out, size, T("Repaired by formatting the track: {0}"), flags(r->formatted), 0);
            line(out, size, T("Permanently damaged: {0}"), defects, 0);
        } else if (defects) line(out, size, T("Rewriting did not help: {0}"), defects, 0);
        if (o->mark_bad) line(out, size, T("Marked as unusable: {0}, moved with data: {1}"), flags(r->retired), moved);
        if (skipped) line(out, size, T("Skipped because the contents are unknown: {0}"), skipped, 0);
        if (defects && o->only && !o->mark_bad)
            line(out, size, T("\nThe drive wrote these sectors, but they do not hold data. Use \"Force mode\"."), 0, 0);
        if (lost) line(out, size, T("Working, but without their original contents: {0}"), lost, 0);
    }
    if (r->notes[0]) add(out, size, "\n\n{0}", r->notes);
}
