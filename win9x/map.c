/* The sector map: a round disk like in a real 3.5" floppy, or a plain grid.
   Disk view: cylinder 0 outside, index at the top. Side 0 is the one with the metal hub; consecutive
   sectors run clockwise on it and the other way round on side 1 (see gui.py for the source).
   Every pixel remembers its sector, which makes coloring and mouse handling cheap on old computers. */
#include "sd.h"
#include "gui.h"
#include "sine.h"

enum { C_SURFACE = STATES, C_BODY, C_HUB, C_PAPER, C_INK, C_INK2, C_LINE, C_EDGE, COLORS };
static COLORREF color[COLORS] = {
    RGB(212, 212, 212), RGB(10, 172, 35), RGB(251, 179, 21), RGB(220, 60, 61), RGB(106, 76, 226), RGB(92, 92, 92),
    RGB(255, 255, 255), RGB(61, 58, 56), RGB(196, 199, 202), RGB(233, 231, 228), RGB(25, 25, 25), RGB(102, 102, 102),
    RGB(217, 242, 220), RGB(141, 145, 149)};
/* For 16-color screens, where GDI would pick colors that are hard to tell apart. */
static const COLORREF VGA[COLORS] = {
    RGB(192, 192, 192), RGB(0, 128, 0), RGB(255, 255, 0), RGB(255, 0, 0), RGB(255, 0, 255), RGB(128, 128, 128),
    RGB(255, 255, 255), RGB(0, 0, 0), RGB(192, 192, 192), RGB(255, 255, 255), RGB(0, 0, 0), RGB(128, 128, 128),
    RGB(192, 192, 192), RGB(128, 128, 128)};
static HPALETTE palette;            /* only on 256-color screens */

const char *STATE_NAME[STATES] = {"not read", "good", "weak", "bad", "working, contents lost", "not used"};
static const char GLYPH[STATES][2] = {"", "", "!", "x", "?", "-"};

#define OUTER 9600                  /* edges of the data area in 1/10000 of the disk radius; the ring is */
#define INNER 3300                  /* wider than in reality so that it can be read */
#define THIN 7                      /* thinner rings get no glyphs, and bad sectors are drawn thicker */
#define NOTHING 0xFFFF
#define SPECIAL 0xFF00              /* + a color: a pixel outside the sectors */

typedef struct {
    const Scan *scan;
    const Fat *vol;
    int id, disk, pickable, w, h;
    BYTE mark[MAX_SECTORS], kept[MAX_SECTORS], state[MAX_SECTORS];
    HDC dc;
    HBITMAP dib, old;
    BYTE *bits;
    WORD *cell;                     /* the sector or color of every pixel */
    int stride, stale;
    int zoom, radius, cx[2], cy;    /* zoom 256 = whole disk; the rest at that zoom */
    long sx, sy;
    int cw, ch, left, top, gap;     /* grid cells; in the disk view the ring thickness */
    int anchor, erase, hover;
    POINT from;
} Map;

void colors_init(void)
{
    HDC dc = GetDC(NULL);
    int i;
    if (GetDeviceCaps(dc, BITSPIXEL) * GetDeviceCaps(dc, PLANES) <= 4) memcpy(color, VGA, sizeof color);
    else if (GetDeviceCaps(dc, RASTERCAPS) & RC_PALETTE) {
        struct { WORD version, count; PALETTEENTRY entry[COLORS]; } p;
        p.version = 0x300;
        p.count = COLORS;
        for (i = 0; i < COLORS; i++) {
            p.entry[i].peRed = GetRValue(color[i]);
            p.entry[i].peGreen = GetGValue(color[i]);
            p.entry[i].peBlue = GetBValue(color[i]);
            p.entry[i].peFlags = 0;
        }
        palette = CreatePalette((LOGPALETTE *)&p);
    }
    ReleaseDC(NULL, dc);
}

int realize_palette(HWND window)
{
    HDC dc;
    HPALETTE old;
    int changed;
    if (!palette) return 0;
    dc = GetDC(window);
    old = SelectPalette(dc, palette, FALSE);
    changed = RealizePalette(dc);
    SelectPalette(dc, old, TRUE);
    ReleaseDC(window, dc);
    return changed;
}

COLORREF state_color(int state) { return palette ? color[state] | 0x02000000 : color[state]; }

static Map *get(HWND window) { return (Map *)GetWindowLongA(window, GWL_USERDATA); }

static void split(const Map *m, int lba, int *cyl, int *head, int *sector)
{
    int spt = m->scan->geo.spt, heads = m->scan->geo.heads;
    *sector = lba % spt;                        /* from 0 */
    *head = lba / spt % heads;
    *cyl = lba / spt / heads;
}

/* A point on the disk: r in 1/10000 of the radius, turn in 1/720 of a revolution from the index. */
static POINT polar(const Map *m, int head, int r, int turn)
{
    POINT p;
    long big = (long)m->radius * m->zoom / 256, far_out = big * r / 10000, x, y;
    turn = (turn % 720 + 720) % 720;
    x = far_out * SINE[turn] / 16384;
    y = far_out * SINE[(turn + 180) % 720] / 16384;
    p.x = (long)m->cx[head] * m->zoom / 256 + m->sx + (head ? -x : x);
    p.y = (long)m->cy * m->zoom / 256 + m->sy - y;
    return p;
}

static int ring_edge(const Map *m, int cyl) { return OUTER - (int)((long)cyl * (OUTER - INNER) / m->scan->geo.cyls); }

/* ---- which sector each pixel belongs to */

static void lay_disk(Map *m)
{
    Geo g = m->scan->geo;
    static long edge[82];
    long big = (long)m->radius * m->zoom / 256, body = big * big, hub = big * 27 / 100 * (big * 27 / 100);
    int head, x, y, c;
    for (c = 0; c <= g.cyls; c++) {
        __int64 r = (__int64)big * ring_edge(m, c);
        edge[c] = (long)(r * r / 100000000);
    }
    m->cw = m->ch = (int)(big * (OUTER - INNER) / 10000 / g.cyls);
    for (x = 0; x < m->w * m->h; x++) m->cell[x] = SPECIAL + C_SURFACE;
    for (head = 0; head < g.heads; head++) {
        POINT mid = polar(m, head, 0, 0);
        int x0 = max(0, mid.x - big), x1 = min(m->w, mid.x + big + 1), step = 720 / g.spt;
        for (y = max(0, mid.y - big); y < min(m->h, mid.y + big + 1); y++) {
            WORD *out = m->cell + (long)y * m->w + x0;
            long dy = y - mid.y;
            int ring = 0, s = 0;
            for (x = x0; x < x1; x++, out++) {
                long dx = x - mid.x, r2 = dx * dx + dy * dy;
                if (r2 >= body) continue;
                if (r2 >= edge[0] || r2 < edge[g.cyls]) {
                    *out = (WORD)(SPECIAL + (r2 < hub ? (head ? C_PAPER : C_HUB) : C_BODY));
                    continue;
                }
                while (ring < g.cyls - 1 && r2 < edge[ring + 1]) ring++;
                while (r2 >= edge[ring]) ring--;
                if (head) dx = -dx;
                for (;;) {                      /* between the directions of the start and of the end? */
                    int a = s * step, b = (a + step) % 720;
                    if ((long)SINE[a] * dy + (long)SINE[(a + 180) % 720] * dx >= 0 &&
                        (long)SINE[b] * dy + (long)SINE[(b + 180) % 720] * dx < 0) break;
                    s = (s + 1) % g.spt;
                    if (!dx && !dy) break;
                }
                *out = (WORD)((ring * g.heads + head) * g.spt + s);
            }
        }
    }
}

static void lay_grid(Map *m)
{
    Geo g = m->scan->geo;
    int x, y, room;
    m->left = 26;
    m->top = m->h < 260 ? 16 : 24;
    m->gap = m->h < 260 ? 28 : 40;
    m->cw = max(3, (m->w - m->left - 6) / g.cyls);
    room = m->h - m->top - m->gap * (g.heads - 1) - 16;
    m->ch = max(3, min(room / (g.spt * g.heads), m->cw * 2));
    for (x = 0; x < m->w * m->h; x++) m->cell[x] = SPECIAL + C_SURFACE;
    for (y = m->top; y < m->h; y++) {
        int band = g.spt * m->ch + m->gap, head = (y - m->top) / band, in = (y - m->top) % band;
        WORD *out = m->cell + (long)y * m->w;
        if (head >= g.heads || in >= g.spt * m->ch || in % m->ch == m->ch - 1) continue;
        for (x = m->left; x < min(m->w, m->left + g.cyls * m->cw); x++)
            if ((x - m->left) % m->cw != m->cw - 1)
                out[x] = (WORD)(((x - m->left) / m->cw * g.heads + head) * g.spt + in / m->ch);
    }
}

static RECT box(const Map *m, int lba)
{
    RECT r;
    int cyl, head, sector;
    split(m, lba, &cyl, &head, &sector);
    r.left = m->left + cyl * m->cw;
    r.top = m->top + head * (m->scan->geo.spt * m->ch + m->gap) + sector * m->ch;
    r.right = r.left + m->cw - 1;
    r.bottom = r.top + m->ch - 1;
    return r;
}

static POINT middle(const Map *m, int lba)
{
    int cyl, head, sector, step = 720 / m->scan->geo.spt;
    split(m, lba, &cyl, &head, &sector);
    if (m->disk) return polar(m, head, (ring_edge(m, cyl) + ring_edge(m, cyl + 1)) / 2, sector * step + step / 2);
    else {
        RECT r = box(m, lba);
        POINT p;
        p.x = (r.left + r.right) / 2;
        p.y = (r.top + r.bottom) / 2;
        return p;
    }
}

/* ---- drawing */

static void pen(HDC dc, int width, int c)
{
    HGDIOBJ old = SelectObject(dc, CreatePen(PS_SOLID, width, color[c]));
    if (old) DeleteObject(old);             /* deleting a stock pen does nothing */
}

static void brush(HDC dc, int c)
{
    HGDIOBJ old = SelectObject(dc, c < 0 ? GetStockObject(NULL_BRUSH) : CreateSolidBrush(color[c]));
    if (old) DeleteObject(old);
}

static void label(HDC dc, int x, int y, const char *text, int c)
{
    SetTextColor(dc, color[c]);
    TextOutA(dc, x, y, text, strlen(text));
}

static void circle(const Map *m, HDC dc, int head, int r)
{
    POINT mid = polar(m, head, 0, 0);
    long big = (long)m->radius * m->zoom / 256 * r / 10000;
    Ellipse(dc, mid.x - big, mid.y - big, mid.x + big + 1, mid.y + big + 1);
}

/* An arc along a sector, `r` in 1/10000 of the radius. */
static int arc(const Map *m, int lba, int r, POINT *out)
{
    int cyl, head, sector, step = 720 / m->scan->geo.spt, k, n = step / 8;
    split(m, lba, &cyl, &head, &sector);
    for (k = 0; k <= n; k++) out[k] = polar(m, head, r, sector * step + k * 8);
    return n + 1;
}

/* One of the four edges of a sector: 0 lower cylinder, 1 higher cylinder, 2 start, 3 end. */
static void draw_edge(const Map *m, HDC dc, int lba, int side, int pad)
{
    POINT p[12];
    int n = 2, cyl, head, sector, step = 720 / m->scan->geo.spt;
    split(m, lba, &cyl, &head, &sector);
    if (m->disk) {
        long big = max(1, (long)m->radius * m->zoom / 256);
        int r0 = ring_edge(m, cyl) + pad * 10000 / big, r1 = ring_edge(m, cyl + 1) - pad * 10000 / big;
        if (side < 2) n = arc(m, lba, side ? r1 : r0, p);
        else {
            p[0] = polar(m, head, r0, (sector + side - 2) * step);
            p[1] = polar(m, head, r1, (sector + side - 2) * step);
        }
    } else {
        RECT r = box(m, lba);
        p[0].x = side == 1 ? r.right : r.left;
        p[1].x = side == 0 ? r.left : r.right;
        p[0].y = side == 3 ? r.bottom : r.top;
        p[1].y = side == 2 ? r.top : r.bottom;
    }
    Polyline(dc, p, n);
}

/* Selection outline: only edges with no selected sector behind them are drawn. */
static void draw_marks(const Map *m, HDC dc)
{
    Geo g = m->scan->geo;
    int pass, lba, side, thin = m->disk && m->ch < THIN;
    for (pass = 0; pass < 2; pass++) {
        pen(dc, pass ? (thin ? 1 : 2) : (thin ? 3 : 5), pass ? C_INK : C_SURFACE);
        for (lba = 0; lba < TOTAL(g); lba++) {
            int cyl, head, sector, other[4];
            if (!m->mark[lba]) continue;
            split(m, lba, &cyl, &head, &sector);
            other[0] = cyl ? lba - g.heads * g.spt : -1;
            other[1] = cyl < g.cyls - 1 ? lba + g.heads * g.spt : -1;
            other[2] = sector ? lba - 1 : m->disk ? lba + g.spt - 1 : -1;
            other[3] = sector < g.spt - 1 ? lba + 1 : m->disk ? lba - g.spt + 1 : -1;
            for (side = 0; side < 4; side++)
                if (other[side] < 0 || !m->mark[other[side]]) draw_edge(m, dc, lba, side, thin ? 4 : 0);
        }
    }
}

static void draw_disk(const Map *m, HDC dc)
{
    static const char *SIDE[2] = {"Side 0: bottom, with the metal hub", "Side 1: top, label side"};
    Geo g = m->scan->geo;
    long big = (long)m->radius * m->zoom / 256;
    int head, i, step = 720 / g.spt, roomy = big > 125;
    for (head = 0; head < g.heads; head++) {
        POINT p = polar(m, head, 10000, 0), q, mid = polar(m, head, 0, 0), t[3];
        char name[100], *cut;
        lstrcpynA(name, T(SIDE[head]), sizeof name);
        if (m->w < 460 * g.heads && (cut = strchr(name, ',')) != NULL) *cut = 0;
        SetTextAlign(dc, TA_LEFT | TA_TOP);
        SelectObject(dc, font_bold);
        label(dc, head * m->w / g.heads + 6, 3, name, C_INK);       /* the corner is always free */
        SetTextAlign(dc, TA_CENTER | TA_TOP);
        SelectObject(dc, font_small);
        brush(dc, -1);
        pen(dc, 1, C_LINE);
        for (i = 10; i < g.cyls && m->ch; i += 10) circle(m, dc, head, ring_edge(m, i));
        for (i = 0; i < g.spt; i++) {
            pen(dc, i ? 1 : 3, C_SURFACE);
            p = polar(m, head, OUTER, i * step);
            q = polar(m, head, INNER, i * step);
            MoveToEx(dc, p.x, p.y, NULL);
            LineTo(dc, q.x, q.y);
            if (!roomy) continue;
            p = polar(m, head, 10000, i * step + step / 2);
            label(dc, p.x + (p.x - mid.x) * 10 / big, p.y + (p.y - mid.y) * 10 / big - 6, N(i + 1), C_INK2);
        }
        for (i = big > 200 ? 0 : 20; i < g.cyls && roomy; i += big < 400 ? 20 : 10) {
            p = polar(m, head, (ring_edge(m, i) + ring_edge(m, i + 1)) / 2, 0);
            label(dc, p.x, p.y, N(i), C_INK);
        }
        p = polar(m, head, 10000, 0);           /* index mark: start of the track */
        t[0].x = p.x - 5; t[1].x = p.x + 5; t[2].x = p.x;
        t[0].y = t[1].y = p.y - 9; t[2].y = p.y - 1;
        pen(dc, 1, C_INK);
        brush(dc, C_INK);
        Polygon(dc, t, 3);
        if (!head) {                            /* metal hub with the drive holes */
            int s = max(2, big * 45 / 1000);
            pen(dc, 1, C_BODY);
            brush(dc, C_BODY);
            Rectangle(dc, mid.x - s, mid.y - s, mid.x + s, mid.y + s);
            p = polar(m, 0, 1700, 86);
            Rectangle(dc, p.x - s * 6 / 5, p.y - s * 7 / 10, p.x + s * 6 / 5, p.y + s * 7 / 10);
        }
        pen(dc, 2, C_EDGE);
        brush(dc, -1);
        circle(m, dc, head, 2700);
    }
}

static void draw_grid(const Map *m, HDC dc)
{
    Geo g = m->scan->geo;
    char text[60];
    int head, i;
    for (head = 0; head < g.heads; head++) {
        int top = m->top + head * (g.spt * m->ch + m->gap), bottom = top + g.spt * m->ch;
        put(text, sizeof text, T("Side {0}"), N(head));
        SetTextAlign(dc, TA_LEFT | TA_TOP);
        SelectObject(dc, font_bold);
        label(dc, m->left, top - 15, text, C_INK);
        SelectObject(dc, font_small);
        SetTextAlign(dc, TA_CENTER | TA_TOP);
        for (i = 0; i < g.cyls; i += 10) label(dc, m->left + i * m->cw + m->cw / 2, bottom, N(i), C_INK2);
        SetTextAlign(dc, TA_RIGHT | TA_TOP);
        for (i = 0; i < g.spt; i = i ? i == g.spt / 2 - 1 ? g.spt - 1 : g.spt : g.spt / 2 - 1)
            label(dc, m->left - 4, top + i * m->ch + m->ch / 2 - 6, N(i + 1), C_INK2);
    }
}

/* Color is never the only sign: bad sectors are thicker with a white outline, or carry a glyph. */
static void draw_problems(const Map *m, HDC dc)
{
    int total = TOTAL(m->scan->geo), lba, pass, count = 0, state;
    POINT p[12];
    for (lba = 0; lba < total; lba++) count += m->state[lba] != OK && m->state[lba] != UNREAD;
    if (!count) return;
    if (min(m->cw, m->ch) >= THIN) {
        SetTextAlign(dc, TA_CENTER | TA_TOP);
        SelectObject(dc, font_bold);
        for (lba = 0; lba < total; lba++)
            if (GLYPH[state = m->state[lba]][0]) {
                POINT at = middle(m, lba);
                if (at.x > -20 && at.y > -20 && at.x < m->w + 20 && at.y < m->h + 20)
                    label(dc, at.x, at.y - 7, GLYPH[state], state == WEAK ? C_INK : C_SURFACE);
            }
    } else if (m->disk && count < 700)
        for (pass = 0; pass < 2; pass++)
            for (lba = 0; lba < total; lba++)
                if ((state = m->state[lba]) != OK && state != UNREAD) {
                    int cyl = lba / m->scan->geo.spt / m->scan->geo.heads;
                    pen(dc, m->ch + (pass ? 3 : 6), pass ? state : C_SURFACE);
                    Polyline(dc, p, arc(m, lba, (ring_edge(m, cyl) + ring_edge(m, cyl + 1)) / 2, p));
                }
}

static void render(HWND window)
{
    Map *m = get(window);
    RECT r;
    int x, y, saved;
    GetClientRect(window, &r);
    if (r.right != m->w || r.bottom != m->h || !m->dib) {
        struct { BITMAPINFOHEADER head; RGBQUAD color[256]; } info;
        HDC screen = GetDC(NULL);
        if (m->dib) { SelectObject(m->dc, m->old); DeleteObject(m->dib); }
        free(m->cell);
        m->w = r.right; m->h = r.bottom;
        m->stride = (m->w + 3) & ~3;
        memset(&info, 0, sizeof info);
        info.head.biSize = sizeof info.head;
        info.head.biWidth = max(1, m->w);
        info.head.biHeight = -max(1, m->h);
        info.head.biPlanes = 1;
        info.head.biBitCount = 8;
        info.head.biClrUsed = 256;
        for (x = 0; x < 256; x++) {
            COLORREF c = color[x < COLORS ? x : C_SURFACE];
            info.color[x].rgbRed = GetRValue(c);
            info.color[x].rgbGreen = GetGValue(c);
            info.color[x].rgbBlue = GetBValue(c);
        }
        if (!m->dc) m->dc = CreateCompatibleDC(screen);
        m->dib = CreateDIBSection(screen, (BITMAPINFO *)&info, DIB_RGB_COLORS, (void **)&m->bits, NULL, 0);
        ReleaseDC(NULL, screen);
        m->cell = malloc((m->w * m->h + 1) * sizeof(WORD));
        if (!m->dib || !m->cell) { if (m->dib) DeleteObject(m->dib); m->dib = NULL; return; }
        m->old = SelectObject(m->dc, m->dib);
        m->stale = 1;
    }
    if (m->w < 60 || m->h < 60) return;
    if (!m->scan) {
        saved = SaveDC(m->dc);
        FillRect(m->dc, &r, GetStockObject(WHITE_BRUSH));
        SelectObject(m->dc, font_normal);
        SetTextColor(m->dc, color[C_INK2]);
        DrawTextA(m->dc, T("The sector map will appear here"), -1, &r, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
        RestoreDC(m->dc, saved);
        return;
    }
    if (m->stale) {
        Geo g = m->scan->geo;
        int margin = m->h > 330 ? 62 : 40;
        m->radius = max(30, min(m->w / g.heads - (m->h > 330 ? 50 : 16), m->h - margin) / 2);
        for (x = 0; x < g.heads; x++) m->cx[x] = m->w * (2 * x + 1) / (2 * g.heads);
        m->cy = m->radius + (m->h > 330 ? 42 : 24);
        if (m->disk) lay_disk(m);
        else lay_grid(m);
        m->stale = 0;
    }
    GdiFlush();
    for (y = 0; y < m->h; y++) {
        const WORD *in = m->cell + (long)y * m->w;
        BYTE *out = m->bits + (long)y * m->stride;
        for (x = 0; x < m->w; x++) out[x] = in[x] < SPECIAL ? m->state[in[x]] : (BYTE)in[x];
    }
    saved = SaveDC(m->dc);
    SetBkMode(m->dc, TRANSPARENT);
    if (m->disk) draw_disk(m, m->dc);
    else draw_grid(m, m->dc);
    draw_problems(m, m->dc);
    draw_marks(m, m->dc);
    DeleteObject(SelectObject(m->dc, GetStockObject(BLACK_PEN)));    /* the last ones that were created */
    DeleteObject(SelectObject(m->dc, GetStockObject(NULL_BRUSH)));
    RestoreDC(m->dc, saved);
}

static void refresh(HWND window)
{
    render(window);
    InvalidateRect(window, NULL, FALSE);
}

/* ---- what the rest of the program uses */

void map_show(HWND window, const Scan *scan, const Fat *vol)
{
    Map *m = get(window);
    if (!m->scan || !scan || !same_geo(m->scan->geo, scan->geo)) m->stale = 1;
    m->scan = scan;
    m->vol = vol;
    m->hover = -1;
    memset(m->mark, 0, sizeof m->mark);
    if (scan) looks(scan, vol, m->state);
    refresh(window);
}

void map_update(HWND window)            /* during a scan */
{
    Map *m = get(window);
    BYTE state[MAX_SECTORS];
    if (!m->scan) return;
    looks(m->scan, m->vol, state);
    if (!memcmp(state, m->state, TOTAL(m->scan->geo))) return;
    memcpy(m->state, state, TOTAL(m->scan->geo));
    refresh(window);
}

void map_mark(HWND window, const BYTE *set)
{
    Map *m = get(window);
    if (set) memcpy(m->mark, set, sizeof m->mark);
    else memset(m->mark, 0, sizeof m->mark);
    refresh(window);
}

const BYTE *map_marks(HWND window) { return get(window)->mark; }
const BYTE *map_states(HWND window) { return get(window)->state; }
int map_hover(HWND window) { return get(window)->hover; }

void map_view(HWND window, int disk)
{
    Map *m = get(window);
    m->disk = disk;
    m->zoom = 256;
    m->sx = m->sy = 0;
    m->stale = 1;
    refresh(window);
}

/* Zooms at a point (or the middle when it is NULL); `steps` 0 shows the whole disk again. */
void map_zoom(HWND window, int steps, const POINT *at)
{
    Map *m = get(window);
    int zoom = m->zoom;
    POINT p;
    if (!m->disk || !m->scan) return;
    p.x = at ? at->x : m->w / 2;
    p.y = at ? at->y : m->h / 2;
    for (; steps > 0; steps--) zoom = zoom * 13 / 10;
    for (; steps < 0; steps++) zoom = zoom * 10 / 13;
    zoom = min(zoom, 12 * 256);
    if (zoom < 270 || (!steps && zoom == m->zoom)) {
        map_view(window, 1);
        return;
    }
    m->sx = p.x - (long)((__int64)(p.x - m->sx) * zoom / m->zoom);
    m->sy = p.y - (long)((__int64)(p.y - m->sy) * zoom / m->zoom);
    m->zoom = zoom;
    m->stale = 1;
    refresh(window);
}

/* ---- mouse */

static int sector_at(const Map *m, int x, int y)
{
    WORD v;
    if (!m->scan || !m->cell || x < 0 || y < 0 || x >= m->w || y >= m->h) return -1;
    v = m->cell[(long)y * m->w + x];
    return v < SPECIAL ? v : -1;
}

static void notify(HWND window, int code)
{
    SendMessageA(GetParent(window), WM_COMMAND, MAKELONG(get(window)->id, code), (LPARAM)window);
}

/* Dragging selects a rectangle (on the disk: a slice of a ring) on one side, and with Shift whole
   tracks. Started on a selected sector, it deselects. */
static void drag(HWND window, int lba, int whole)
{
    Map *m = get(window);
    int spt = m->scan->geo.spt, c0, c1, h0, h1, s0, s1, c, k, n;
    if (lba < 0 || m->anchor < 0 || (lba == m->anchor && !whole)) return;
    split(m, m->anchor, &c0, &h0, &s0);
    split(m, lba, &c1, &h1, &s1);
    if (h0 != h1) return;
    if (m->disk ? (s1 - s0 + spt) % spt > spt / 2 : s1 < s0) { k = s0; s0 = s1; s1 = k; }
    n = (s1 - s0 + spt) % spt + 1;              /* the shorter way round, also across the index */
    if (whole) { s0 = 0; n = spt; }
    memcpy(m->mark, m->kept, sizeof m->mark);
    for (c = min(c0, c1); c <= max(c0, c1); c++)
        for (k = 0; k < n; k++) m->mark[(c * m->scan->geo.heads + h0) * spt + (s0 + k) % spt] = !m->erase;
    refresh(window);
    notify(window, MAP_PICKED);
}

static void press(HWND window, int x, int y, WPARAM keys)
{
    Map *m = get(window);
    int lba = sector_at(m, x, y);
    SetFocus(window);
    m->anchor = m->pickable ? lba : -1;
    if (m->anchor < 0) return;
    SetCapture(window);
    if (keys & (MK_CONTROL | MK_SHIFT)) memcpy(m->kept, m->mark, sizeof m->kept);
    else memset(m->kept, 0, sizeof m->kept);
    m->erase = m->kept[lba];
    if (keys & MK_SHIFT) { drag(window, lba, 1); return; }
    memcpy(m->mark, m->kept, sizeof m->mark);
    m->mark[lba] = !m->kept[lba];
    refresh(window);
    notify(window, MAP_PICKED);
}

static LRESULT CALLBACK map_proc(HWND window, UINT message, WPARAM wp, LPARAM lp)
{
    Map *m = get(window);
    int x = (short)LOWORD(lp), y = (short)HIWORD(lp), lba;
    switch (message) {
    case WM_NCCREATE:
        if (!(m = calloc(1, sizeof(Map)))) return FALSE;
        m->id = (int)((CREATESTRUCTA *)lp)->hMenu;
        m->pickable = ((CREATESTRUCTA *)lp)->lpCreateParams != NULL;
        m->disk = 1;
        m->zoom = 256;
        m->anchor = m->hover = -1;
        SetWindowLongA(window, GWL_USERDATA, (LONG)m);
        break;
    case WM_NCDESTROY:
        if (m->dib) { SelectObject(m->dc, m->old); DeleteObject(m->dib); }
        if (m->dc) DeleteDC(m->dc);
        free(m->cell);
        free(m);
        SetWindowLongA(window, GWL_USERDATA, 0);
        return 0;
    case WM_SIZE:
        m->zoom = 256;
        m->sx = m->sy = 0;
        refresh(window);
        return 0;
    case WM_ERASEBKGND: return 1;
    case WM_PAINT: {
        PAINTSTRUCT ps;
        HDC dc = BeginPaint(window, &ps);
        HPALETTE old = palette ? SelectPalette(dc, palette, FALSE) : NULL;
        if (palette) RealizePalette(dc);
        if (!m->dib) render(window);
        BitBlt(dc, ps.rcPaint.left, ps.rcPaint.top, ps.rcPaint.right - ps.rcPaint.left,
               ps.rcPaint.bottom - ps.rcPaint.top, m->dc, ps.rcPaint.left, ps.rcPaint.top, SRCCOPY);
        if (old) SelectPalette(dc, old, TRUE);
        EndPaint(window, &ps);
        return 0;
    }
    case WM_LBUTTONDOWN: press(window, x, y, wp); return 0;
    case WM_LBUTTONUP: if (GetCapture() == window) ReleaseCapture(); return 0;
    case WM_RBUTTONDOWN: m->from.x = x; m->from.y = y; return 0;
    case WM_MOUSEMOVE:
        lba = sector_at(m, x, y);
        if (wp & MK_RBUTTON && m->disk && m->zoom > 256) {
            m->sx += x - m->from.x;
            m->sy += y - m->from.y;
            m->from.x = x;
            m->from.y = y;
            m->stale = 1;
            refresh(window);
        } else if (wp & MK_LBUTTON && GetCapture() == window) drag(window, lba, (wp & MK_SHIFT) != 0);
        if (lba != m->hover) { m->hover = lba; notify(window, MAP_HOVER); }
        return 0;
    }
    return DefWindowProcA(window, message, wp, lp);
}

/* ---- legend and counters in one */

typedef struct { int count[STATES], shown; } Legend;

static LRESULT CALLBACK legend_proc(HWND window, UINT message, WPARAM wp, LPARAM lp)
{
    static const BYTE ORDER[STATES] = {OK, WEAK, BAD, LOST, RETIRED, UNREAD};
    Legend *l = (Legend *)GetWindowLongA(window, GWL_USERDATA);
    if (message == WM_NCCREATE) SetWindowLongA(window, GWL_USERDATA, (LONG)calloc(1, sizeof(Legend)));
    if (message == WM_NCDESTROY) { free(l); return 0; }
    if (message == WM_PAINT) {
        PAINTSTRUCT ps;
        HDC dc = BeginPaint(window, &ps);
        HPALETTE old = palette ? SelectPalette(dc, palette, FALSE) : NULL;
        RECT r;
        int i, x = 0, gap = 14, all = 0;
        SIZE size;
        char text[80];
        if (palette) RealizePalette(dc);
        GetClientRect(window, &r);
        SetBkMode(dc, TRANSPARENT);
        SelectObject(dc, font_normal);
        for (i = 0; i < STATES; i++) {
            put(text, sizeof text, l->shown ? "{0}: {1}" : "{0}", T(STATE_NAME[ORDER[i]]), N(l->count[ORDER[i]]));
            GetTextExtentPoint32A(dc, text, strlen(text), &size);
            all += size.cx + 18;
        }
        gap = min(14, max(2, (r.right - all) / STATES));
        for (i = 0; i < STATES; i++) {
            int s = ORDER[i];
            RECT square;
            HBRUSH fill = CreateSolidBrush(state_color(s));
            square.left = x; square.right = x + 13;
            square.top = (r.bottom - 13) / 2; square.bottom = square.top + 13;
            FillRect(dc, &square, fill);
            DeleteObject(fill);
            SetTextColor(dc, s == WEAK ? RGB(0, 0, 0) : RGB(255, 255, 255));
            DrawTextA(dc, GLYPH[s], -1, &square, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
            put(text, sizeof text, l->shown ? "{0}: {1}" : "{0}", T(STATE_NAME[s]), N(l->count[s]));
            GetTextExtentPoint32A(dc, text, strlen(text), &size);
            SetTextColor(dc, GetSysColor(COLOR_BTNTEXT));
            TextOutA(dc, x + 17, (r.bottom - size.cy) / 2, text, strlen(text));
            x += 17 + size.cx + gap;
        }
        SelectObject(dc, GetStockObject(SYSTEM_FONT));
        if (old) SelectPalette(dc, old, TRUE);
        EndPaint(window, &ps);
        return 0;
    }
    return DefWindowProcA(window, message, wp, lp);
}

void legend_show(HWND window, const BYTE *state, int total)
{
    Legend *l = (Legend *)GetWindowLongA(window, GWL_USERDATA);
    int i;
    memset(l, 0, sizeof *l);
    l->shown = state != NULL;
    for (i = 0; state && i < total; i++) l->count[state[i]]++;
    InvalidateRect(window, NULL, TRUE);
}

void map_register(HINSTANCE instance)
{
    WNDCLASSA c;
    memset(&c, 0, sizeof c);
    c.hInstance = instance;
    c.hCursor = LoadCursorA(NULL, (LPCSTR)IDC_ARROW);
    c.lpfnWndProc = map_proc;
    c.lpszClassName = "SDMap";
    RegisterClassA(&c);
    c.lpfnWndProc = legend_proc;
    c.hbrBackground = (HBRUSH)(COLOR_BTNFACE + 1);
    c.lpszClassName = "SDLegend";
    RegisterClassA(&c);
}
