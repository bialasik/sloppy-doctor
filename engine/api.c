/* The engine as a library, for ../sloppydoctor/native.py. Everything that may end with fatal() goes
   through sd_run(), so that errors come back as a result and never jump over the caller's code. */
#include "sd.h"
#include "version.h"

#ifdef _WIN32
#define API __declspec(dllexport)
#else
#define API __attribute__((visibility("default")))
#endif

enum { DETECT, SCAN, RESCUE, SAME_DISK, PLAN, REPAIR, VERIFY, VERIFY_SECTORS, WRITE_IMAGE, LOW_FORMAT, FORMAT_POOL,
       VERIFY_FORMAT, RENEW };

typedef struct {
    int operation;
    Drive *drive;
    int (*poll)(void);
    void (*progress)(int permille, const char *text, int first, int end);
    void (*live)(Scan *scan);
    Geo geo;
    int retries, passes, count;
    DWORD serial;
    const char *label;
    Scan *scan, *base, *result;
    BYTE *image;
    Report *report;
    Options options;
    Layout layout;
    BYTE sectors[MAX_SECTORS], tracks[MAX_TRACKS], kind[MAX_SECTORS];
    char error[TEXT_SIZE];
} Request;

API const char *sd_version(void) { return VERSION; }

/* Lets the caller confirm that its copies of the structures match these. */
API void sd_sizes(int *out)
{
    out[0] = sizeof(Scan); out[1] = sizeof(File); out[2] = sizeof(Fat); out[3] = sizeof(Drive);
    out[4] = sizeof(Report); out[5] = sizeof(FileChange); out[6] = sizeof(Request);
}

API void sd_language(int polish_on)
{
    static int ready;
    if (!ready++) text_init();
    set_polish(polish_on);
}

API int sd_explain(int code, char *out, int size) { return explain(code, out, size); }
API void sd_error_text(int code, char *out, int size) { error_text(code, out, size); }
API int sd_is_media_code(int code) { return is_media_code(code); }
API void sd_reason(const char *text) { put(job.reason, sizeof job.reason, "{0}", text); }
API void sd_free(void *memory) { free(memory); }
API void sd_scan_free(Scan *s) { scan_free(s); }

/* ---- operations on a drive */

static void work(void *argument)
{
    Request *r = argument;
    Plan plan;
    switch (r->operation) {
    case DETECT: r->count = detect_format(&r->geo); break;
    case SCAN: r->result = scan_disk(r->geo, r->retries, r->label, r->passes, r->base, r->base ? r->tracks : NULL); break;
    case RESCUE: r->count = rescue(r->scan, r->passes); break;
    case SAME_DISK: r->count = check_same_disk(r->scan); break;
    case PLAN:
        make_plan(r->scan, &plan);
        memcpy(r->kind, plan.kind, sizeof r->kind);
        plan_free(&plan);
        break;
    case REPAIR: r->report = repair(r->scan, &r->options); break;
    case VERIFY: r->result = verify(r->scan, r->report, r->retries, r->passes); break;
    case VERIFY_SECTORS: r->result = verify_sectors(r->scan, r->report, r->sectors, r->retries); break;
    case WRITE_IMAGE: r->count = write_image(r->image, r->geo, r->count, r->sectors); break;
    case LOW_FORMAT: r->result = low_format(r->scan, r->retries, r->count); break;
    case FORMAT_POOL: format_pool(r->scan, r->sectors, r->serial, &r->layout, r->kind); break;
    case VERIFY_FORMAT: r->result = verify_format(r->scan, &r->layout, r->retries); break;
    case RENEW: r->result = renew(r->scan, &r->options, r->retries); break;
    }
}

API int sd_run(Request *r)                      /* returns 0 or one of E_... */
{
    job.drive = r->drive;
    job.poll = r->poll;
    job.progress = r->progress;
    job.live = r->live;
    job.cancel = job.from = 0;
    job.to = 1000;
    job.kind = E_NONE;
    job.context[0] = job.reason[0] = 0;
    if (!attempt(work, r)) return E_NONE;
    put(r->error, sizeof r->error, "{0}", job.error);
    return job.kind;
}

/* ---- looking at scans */

API Fat *sd_fat_open(BYTE *data, const Geo *geo, const BYTE *unread) { return fat_open(data, *geo, unread); }
API void sd_fat_close(Fat *f) { fat_close(f); }
API int sd_fat_entry(const Fat *f, int cluster) { return fat_entry(f, cluster); }
API void sd_fat_set(Fat *f, int cluster, int value) { fat_set(f, cluster, value); }
API int sd_fat_cluster_of(const Fat *f, int lba) { return fat_cluster_of(f, lba); }
API int sd_fat_first(const Fat *f, int cluster) { return fat_first(f, cluster); }
API int sd_fat_is_retired(const Fat *f, int lba) { return fat_is_retired(f, lba); }
API void sd_fat_describe(const Fat *f, int lba, char *out, int size) { fat_describe(f, lba, out, size); }
API BYTE *sd_fat_read_file(const Fat *f, int file) { return fat_read_file(f, &f->file[file]); }

API int sd_pool_layout(const Geo *geo, const BYTE *pool, DWORD serial, Layout *out, char *why, int size)
{
    return pool_layout(*geo, pool, serial, out, why, size);
}

API void sd_looks(const Scan *s, const Fat *f, BYTE *state) { looks(s, f, state); }
API void sd_describe_scan(const Scan *s, const Fat *f, char *out, int size) { describe_scan(s, f, out, size); }
API void sd_describe_file(const Scan *s, const Fat *f, int file, char *out, int size)
{
    describe_file(s, f, &f->file[file], out, size);
}
API void sd_describe_report(const Report *r, const Options *o, char *out, int size) { describe_report(r, o, out, size); }
API const char *sd_change_name(int kind) { return CHANGE_NAME[kind]; }
API void sd_compare(const Scan *a, const Fat *va, const Scan *b, const Fat *vb, BYTE *change) { compare(a, va, b, vb, change); }
API FileChange *sd_compare_files(const Scan *a, const Fat *va, const Scan *b, const Fat *vb, int *count)
{
    return compare_files(a, va, b, vb, count);
}

/* ---- saved scans */

API void sd_file_name(const Scan *s, char *out) { scan_file_name(s, out); }
API char *sd_json(const Scan *s, int *length) { return scan_json(s, length); }
API Scan *sd_parse(const char *json, const BYTE *image, DWORD size, const char *name) { return scan_parse(json, image, size, name); }
API void sd_title(const char *name, char *out, int size) { history_title(name, out, size); }
API void sd_safe_name(const char *name, char *out, int size) { safe_name(name, out, size); }

/* ---- the simulated disk of the demo */

API SimDrive *sd_demo(int speed)                /* percent of real time, 0 = instant */
{
    SimDrive *d = demo_open();
    if (d) d->speed = speed;
    return d;
}

API void sd_demo_free(SimDrive *d)
{
    if (d) free(d->image);
    free(d);
}
