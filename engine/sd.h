/* The engine of Sloppy Doctor, shared by all versions of the program: reading and repairing disks,
   the FAT12 file system, the format of saved scans and the texts about them.
   ../win9x links it into a program for Windows 95, 98 and Me (WIN9X is defined, texts are in the
   Windows code page). ../sloppydoctor loads it as a library (texts are in UTF-8). Access to a real
   drive, files and windows belong to those programs, so nothing here depends on the system.
   The language is C89 with 32-bit integers, which every compiler involved understands. */
#ifndef SD_H
#define SD_H

#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef WIN9X
#define WINVER 0x0400
#define _WIN32_WINNT 0x0400
#define _WIN32_IE 0x0300
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#define PATH_SIZE MAX_PATH
#else
typedef unsigned char BYTE;
typedef unsigned short WORD;
typedef unsigned int DWORD;
#define PATH_SIZE 1024
#define _snprintf snprintf
#undef min
#undef max
#define min(a, b) ((a) < (b) ? (a) : (b))
#define max(a, b) ((a) > (b) ? (a) : (b))
#endif

#define APP "Sloppy Doctor"
#define SECTOR 512
#define MAX_SECTORS 2880
#define MAX_SPT 18
#define MAX_TRACKS 160
#define TEXT_SIZE 1200

enum { UNREAD, OK, WEAK, BAD, LOST, RETIRED, STATES };

typedef struct { int cyls, heads, spt; } Geo;
#define TOTAL(g) ((g).cyls * (g).heads * (g).spt)
#define TRACKS(g) ((g).cyls * (g).heads)

/* ---- text.c: languages and formatting */
extern int polish;
void text_init(void);
void set_polish(int on);
const char *T(const char *english);             /* translates; "context|" prefixes are not shown */
const char *N(long number);                     /* a number as text, valid until 60 more calls */
unsigned get_char(const char **p);              /* the next character of a text, in Unicode */
int put_char(unsigned c, char *out);            /* the opposite; returns the length, at most 4 */
unsigned oem_char(BYTE c);                      /* a character from the MS-DOS code page */
const char *english_of(const char *label);      /* scans made before version 1.0 have Polish labels */
void put(char *out, int size, const char *text, ...);   /* fills {0}, {1}... with strings */
void add(char *out, int size, const char *text, ...);   /* the same, at the end of `out` */

/* ---- fat.c */
#define BAD_CLUSTER 0xFF7
#define MAX_SPF 12
typedef struct {
    char path[PATH_SIZE];
    DWORD size;
    int start, is_dir, entry_lba, entry_off, broken, clusters;
    WORD *cluster;
} File;

typedef struct {
    BYTE *data;
    Geo geo;
    BYTE unread[MAX_SECTORS], in_dir[MAX_SECTORS];
    int boot_ok, spc, nfats, spf, total, media, fat_start, root_start, data_start, cluster_count;
    int pool_format, mismatch, files, room;
    BYTE fat[MAX_SPF * SECTOR + 2], missing[MAX_SPF];
    short owner[MAX_SECTORS];
    File *file;
} Fat;

typedef struct {                                /* an empty file system within selected sectors */
    BYTE *image;
    BYTE system[MAX_SECTORS];
    int fat_start, data_start, nfats, root_entries, space;
} Layout;

extern const Geo FORMATS[3];
int format_index(Geo geo);                      /* -1 for an unknown format */
const char *format_name(Geo geo);
int same_geo(Geo a, Geo b);
void standard_boot(Geo geo, BYTE *boot);
int standard_root(Geo geo);
Fat *fat_open(BYTE *data, Geo geo, const BYTE *unread);     /* NULL when there is no FAT12 */
void fat_close(Fat *f);
int fat_entry(const Fat *f, int cluster);       /* -1 when unreadable */
void fat_set(Fat *f, int cluster, int value);
int fat_cluster_of(const Fat *f, int lba);      /* 0 when there is none */
int fat_first(const Fat *f, int cluster);       /* first sector of a cluster */
int fat_index(const Fat *f, int lba);           /* which sector of the FAT it is, or -1 */
int fat_is_free(const Fat *f, int lba);
int fat_is_retired(const Fat *f, int lba);
void fat_describe(const Fat *f, int lba, char *out, int size);
BYTE *fat_read_file(const Fat *f, const File *file);        /* malloc, file->size bytes */
int pool_layout(Geo geo, const BYTE *pool, DWORD serial, Layout *out, char *why, int size);
void layout_free(Layout *layout);
BYTE *make_demo_disk(void);

/* ---- drive.c; ../win9x/vwin32.c has the real drive of Windows 95 */
typedef struct Drive Drive;
struct Drive {
    /* Functions return 0, a Windows error code, or -1 when job.reason says what is wrong. */
    char name[16];
    int (*read)(Drive *d, int lba, int count, BYTE *data);
    int (*write)(Drive *d, int lba, int count, const BYTE *data);
    int (*format_track)(Drive *d, Geo geo, int track);
    int (*lock)(Drive *d);
    int (*set_retries)(Drive *d, int count);    /* returns the old count, or -1 */
    int (*geometry)(Drive *d, Geo *geo);        /* 0 when the disk is not recognized */
    void (*set_geometry)(Drive *d, Geo geo);
    long (*now)(Drive *d);                      /* milliseconds */
    void (*close)(Drive *d);
    Geo largest;
    int no_format;                  /* cannot create tracks (macOS): formatting writes every sector anew */
    int fixed_format;               /* reads only the format that the system recognized */
    int needs_boot;                 /* reads nothing at all when the first sector is damaged (Windows 9x) */
};

typedef struct {
    Drive base;
    Geo geo, forced;
    BYTE *image;
    char fault[MAX_SECTORS];        /* 'd'ata 'w'eak 'h'eader 's'oft 'x' dead, 0 = none */
    BYTE chance[MAX_SECTORS];       /* chance of a successful read in percent */
    WORD hits[MAX_SECTORS];
    int recognized, format_supported, wipes_all, protect, speed;    /* speed: percent of real time */
    int unplug_after;               /* -1 = never */
    long clock;                     /* microseconds */
} SimDrive;

SimDrive *sim_open(BYTE *image, Geo geo);       /* takes over `image` */
SimDrive *demo_open(void);
int is_media_code(int code);
void error_text(int code, char *out, int size);
int explain(int code, char *out, int size);     /* a full sentence; returns one of E_... */

int on_windows_9x(void);
int list_floppies(char letters[26]);
Drive *vwin32_open(char letter, int write);     /* calls fatal() when it cannot */

/* ---- engine.c */
typedef struct {
    Geo geo;
    char label[40], created[24], source[80], name[160];
    BYTE *data;
    BYTE status[MAX_SECTORS], lost[MAX_SECTORS];
    WORD tries[MAX_SECTORS], ms[MAX_SECTORS], error[MAX_SECTORS];
} Scan;

typedef struct {                    /* `force`: at most this many rounds per track, 0 = normal repair */
    int fix_weak, allow_format, mark_bad, overwrite_lost, force, contrast;
    const BYTE *only;               /* flags of the sectors to repair, NULL = all */
} Options;

enum { P_NONE, P_WEAK, P_FROM_FAT, P_FROM_BOOT, P_FREE, P_LOST, P_FAT_LOST, P_RETIRED, P_KINDS };
typedef struct {                    /* what is known about sectors that need repair */
    BYTE *want;
    BYTE kind[MAX_SECTORS];
    int count[P_KINDS];
    Fat *vol;
} Plan;

typedef struct {
    BYTE rewritten[MAX_SECTORS], formatted[MAX_SECTORS], revived[MAX_SECTORS], defect[MAX_SECTORS];
    BYTE skipped[MAX_SECTORS], retired[MAX_SECTORS], lost[MAX_SECTORS];
    short moved[MAX_SECTORS];       /* the new sector, or -1 */
    char notes[2000];
    int cancelled;
} Report;

enum { E_NONE, E_DRIVE, E_CHANGED, E_PROTECTED, E_DENIED };
typedef struct {
    Drive *drive;
    volatile int cancel;
    int (*poll)(void);              /* another way to stop: returns 1 */
    void (*progress)(int permille, const char *text, int first, int end);
    void (*live)(Scan *scan);       /* a scan has started filling in */
    int from, to;                   /* the part of the progress bar in use */
    char context[TEXT_SIZE];        /* wrapped around the message of a fatal error */
    jmp_buf escape;
    char error[TEXT_SIZE], reason[TEXT_SIZE];
    int kind;
} Job;
extern Job job;

void fatal(int kind, const char *message);
int attempt(void (*work)(void *), void *arg);   /* 1 when it ended with fatal() */
void raise_for(int code);

Scan *scan_new(Geo geo, const char *label, const char *source);
Scan *scan_copy(const Scan *s, const char *label);
void scan_free(Scan *s);
int scan_complete(const Scan *s);
int scan_count(const Scan *s, int status);
int flags(const BYTE *set);
Fat *scan_volume(const Scan *s);
void looks(const Scan *s, const Fat *vol, BYTE *state);
void describe_file(const Scan *s, const Fat *vol, const File *file, char *out, int size);
void describe_scan(const Scan *s, const Fat *vol, char *out, int size);
void describe_report(const Report *r, const Options *o, char *out, int size);

int detect_format(Geo *geo);        /* 0 when nothing can be read */
Scan *blank_scan(Geo geo, const char *source);
Scan *scan_disk(Geo geo, int retries, const char *label, int passes, const Scan *base,
                const BYTE *tracks);
int check_same_disk(const Scan *s);     /* 1 when the system has changed the disk since the scan */
Scan *renew(const Scan *s, const Options *options, int retries);    /* NULL when `s` is up to date */
int rescue(Scan *s, int passes);
void make_plan(const Scan *s, Plan *plan);
void plan_free(Plan *plan);
Report *repair(const Scan *s, const Options *options);
Scan *verify(const Scan *before, const Report *report, int retries, int passes);
Scan *verify_sectors(const Scan *before, const Report *report, const BYTE *sectors, int retries);
int write_image(BYTE *image, Geo geo, int format_first, const BYTE *only);
Scan *low_format(const Scan *s, int retries, int refresh);
void format_pool(const Scan *s, const BYTE *pool, DWORD serial, Layout *layout, BYTE *dropped);
Scan *verify_format(const Scan *before, const Layout *layout, int retries);

enum { C_NONE, C_FIXED, C_LOST, C_RETIRED, C_STILL, C_WORSE, C_CHANGED, C_KINDS };
extern const char *CHANGE_NAME[C_KINDS];
void compare(const Scan *a, const Fat *va, const Scan *b, const Fat *vb, BYTE *change);
typedef struct { char path[PATH_SIZE], before[160], after[160]; const char *verdict; } FileChange;
FileChange *compare_files(const Scan *a, const Fat *va, const Scan *b, const Fat *vb, int *count);

/* ---- history.c: a saved scan is a pair of files, .img (contents) and .json (sector verdicts) */
void scan_file_name(const Scan *s, char out[160]);
char *scan_json(const Scan *s, int *length);            /* malloc */
Scan *scan_parse(const char *json, const BYTE *image, DWORD size, const char *name);    /* or NULL */
void history_title(const char *name, char *out, int size);
void safe_name(const char *name, char *out, int size);
#endif
