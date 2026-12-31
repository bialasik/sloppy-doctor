#ifndef GUI_H
#define GUI_H
extern HFONT font_normal, font_bold, font_small;
extern const char *STATE_NAME[STATES];
enum { MAP_PICKED = 1, MAP_HOVER };     /* sent to the parent in WM_COMMAND */
void colors_init(void);
int realize_palette(HWND window);
COLORREF state_color(int state);
void map_register(HINSTANCE instance);
void map_show(HWND window, const Scan *scan, const Fat *vol);
void map_update(HWND window);
void map_mark(HWND window, const BYTE *set);
const BYTE *map_marks(HWND window);
const BYTE *map_states(HWND window);
int map_hover(HWND window);
void map_view(HWND window, int disk);
void map_zoom(HWND window, int steps, const POINT *at);
void legend_show(HWND window, const BYTE *state, int total);
#endif
