/* The structures of VWIN32.VXD and INT 21h/440Dh. The test replaces vwin_call with a BIOS of its own. */
#ifndef VWIN32_H
#define VWIN32_H
enum { VWIN32_IOCTL = 1, VWIN32_INT25, VWIN32_INT26, VWIN32_INT13, VWIN32_DRIVEINFO = 6 };
#pragma pack(push, 1)
typedef struct { DWORD ebx, edx, ecx, eax, edi, esi, flags; } Regs;     /* DIOC_REGISTERS */
typedef struct { DWORD start; WORD count; DWORD data; } DiskIo;         /* DISKIO */
typedef struct { BYTE special; WORD head, cylinder, tracks; } FormatBlock;      /* FVBLOCK */
typedef struct {                                                        /* DEVICEPARAMS + TRACKLAYOUT */
    BYTE special, type;
    WORD attributes, cylinders;
    BYTE media, bpb[31];
    WORD track_sectors;
    struct { WORD number, size; } sector[64];
} DevParams;
#pragma pack(pop)
typedef BOOL (*VwinCall)(int service, Regs *r);
extern VwinCall vwin_call;
#endif
