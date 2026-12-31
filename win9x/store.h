/* The history folder; the drive and files of Windows 95. */
extern char history[MAX_PATH];
void store_init(void);
int store_save(Scan *s);            /* 0 when it failed */
Scan *store_load(const char *name);
int store_list(char (**names)[160]);
void store_language(int save);
int store_extract(const Scan *s, const char *folder, int *damaged);
int write_file(const char *path, const void *data, DWORD size);
