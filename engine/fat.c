/* The FAT12 file system: reading, even from a damaged image, and creating. */
#include "sd.h"

#define POOL_MARK "FDOCTOR"         /* in the boot sector: formatted within a selection of sectors */
#define MAX_FILES 6000

const Geo FORMATS[3] = {{80, 2, 18}, {80, 2, 9}, {80, 2, 15}};
static const struct { int spc, root, media, spf; } STANDARD[3] = {
    {1, 224, 0xF0, 9}, {2, 112, 0xF9, 3}, {1, 224, 0xF9, 7}};

#define W(p) ((p)[0] | (p)[1] << 8)
static void setw(BYTE *p, int v) { p[0] = (BYTE)v; p[1] = (BYTE)(v >> 8); }

int same_geo(Geo a, Geo b) { return a.cyls == b.cyls && a.heads == b.heads && a.spt == b.spt; }

int format_index(Geo geo)
{
    int i;
    for (i = 0; i < 3; i++)
        if (same_geo(geo, FORMATS[i])) return i;
    return -1;
}

const char *format_name(Geo geo)
{
    switch (format_index(geo)) {
    case 0: return T("1.44 MB");
    case 1: return T("720 KB");
    case 2: return T("1.2 MB");
    }
    return "?";
}

int standard_root(Geo geo) { return STANDARD[format_index(geo)].root; }

void standard_boot(Geo geo, BYTE *b)
{
    int k = format_index(geo);
    memset(b, 0, SECTOR);
    memcpy(b, "\xEB\x3C\x90MSDOS5.0", 11);
    setw(b + 11, SECTOR);
    b[13] = (BYTE)STANDARD[k].spc;
    setw(b + 14, 1);
    b[16] = 2;
    setw(b + 17, STANDARD[k].root);
    setw(b + 19, TOTAL(geo));
    b[21] = (BYTE)STANDARD[k].media;
    setw(b + 22, STANDARD[k].spf);
    setw(b + 24, geo.spt);
    setw(b + 26, geo.heads);
    b[38] = 0x29;
    memcpy(b + 43, "NO NAME    FAT12   \xCD\x18\xEB\xFE", 23);
    b[510] = 0x55;
    b[511] = 0xAA;
}

static int parse_boot(Fat *f, const BYTE *b)
{
    int spc = b[13], res = W(b + 14), nfats = b[16], root = W(b + 17), total = W(b + 19);
    int media = b[21], spf = W(b + 22), start, count, all = TOTAL(f->geo);
    if (W(b + 11) != SECTOR || (spc != 1 && spc != 2 && spc != 4 && spc != 8) || res < 1 ||
        res >= all || nfats < 1 || nfats > 2 || root < 1 || root > 512 || root % 16 || spf < 1 ||
        spf > MAX_SPF || total < 1 || total > all || media < 0xF0) return 0;
    start = res + nfats * spf + root / 16;
    count = total > start ? (total - start) / spc : 0;
    if (count <= 0 || (count + 2) * 3 > spf * SECTOR * 2) return 0;
    f->spc = spc; f->nfats = nfats; f->spf = spf; f->total = total; f->media = media;
    f->fat_start = res; f->root_start = res + nfats * spf; f->data_start = start;
    f->cluster_count = count;
    f->pool_format = !memcmp(b + 66, POOL_MARK, 7);
    return 1;
}

/* Is there really a FAT where it should be (used when the boot sector is missing). */
static int fat_signature(const Fat *f)
{
    int copy;
    for (copy = 0; copy < f->nfats; copy++) {
        int lba = f->fat_start + copy * f->spf;
        const BYTE *p = f->data + lba * SECTOR;
        if (!f->unread[lba]) return p[0] == f->media && p[1] == 0xFF && p[2] == 0xFF;
    }
    return 0;
}

static int valid(const Fat *f, int cluster) { return cluster >= 2 && cluster < f->cluster_count + 2; }

int fat_entry(const Fat *f, int cluster)
{
    int off = cluster * 3 / 2, v;
    if (f->missing[off / SECTOR] || f->missing[(off + 1) / SECTOR]) return -1;
    v = f->fat[off] | f->fat[off + 1] << 8;
    return cluster & 1 ? v >> 4 : v & 0xFFF;
}

void fat_set(Fat *f, int cluster, int value)
{
    BYTE *p = f->fat + cluster * 3 / 2;
    if (cluster & 1) {
        p[0] = (BYTE)((p[0] & 0x0F) | (value & 0x0F) << 4);
        p[1] = (BYTE)(value >> 4);
    } else {
        p[0] = (BYTE)value;
        p[1] = (BYTE)((p[1] & 0xF0) | value >> 8);
    }
}

int fat_first(const Fat *f, int cluster) { return f->data_start + (cluster - 2) * f->spc; }

int fat_cluster_of(const Fat *f, int lba)
{
    int c;
    if (lba < f->data_start) return 0;
    c = (lba - f->data_start) / f->spc + 2;
    return valid(f, c) ? c : 0;
}

int fat_index(const Fat *f, int lba)
{
    return lba >= f->fat_start && lba < f->root_start ? (lba - f->fat_start) % f->spf : -1;
}

static void fill_chain(const Fat *f, File *file)
{
    static BYTE seen[MAX_SECTORS + 2];
    static WORD chain[MAX_SECTORS + 2];
    int n = 0, c = file->start, need;
    if (!file->start && !file->size && !file->is_dir) return;
    memset(seen, 0, sizeof seen);
    for (;;) {
        if (!valid(f, c) || seen[c]) { file->broken = 1; break; }
        chain[n++] = (WORD)c;
        seen[c] = 1;
        c = fat_entry(f, c);
        if (c >= 0xFF8) break;
    }
    if (!file->is_dir) {
        DWORD cluster = f->spc * SECTOR;
        need = file->size > MAX_SECTORS * SECTOR ? MAX_SECTORS + 1 : (int)((file->size + cluster - 1) / cluster);
        file->broken = n < need;
        if (n >= need && n > (need > 1 ? need : 1)) n = need > 1 ? need : 1;
    }
    file->clusters = n;
    if (n && (file->cluster = malloc(n * sizeof(WORD))) != NULL) memcpy(file->cluster, chain, n * sizeof(WORD));
    else file->clusters = 0;
}

typedef struct { WORD part[64][13]; BYTE order[64], check[64]; int n; } LongName;

static void trim(char *s)
{
    int n = strlen(s);
    while (n && s[n - 1] == ' ') s[--n] = 0;
}

/* The long name of an entry; empty when it does not belong to it. */
static void long_name(LongName *l, const BYTE *e, char *out, int size)
{
    WORD wide[64 * 13 + 1];
    int i, k, check = 0, n = 0;
    out[0] = 0;
    if (!l->n) return;
    for (i = 0; i < 11; i++) check = (((check & 1) << 7 | check >> 1) + e[i]) & 0xFF;
    for (k = 1; k <= l->n; k++) {
        for (i = 0; i < l->n && l->order[i] != k; i++);
        if (i == l->n || l->check[i] != check) return;
        memcpy(wide + (k - 1) * 13, l->part[i], 26);
    }
    wide[l->n * 13] = 0;
    for (i = 0; wide[i] && n < size - 4; i++) {
        unsigned c = wide[i];
        if (c >= 0xD800 && c < 0xDC00 && wide[i + 1] >= 0xDC00 && wide[i + 1] < 0xE000)
            c = 0x10000 + ((c & 0x3FF) << 10) + (wide[++i] & 0x3FF);
        n += put_char(c, out + n);
    }
    out[n] = 0;
}

static void short_name(const BYTE *e, char *out)
{
    int i, n = 0, part;
    for (part = 0; part < 2; part++) {
        int start = n, end = part ? 11 : 8;
        if (part) out[n++] = '.';
        for (i = part ? 8 : 0; i < end && e[i]; i++) n += put_char(oem_char((BYTE)(!i && e[0] == 5 ? 0xE5 : e[i])), out + n);
        out[n] = 0;
        trim(out + start);
        n = strlen(out);
        if (part && out[n - 1] == '.') out[--n] = 0;    /* no extension */
    }
}

/* Reads one sector of a directory. Returns 0 at the end of the directory. */
static int read_dir_sector(Fat *f, const char *prefix, int lba, LongName *l)
{
    int off, i;
    if (f->unread[lba]) { l->n = 0; return 1; }
    for (off = 0; off < SECTOR; off += 32) {
        const BYTE *e = f->data + lba * SECTOR + off;
        char name[PATH_SIZE];
        File *file;
        if (!e[0]) return 0;
        if (e[0] == 0xE5) { l->n = 0; continue; }
        if (e[11] == 0x0F) {
            if (l->n < 64) {
                for (i = 0; i < 13; i++) {
                    const BYTE *p = e + (i < 5 ? 1 + i * 2 : i < 11 ? 4 + i * 2 : 6 + i * 2);
                    l->part[l->n][i] = (WORD)W(p);
                }
                l->order[l->n] = e[0] & 0x3F;
                l->check[l->n++] = e[13];
            }
            continue;
        }
        long_name(l, e, name, sizeof name);
        l->n = 0;
        if (e[11] & 0x08) continue;
        if (!name[0]) short_name(e, name);
        if (!strcmp(name, ".") || !strcmp(name, "..")) continue;
        if (f->files == f->room) {
            File *more;
            if (f->room >= MAX_FILES || !(more = realloc(f->file, (f->room + 200) * sizeof(File)))) return 0;
            f->file = more;
            f->room += 200;
        }
        file = &f->file[f->files++];
        memset(file, 0, sizeof *file);
        put(file->path, PATH_SIZE, "{0}{1}", prefix, name);
        file->start = W(e + 26);
        file->size = W(e + 28) | (DWORD)W(e + 30) << 16;
        file->is_dir = (e[11] & 0x10) != 0;
        file->entry_lba = lba;
        file->entry_off = off;
        fill_chain(f, file);
    }
    return 1;
}

static void walk(Fat *f)
{
    BYTE visited[65536 / 8];
    LongName l;
    int lba, i, k, s;
    memset(visited, 0, sizeof visited);
    for (lba = f->root_start; lba < f->data_start; lba++) f->in_dir[lba] = 1;
    l.n = 0;
    for (lba = f->root_start; lba < f->data_start; lba++)
        if (!read_dir_sector(f, "", lba, &l)) break;
    for (i = 0; i < f->files; i++) {            /* grows as folders are read */
        char prefix[PATH_SIZE];
        int more = 1, clusters = f->file[i].clusters, start = f->file[i].start;
        if (!f->file[i].is_dir || visited[start / 8] & 1 << start % 8) continue;
        visited[start / 8] |= 1 << start % 8;
        put(prefix, PATH_SIZE, "{0}\\", f->file[i].path);
        l.n = 0;
        for (k = 0; k < clusters; k++)
            for (s = 0; s < f->spc; s++) {
                lba = fat_first(f, f->file[i].cluster[k]) + s;      /* f->file may move */
                f->in_dir[lba] = 1;
                if (more) more = read_dir_sector(f, prefix, lba, &l);
            }
    }
}

Fat *fat_open(BYTE *data, Geo geo, const BYTE *unread)
{
    Fat *f = calloc(1, sizeof(Fat));
    int i, k, s;
    if (!f) return NULL;
    f->data = data;
    f->geo = geo;
    if (unread) memcpy(f->unread, unread, TOTAL(geo));
    f->boot_ok = !f->unread[0] && parse_boot(f, data);
    if (!f->boot_ok) {
        BYTE boot[SECTOR];
        if (format_index(geo) >= 0) standard_boot(geo, boot);
        if (format_index(geo) < 0 || !parse_boot(f, boot) || !fat_signature(f)) { free(f); return NULL; }
    }
    for (i = 0; i < f->spf; i++) {              /* each copy gives the sectors that could be read */
        const BYTE *good = NULL;
        for (k = 0; k < f->nfats; k++) {
            int lba = f->fat_start + k * f->spf + i;
            if (f->unread[lba]) continue;
            if (!good) good = data + lba * SECTOR;
            else if (memcmp(good, data + lba * SECTOR, SECTOR)) f->mismatch = 1;
        }
        if (good) memcpy(f->fat + i * SECTOR, good, SECTOR);
        else f->missing[i] = 1;
    }
    walk(f);
    memset(f->owner, 0xFF, sizeof f->owner);
    for (i = 0; i < f->files; i++)
        for (k = 0; k < f->file[i].clusters; k++)
            for (s = 0; s < f->spc; s++) f->owner[fat_first(f, f->file[i].cluster[k]) + s] = (short)i;
    return f;
}

void fat_close(Fat *f)
{
    int i;
    if (!f) return;
    for (i = 0; i < f->files; i++) free(f->file[i].cluster);
    free(f->file);
    free(f);
}

BYTE *fat_read_file(const Fat *f, const File *file)
{
    DWORD at = 0, part, cluster = f->spc * SECTOR;
    BYTE *out = calloc(1, file->size > MAX_SECTORS * SECTOR ? MAX_SECTORS * SECTOR : file->size + 1);
    int k;
    for (k = 0; out && k < file->clusters && at < file->size; k++, at += part) {
        part = file->size - at < cluster ? file->size - at : cluster;
        memcpy(out + at, f->data + fat_first(f, file->cluster[k]) * SECTOR, part);
    }
    return out;
}

/* ---- what a sector belongs to */

static int is_skipped(const Fat *f, int lba) { return f->pool_format && lba > 0 && lba < f->fat_start; }

int fat_is_free(const Fat *f, int lba)
{
    int c = fat_cluster_of(f, lba), v;
    if (is_skipped(f, lba)) return 1;
    if (!c) return lba >= f->data_start;        /* leftover after the last cluster */
    v = fat_entry(f, c);
    return (v == 0 || v == BAD_CLUSTER) && f->owner[lba] < 0;
}

int fat_is_retired(const Fat *f, int lba)
{
    int c = fat_cluster_of(f, lba);
    return is_skipped(f, lba) || (c && fat_entry(f, c) == BAD_CLUSTER);
}

void fat_describe(const Fat *f, int lba, char *out, int size)
{
    if (is_skipped(f, lba)) put(out, size, T("not used (before the FAT)"));
    else if (lba < f->fat_start) put(out, size, T("boot sector"));
    else if (lba < f->root_start) put(out, size, T("FAT, copy {0}"), N((lba - f->fat_start) / f->spf + 1));
    else if (lba < f->data_start) put(out, size, T("root directory"));
    else if (f->owner[lba] >= 0) {
        const File *file = &f->file[f->owner[lba]];
        put(out, size, file->is_dir ? T("folder {0}") : T("file {0}"), file->path);
    }
    else if (fat_is_retired(f, lba)) put(out, size, T("not used (marked in the FAT)"));
    else if (fat_is_free(f, lba)) put(out, size, T("free space"));
    else put(out, size, T("in use, but no file refers to it"));
}

/* ---- creating */

/* Lays out FAT12 inside a pool of sectors. The system cannot use the rest of the disk: clusters
   outside the pool are marked as bad in the FAT, and sectors before the FAT belong to the reserved
   area. A cluster has one sector, so the pool is reproduced exactly. */
int pool_layout(Geo geo, const BYTE *pool, DWORD serial, Layout *out, char *why, int size)
{
    static const int ROOTS[5] = {224, 112, 64, 32, 16};
    int k = format_index(geo), total = TOTAL(geo), spf = ((total + 2) * 3 + 1023) / 1024;
    int best = -1, b_start = 0, b_nfats = 0, b_root = 0, nfats, r, i, copy, lba;
    BYTE *b;
    Fat *vol;
    memset(out, 0, sizeof *out);
    for (nfats = 2; nfats > 0; nfats--)
        for (r = 0; r < 5; r++) {
            int root = ROOTS[r], length = nfats * spf + root / 16, run = 0, start = -1, keep = 0, room = 0;
            if (root > STANDARD[k].root) continue;
            for (i = 1; i < total && start < 0; i++) {
                run = pool[i] || i == 0 ? run + 1 : 0;
                if (run == length) start = i - length + 1;
            }
            if (start < 0) continue;
            for (i = start; i < total; i++) {
                keep += pool[i] != 0;
                room |= i >= start + length && pool[i];
            }
            /* A second FAT copy is worth up to 20% of the capacity, a full root directory 3%. */
            keep *= (nfats == 2 ? 100 : 80) * (root >= STANDARD[k].root ? 100 : 97);
            if (room && keep > best) { best = keep; b_start = start; b_nfats = nfats; b_root = root; }
        }
    if (best < 0) {
        put(why, size, T("The selection is too small or too fragmented. The FAT and the root directory need at "
                         "least {0} consecutive sectors, with room for files after them."), N(spf + 1));
        return 0;
    }
    if (!(b = out->image = calloc(total, SECTOR))) { put(why, size, T("Not enough memory for the buffer.")); return 0; }
    standard_boot(geo, b);
    b[13] = 1;
    setw(b + 14, b_start);
    b[16] = (BYTE)b_nfats;
    setw(b + 17, b_root);
    setw(b + 22, spf);
    memcpy(b + 39, &serial, 4);
    memcpy(b + 66, POOL_MARK, 7);
    b += b_start * SECTOR;
    b[0] = (BYTE)STANDARD[k].media;
    b[1] = b[2] = 0xFF;
    if (!(vol = fat_open(out->image, geo, NULL))) { free(out->image); put(why, size, T("Not enough memory for the buffer.")); return 0; }
    for (i = 2; i < vol->cluster_count + 2; i++)
        if (!pool[fat_first(vol, i)]) fat_set(vol, i, BAD_CLUSTER);
    for (copy = 0; copy < b_nfats; copy++)
        memcpy(out->image + (b_start + copy * spf) * SECTOR, vol->fat, spf * SECTOR);
    out->system[0] = 1;
    for (lba = b_start; lba < vol->data_start; lba++) out->system[lba] = 1;
    for (lba = vol->data_start; lba < total; lba++) out->space += pool[lba] != 0;
    out->fat_start = b_start; out->data_start = vol->data_start;
    out->nfats = b_nfats; out->root_entries = b_root;
    fat_close(vol);
    return 1;
}

void layout_free(Layout *layout)
{
    free(layout->image);
    layout->image = NULL;
}

/* ---- the sample disk */

static DWORD seed;
static int next_random(void)
{
    seed = seed * 214013 + 2531011;
    return seed >> 16 & 0x7FFF;
}

static int next_free;
static int store_file(Fat *f, const BYTE *content, int size)
{
    int count = size ? (size + SECTOR - 1) / SECTOR : 1, start = next_free, c;
    for (c = start; c < start + count; c++) fat_set(f, c, c < start + count - 1 ? c + 1 : 0xFFF);
    memcpy(f->data + fat_first(f, start) * SECTOR, content, size);
    next_free += count;
    return start;
}

static void entry(BYTE *e, const char *name, int attr, int start, int size)
{
    memset(e, 0, 32);
    memcpy(e, name, 11);
    e[11] = (BYTE)attr;
    setw(e + 24, 0x2A21);
    setw(e + 26, start);
    setw(e + 28, size & 0xFFFF);
    setw(e + 30, size >> 16);
}

/* A 1.44 MB disk with a few files. */
BYTE *make_demo_disk(void)
{
    static const struct { const char *name, *title; int size; } FILES[8] = {
        {"README  TXT", "Demo disk", 1500}, {"MUM     TXT", "A letter to mum", 12000},
        {"OFFICE  TXT", "A letter to the office", 25000}, {"THESIS  DOC", 0, 148000},
        {"PHOTO   BMP", 0, 231478}, {"GAME    EXE", 0, 312320}, {"GAME    SAV", 0, 4096},
        {"BUDGET  XLS", 0, 61440}};
    BYTE *image = calloc(MAX_SECTORS, SECTOR), *content = malloc(320000), dir[4 * 32], *root;
    Fat *f;
    int i, n, at, start, line, folder;
    if (!image || !content) { free(image); free(content); return NULL; }
    standard_boot(FORMATS[0], image);
    memcpy(image + SECTOR, "\xF0\xFF\xFF", 3);
    memcpy(image + 10 * SECTOR, "\xF0\xFF\xFF", 3);
    f = fat_open(image, FORMATS[0], NULL);
    root = image + f->root_start * SECTOR;
    seed = 1996;
    next_free = 2;
    entry(root, "DEMO       ", 0x08, 0, 0);
    at = 32;
    for (i = 0; i < 8; i++) {
        n = 0;
        if (FILES[i].title)
            for (line = 0; n < FILES[i].size; line++)
                n += sprintf((char *)content + n, "%s - line %d\r\n", FILES[i].title, line);
        while (n < FILES[i].size) content[n++] = (BYTE)next_random();
        start = store_file(f, content, FILES[i].size);
        if (i == 1 || i == 2) entry(dir + (i + 1) * 32, FILES[i].name, 0x20, start, FILES[i].size);
        else { entry(root + at, FILES[i].name, 0x20, start, FILES[i].size); at += 32; }
    }
    folder = next_free;
    entry(dir, ".          ", 0x10, folder, 0);
    entry(dir + 32, "..         ", 0x10, 0, 0);
    store_file(f, dir, sizeof dir);
    entry(root + at, "LETTERS    ", 0x10, folder, 0);
    memcpy(image + SECTOR, f->fat, f->spf * SECTOR);
    memcpy(image + (1 + f->spf) * SECTOR, f->fat, f->spf * SECTOR);
    fat_close(f);
    free(content);
    return image;
}
