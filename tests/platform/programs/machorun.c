/* machorun: a TEST TOOL, not macOS.  It loads an arm64 Mach-O executable written by YumiScript on Linux AArch64 (qemu-aarch64 here), binds its __got the way dyld
 * does (LC_DYLD_INFO_ONLY opcodes or LC_DYLD_CHAINED_FIXUPS) and answers the libSystem functions it imports with a small model of Darwin on top of Linux system
 * calls.  The model is written from Darwin's documented ABI (errno values, structures, flags, variadic arguments on the stack, 16 KiB pages), independently of
 * selfhost/native/targets/macho/darwin_rt.yus, and it is strict: unknown flags, unaligned addresses, a wrong sockaddr length are errors, every caller-saved
 * register is destroyed by every call and the upper half of an `int` result is garbage.  What it proves: the generated code and the translation layer are
 * consistent with this model.  What it cannot prove: that macOS behaves like the model.  Only the kit on a Mac tells that.
 *
 *   machorun PROGRAM ARGV0 [ARGS...]        (the argument order of a binfmt_misc interpreter with the P flag)
 * Build: clang --target=aarch64-linux-gnu -static -nostdlib -ffreestanding -O1 -fno-stack-protector -fuse-ld=lld machorun.c -o machorun
 * Raw calls (`svc #0x80`) are rewritten to `brk #0x80` and answered from a SIGTRAP handler with Darwin's convention (x16, carry flag). */
typedef unsigned long u64;
typedef long i64;
typedef unsigned int u32;
typedef int i32;
typedef unsigned short u16;
typedef unsigned char u8;

static i64 sc(i64 n, i64 a, i64 b, i64 c, i64 d, i64 e, i64 f) {
    register i64 x8 __asm__("x8") = n;
    register i64 x0 __asm__("x0") = a;
    register i64 x1 __asm__("x1") = b;
    register i64 x2 __asm__("x2") = c;
    register i64 x3 __asm__("x3") = d;
    register i64 x4 __asm__("x4") = e;
    register i64 x5 __asm__("x5") = f;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5) : "memory", "cc");
    return x0;
}
#define S1(n, a) sc(n, (i64)(a), 0, 0, 0, 0, 0)
#define S2(n, a, b) sc(n, (i64)(a), (i64)(b), 0, 0, 0, 0)
#define S3(n, a, b, c) sc(n, (i64)(a), (i64)(b), (i64)(c), 0, 0, 0)
#define S4(n, a, b, c, d) sc(n, (i64)(a), (i64)(b), (i64)(c), (i64)(d), 0, 0)
#define S6(n, a, b, c, d, e, f) sc(n, (i64)(a), (i64)(b), (i64)(c), (i64)(d), (i64)(e), (i64)(f))

void *memset(void *p, int v, u64 n) { u8 *q = p; while (n--) { *q++ = v; __asm__ volatile("" ::: "memory"); } return p; }
void *memcpy(void *p, const void *s, u64 n) { u8 *q = p; const u8 *r = s; while (n--) { *q++ = *r++; __asm__ volatile("" ::: "memory"); } return p; }
static u64 len(const char *s) { u64 n = 0; while (s[n]) n++; return n; }
static int same(const char *a, const char *b) { while (*a && *a == *b) { a++; b++; } return *a == *b; }
static void say(const char *s) { S3(64, 2, s, len(s)); }
static void die(const char *what, const char *detail) {
    say("machorun: "); say(what); say(" "); say(detail); say("\n");
    S1(94, 99);
    __builtin_unreachable();
}

static i32 darwin_errno;
static const char *program_path;
static u8 nosigpipe[65536];

static i32 errno_out(i64 e) {
    static const u8 map[][2] = {{11, 35}, {35, 11}, {36, 63}, {38, 78}, {39, 66}, {40, 62}, {88, 38}, {89, 39}, {90, 40}, {91, 41}, {92, 42}, {93, 43}, {95, 102}, {97, 47},
        {98, 48}, {99, 49}, {100, 50}, {101, 51}, {103, 53}, {104, 54}, {105, 55}, {106, 56}, {107, 57}, {110, 60}, {111, 61}, {112, 64}, {113, 65}, {114, 37}, {115, 36},
        {75, 84}, {84, 92}, {61, 96}, {71, 100}, {62, 101}};
    for (u64 i = 0; i < sizeof map / sizeof map[0]; i++) if (map[i][0] == e) return map[i][1];
    if (e > 34) die("errno without a Darwin value", "");
    return (i32)e;
}
static i64 done(i64 r) {
    if (r < 0 && r > -4096) { darwin_errno = errno_out(-r); return -1; }
    return r;
}
static i64 bad(i32 e) { darwin_errno = e; return -1; }

static int sig_in(int s) {      /* Darwin -> Linux */
    switch (s) { case 10: return 7; case 30: return 10; case 31: return 12; case 20: return 17; case 19: return 18; case 17: return 19; case 18: return 20; case 16: return 23; case 23: return 29; case 12: return 31; case 7: case 29: die("signal", "EMT / INFO"); }
    return s;
}
static int sig_out(int s) {     /* Linux -> Darwin */
    switch (s) { case 7: return 10; case 10: return 30; case 12: return 31; case 17: return 20; case 18: return 19; case 19: return 17; case 20: return 18; case 23: return 16; case 29: return 23; case 31: return 12; }
    return s;
}
static u64 mask_in(u32 m) { u64 r = 0; for (int i = 1; i < 32; i++) if ((m >> (i - 1)) & 1 && i != 7 && i != 29) r |= 1ul << (sig_in(i) - 1); return r; }

i64 d_read(i64 fd, char *p, u64 n) { if (n > 0x7fffffff) return bad(22); return done(S3(63, (i32)fd, p, n)); }
i64 d_write(i64 fd, char *p, u64 n) { if (n > 0x7fffffff) return bad(22); return done(S3(64, (i32)fd, p, n)); }
i64 d_pread(i64 fd, char *p, u64 n, i64 off) { return done(S4(67, (i32)fd, p, n, off)); }
i64 d_open(const char *path, i64 flags, i64 mode) {
    static const u32 map[][2] = {{0x200, 0x40}, {0x800, 0x80}, {0x400, 0x200}, {8, 0x400}, {4, 0x800}, {0x1000000, 0x80000}, {0x100000, 0x4000}, {0x100, 0x8000}, {0x20000, 0x100}};
    u32 f = (u32)flags, r = f & 3;
    f &= ~3u;
    for (int i = 0; i < 9; i++) if (f & map[i][0]) { r |= map[i][1]; f &= ~map[i][0]; }
    if (f) die("open: unknown flags for", path);
    return done(S4(56, -100, path, r, (u32)mode & 0xffff));
}
i64 d_close(i64 fd) { if ((u32)fd < 65536) nosigpipe[(u32)fd] = 0; return done(S1(57, (i32)fd)); }
i64 d_fcntl(i64 fd, i64 cmd, i64 arg) {
    i64 r;
    switch ((i32)cmd) {
    case 0: case 1: case 2: return done(S3(25, (i32)fd, cmd, arg));
    case 67: return done(S3(25, (i32)fd, 1030, arg));
    case 73: if ((u32)fd < 65536) nosigpipe[(u32)fd] = 1; return 0;
    case 3: r = S3(25, (i32)fd, 3, 0); if (r < 0) return done(r); return (r & 3) | (r & 0x800 ? 4 : 0) | (r & 0x400 ? 8 : 0);
    case 4: return done(S3(25, (i32)fd, 4, (arg & 3) | (arg & 4 ? 0x800 : 0) | (arg & 8 ? 0x400 : 0)));
    }
    die("fcntl: unknown command", "");
    return 0;
}
struct lstat { u64 dev, ino; u32 mode, nlink, uid, gid; u64 rdev, pad; i64 size; i32 blksize, pad2; i64 blocks; u64 t[6]; u32 un[2]; };
static i64 stat_any(const char *path, u8 *out, int flag) {
    struct lstat s;
    i64 r = S4(79, -100, path, &s, flag);
    if (r < 0) return done(r);
    memset(out, 0xa5, 144);
    *(u32 *)(out + 0) = (u32)s.dev; *(u16 *)(out + 4) = (u16)s.mode; *(u16 *)(out + 6) = (u16)s.nlink; *(u64 *)(out + 8) = s.ino;
    *(u32 *)(out + 16) = s.uid; *(u32 *)(out + 20) = s.gid; *(u32 *)(out + 24) = (u32)s.rdev;
    memcpy(out + 32, s.t, 48);
    *(i64 *)(out + 96) = s.size; *(i64 *)(out + 104) = s.blocks; *(i32 *)(out + 112) = s.blksize;
    return 0;
}
i64 d_stat(const char *p, u8 *o) { return stat_any(p, o, 0); }
i64 d_lstat(const char *p, u8 *o) { return stat_any(p, o, 256); }
#define PG 16383ul
i64 d_mmap(u64 addr, u64 n, i64 prot, i64 flags, i64 fd, i64 off) {
    u32 f = (u32)flags;
    if (f & ~0x1013u || addr || n == 0) die("mmap: flags or address", "");
    if (off & PG) return bad(22);
    n = (n + PG) & ~PG;
    i64 r = S6(222, 0, n + 16384, 0, 0x22, -1, 0);
    if (r < 0) return done(r);
    u64 a = ((u64)r + PG) & ~PG;
    i64 g = S6(222, a, n, prot, (f & 3) | 0x10 | (f & 0x1000 ? 0x20 : 0), (i32)fd, off);
    if (g < 0) { S2(215, r, n + 16384); return done(g); }
    if (a > (u64)r) S2(215, r, a - (u64)r);
    if ((u64)r + 16384 > a) S2(215, a + n, (u64)r + 16384 - a);
    return (i64)a;
}
i64 d_munmap(u64 a, u64 n) { if (a & PG || n == 0) return bad(22); return done(S2(215, a, (n + PG) & ~PG)); }
i64 d_mprotect(u64 a, u64 n, i64 prot) { if (a & PG) return bad(22); return done(S3(226, a, (n + PG) & ~PG, prot)); }
i64 d_poll(void *p, u64 n, i64 ms) {
    i64 t[2] = {(i32)ms / 1000, ((i32)ms % 1000) * 1000000l};
    return done(S6(73, p, (u32)n, (i32)ms < 0 ? 0 : (i64)t, 0, 8, 0));
}
i64 d_dup(i64 fd) { return done(S1(23, (i32)fd)); }
i64 d_dup2(i64 a, i64 b) { if ((i32)a == (i32)b) return done(S3(25, (i32)a, 1, 0)) < 0 ? -1 : (i32)b; return done(S3(24, (i32)a, (i32)b, 0)); }
i64 d_getpid(void) { return S1(172, 0); }
i64 d_getppid(void) { return S1(173, 0); }
i64 d_setsid(void) { return done(S1(157, 0)); }
i64 d_getpgid(i64 p) { return done(S1(155, (i32)p)); }
i64 d_fork(void) { return done(S6(220, 17, 0, 0, 0, 0, 0)); }
i64 d_getdtablesize(void) { u64 l[2]; S4(261, 0, 7, 0, l); return (i64)l[0] > 0x7fffffff ? 0x7fffffff : (i64)l[0]; }
/* EVFILT_PROC / NOTE_EXIT / EV_ONESHOT only: a pidfd of Linux for each process */
i64 d_kqueue(void) { return done(S2(19, 0, 0)); }
struct kev { u64 ident; short filter; u16 flags; u32 fflags; i64 data; u64 udata; };
i64 d_kevent(i64 kq, const struct kev *c, i64 nc, struct kev *out, i64 no, const i64 *wait) {
    struct { i32 fd; short want, got; } p[4];
    i32 n = 0;
    if (S3(25, (i32)kq, 1, 0) < 0) return bad(9);
    if ((i32)nc < 1 || (i32)nc > 4 || (i32)no < (i32)nc || wait) die("kevent: only what the watcher asks", "");
    for (i32 i = 0; i < (i32)nc; i++) {
        if (c[i].filter != -5 || c[i].flags != 0x15 || c[i].fflags != 0x80000000u || c[i].data || c[i].udata) die("kevent: filter or flags", "");
        i64 fd = S2(434, c[i].ident, 0);
        if (fd < 0) { memset(&out[n], 0, sizeof *out); out[n] = c[i]; out[n].flags |= 0x4000; out[n].data = errno_out(-fd); n++; p[i].fd = -1; continue; }
        p[i].fd = (i32)fd; p[i].want = 1; p[i].got = 0;
    }
    if (!n) {
        i64 r = S6(73, p, nc, 0, 0, 8, 0);
        if (r < 0) n = -1;
        else for (i32 i = 0; i < (i32)nc; i++) if (p[i].got) { out[n] = c[i]; out[n].flags = 0x8010; n++; }
        if (n < 0) { for (i32 i = 0; i < (i32)nc; i++) S1(57, p[i].fd); return done(r); }
    }
    for (i32 i = 0; i < (i32)nc; i++) if (p[i].fd >= 0) S1(57, p[i].fd);
    return n;
}
i64 d_execve(const char *path, char **argv, char **envp) { return done(S3(221, path, argv, envp)); }
i64 d_wait4(i64 pid, i32 *st, i64 opt, void *ru) {
    if (ru) die("wait4: rusage", "");
    i64 r = S4(260, (i32)pid, st, (i32)opt, 0);
    if (r > 0 && st && (*st & 127)) *st = (*st & ~127) | sig_out(*st & 127);
    return done(r);
}
i64 d_kill(i64 pid, i64 s) { return done(S2(129, (i32)pid, sig_in((i32)s))); }
i64 d_chdir(const char *p) { return done(S1(49, p)); }
i64 d_rename(const char *a, const char *b) { return done(S6(276, -100, a, -100, b, 0, 0)); }
i64 d_mkdir(const char *p, i64 m) { return done(S3(34, -100, p, (u16)m)); }
i64 d_rmdir(const char *p) { i64 r = S3(35, -100, p, 512); return done(r); }
i64 d_unlink(const char *p) { i64 r = S3(35, -100, p, 0); if (r == -21) r = -1; return done(r); }   /* unlink of a directory is EPERM on macOS */
i64 d_readlink(const char *p, char *b, u64 n) { return done(S4(78, -100, p, b, n)); }
i64 d_chmod(const char *p, i64 m) { return done(S3(53, -100, p, (u16)m)); }
i64 d_getcwd(char *b, u64 n) { i64 r = done(S2(17, b, n)); return r < 0 ? 0 : (i64)b; }
i64 d_nanosleep(void *a, void *b) { return done(S2(101, a, b)); }
i64 d_clock_gettime(i64 id, void *ts) {
    static const i32 map[17] = {0, -1, -1, -1, 4, 6, 1, -1, 1, 1, -1, -1, 2, -1, -1, -1, 3};
    if ((u32)id > 16 || map[(u32)id] < 0) return bad(22);
    return done(S2(113, map[(u32)id], ts));
}
i64 d_getentropy(void *p, u64 n) { if (n > 256) return bad(5); return done(S3(278, p, n, 0)) < 0 ? -1 : 0; }
i64 d_sysconf(i64 id) {
    if ((i32)id != 58) die("sysconf", "");
    u64 set[16]; i64 n = S3(123, 0, sizeof set, set), count = 0;
    for (i64 i = 0; i < n / 8; i++) for (u64 w = set[i]; w; w &= w - 1) count++;
    return count;
}
i64 d_setitimer(i64 w, u64 *it, void *old) {
    if (old) die("setitimer: old", "");
    u64 v[4] = {it[0], (u32)it[1], it[2], (u32)it[3]};
    return done(S3(103, (i32)w, v, 0));
}
static int resource_in(i64 r) { switch ((i32)r) { case 5: return 9; case 6: return 8; case 7: return 6; case 8: return 7; } if ((u32)r > 4) die("resource", ""); return (i32)r; }
i64 d_getrlimit(i64 r, u64 *v) {
    i64 g = done(S2(163, resource_in(r), v));
    if (g == 0) for (int i = 0; i < 2; i++) if (v[i] == ~0ul) v[i] = 0x7ffffffffffffffful;
    return g;
}
i64 d_setrlimit(i64 r, u64 *v) {
    u64 w[2];
    for (int i = 0; i < 2; i++) { if ((i64)v[i] < 0) return bad(22); w[i] = v[i] == 0x7ffffffffffffffful ? ~0ul : v[i]; }
    if ((i32)r == 8 && v[0] > 10240) return bad(22);
    return done(S2(164, resource_in(r), w));
}
/* directories */
struct dir { i32 fd; u32 at, have; u8 buf[4096]; u8 ent[1048]; };
i64 d_fdopendir(i64 fd) {
    i64 r = S6(222, 0, sizeof(struct dir), 3, 0x22, -1, 0);
    if (r < 0) return 0;
    ((struct dir *)r)->fd = (i32)fd;
    return r;
}
i64 d_readdir(struct dir *d) {
    if (d->at >= d->have) {
        i64 r = S3(61, d->fd, d->buf, 4096);
        if (r < 0) { done(r); return 0; }
        if (r == 0) return 0;
        d->have = (u32)r;
        d->at = 0;
    }
    u8 *e = d->buf + d->at;
    d->at += *(u16 *)(e + 16);
    u32 n = (u32)len((char *)e + 19);
    memset(d->ent, 0xa5, sizeof d->ent);
    *(u64 *)d->ent = *(u64 *)e;
    *(u16 *)(d->ent + 16) = (u16)((21 + n + 4) & ~3u);
    *(u16 *)(d->ent + 18) = (u16)n;
    d->ent[20] = e[18];
    memcpy(d->ent + 21, e + 19, n + 1);
    return (i64)d->ent;
}
i64 d_closedir(struct dir *d) { i64 r = S1(57, d->fd); S2(215, d, sizeof(struct dir)); return done(r); }
/* signals */
static void (*handlers[33])(i32);
static void on_signal(int s) { handlers[sig_out(s)](sig_out(s)); }
static void restorer(void) { __asm__ volatile("mov x8, #139\n\tsvc #0"); }
i64 d_sigaction(i64 s, u8 *act, void *old) {
    if (old || !act) die("sigaction: old", "");
    u64 k[4] = {*(u64 *)act, 0, (u64)restorer, mask_in(*(u32 *)(act + 8))};
    u32 f = *(u32 *)(act + 12);
    if (f & ~2u) die("sigaction: flags", "");
    k[1] = 0x04000000 | (f & 2 ? 0x10000000 : 0);
    if (k[0] > 1) { handlers[(u32)s & 31] = (void (*)(i32))k[0]; k[0] = (u64)on_signal; }
    return done(S4(134, sig_in((i32)s), k, 0, 8));
}
i64 d_sigprocmask(i64 how, u32 *set, void *old) {
    if (old || (u32)how < 1 || (u32)how > 3) die("sigprocmask", "");
    u64 m = mask_in(*set);
    return done(S4(135, (i32)how - 1, &m, 0, 8));
}
/* sockets */
static int address_in(const u8 *sa, u64 n, u8 *out) {
    if (n != 16 || sa[0] != 16 || sa[1] != 2) return 0;
    memcpy(out, sa, 16);
    out[0] = 2; out[1] = 0;
    return 1;
}
static void address_out(u8 *sa) { sa[1] = sa[0]; sa[0] = 16; }
i64 d_socket(i64 d, i64 t, i64 p) { if ((u32)t > 15) die("socket: type", ""); return done(S3(198, (i32)d, (i32)t, (i32)p)); }
i64 d_connect(i64 fd, u8 *sa, u64 n) { u8 a[16]; if (!address_in(sa, n, a)) return bad(47); return done(S3(203, (i32)fd, a, 16)); }
i64 d_bind(i64 fd, u8 *sa, u64 n) { u8 a[16]; if (!address_in(sa, n, a)) return bad(47); return done(S3(200, (i32)fd, a, 16)); }
i64 d_listen(i64 fd, i64 n) { return done(S2(201, (i32)fd, (i32)n)); }
i64 d_getsockname(i64 fd, u8 *sa, u32 *n) { i64 r = S3(204, (i32)fd, sa, n); if (r == 0) address_out(sa); return done(r); }
i64 d_getpeername(i64 fd, u8 *sa, u32 *n) { i64 r = S3(205, (i32)fd, sa, n); if (r == 0) address_out(sa); return done(r); }
i64 d_accept(i64 fd, void *sa, void *n) {
    if (sa || n) die("accept: address", "");
    i64 r = S4(242, (i32)fd, 0, 0, 0);
    if (r >= 0) S3(25, r, 4, S3(25, (i32)fd, 3, 0) & 0x800);        /* the listening socket's O_NONBLOCK is inherited */
    return done(r);
}
i64 d_shutdown(i64 fd, i64 how) { return done(S2(210, (i32)fd, (i32)how)); }
static int option_in(i64 *level, i64 *o) {
    if ((i32)*level == 6) { *level = 6; *o = (i32)*o; return (i32)*o == 1; }
    if ((i32)*level != 0xffff) return 0;
    *level = 1;
    static const u16 map[][2] = {{4, 2}, {0x1007, 4}, {0x1008, 3}, {0x20, 6}, {0x1001, 7}, {0x1002, 8}, {8, 9}, {0x1080, 13}, {0x200, 15}, {0x1006, 20}, {0x1005, 21}};
    for (int i = 0; i < 11; i++) if (map[i][0] == (i32)*o) { *o = map[i][1]; return 1; }
    return 0;
}
i64 d_setsockopt(i64 fd, i64 level, i64 o, void *v, u64 n) {
    if ((i32)level == 0xffff && (i32)o == 0x1022) { nosigpipe[(u32)fd & 65535] = 1; return 0; }
    if (!option_in(&level, &o)) return bad(42);
    if (o == 20 || o == 21) { u64 t[2] = {((u64 *)v)[0], ((u32 *)v)[2]}; return done(S6(208, (i32)fd, level, o, t, 16, 0)); }
    return done(S6(208, (i32)fd, level, o, v, (u32)n, 0));
}
i64 d_getsockopt(i64 fd, i64 level, i64 o, void *v, u32 *n) {
    if (!option_in(&level, &o)) return bad(42);
    i64 r = S6(209, (i32)fd, level, o, v, n, 0);
    if (r == 0 && o == 4 && *(i32 *)v) *(i32 *)v = errno_out(*(i32 *)v);
    if (r == 0 && (o == 20 || o == 21)) ((u32 *)v)[3] = 0xa5a5a5a5;
    return done(r);
}
i64 d_sendto(i64 fd, void *p, u64 n, i64 flags, void *to, u64 tn) {
    if ((u32)flags || to || tn) die("sendto: flags or address", "");
    return done(S6(206, (i32)fd, p, n, nosigpipe[(u32)fd & 65535] ? 0x4000 : 0, 0, 0));
}
i64 d_recvfrom(i64 fd, void *p, u64 n, i64 flags, void *from, void *fn) {
    if ((u32)flags & ~0xc3u || from || fn) die("recvfrom: flags or address", "");
    return done(S6(207, (i32)fd, p, n, (flags & 3) | (flags & 0x80 ? 0x40 : 0) | (flags & 0x40 ? 0x100 : 0), 0, 0));
}
i64 d_pipe(i32 *fds) { return done(S2(59, fds, 0)); }
i64 d_exit(i64 c) { S1(94, (i32)c); __builtin_unreachable(); }
i64 d_error(void) { return (i64)&darwin_errno; }
/* dlopen: one library of its own, "libmodel.dylib", for std.clib.  Its function "stacked" answers from what stands on the stack, where Darwin (unlike Linux) gives an argument only its own size */
i64 d_dlopen(const char *name, i64 flags) { if ((i32)flags != 2) die("dlopen: flags", ""); return same(name, "libmodel.dylib") ? 77 : 0; }
i64 d_dlerror(void) { return (i64)"dlopen: no such file"; }
i64 d_model_hello(const char *s) { static char out[64] = "hello, "; u64 n = len(s); if (n > 50) n = 50; memcpy(out + 7, s, n); out[7 + n] = 0; return (i64)out; }
i64 d_model_weigh(i64 a, i64 b, i64 c, i64 d, i64 e, i64 f, i64 g, i64 h) { return a + 2 * b + 3 * c + 4 * d + 5 * e + 6 * f + 7 * g + 8 * h; }
double t_model_mix(double a, i64 b, float c, i64 d) { return a * 1000 + (double)b * 100 + (double)c * 10 + (double)d; }
i64 d_model_stacked(const u8 *p) { return *(const i32 *)p * 1000000l + p[4] * 10000l + *(const i64 *)(p + 8); }
i64 d_exe(char *b, u32 *n) { u64 l = len(program_path) + 1; if (*n < l) { *n = (u32)l; return -1; } memcpy(b, program_path, l); return 0; }

/* thunks: the caller-saved registers are destroyed, sp must be 16-byte aligned, kind I has garbage above bit 31, kind V takes argument 3 from the stack */
#define TRASH "mov x1, #0xdead\n\tmovk x1, #0xdead, lsl #48\n\tmov x2, x1\n\tmov x3, x1\n\tmov x4, x1\n\tmov x5, x1\n\tmov x6, x1\n\tmov x7, x1\n\tmov x8, x1\n\tmov x9, x1\n\tmov x10, x1\n\t" \
    "mov x11, x1\n\tmov x12, x1\n\tmov x13, x1\n\tmov x14, x1\n\tmov x15, x1\n\tmov x16, x1\n\tmov x17, x1\n\tmov x18, x1\n\tfmov d0, x1\n\tfmov d1, x1\n\tfmov d16, x1\n\t"
#define THUNK(name, first, last) \
    __asm__(".text\n.align 2\n.global t_" #name "\nt_" #name ":\n\t" first "stp x29, x30, [sp, #-16]!\n\tmov x29, sp\n\tbl d_" #name "\n\t" TRASH last "ldp x29, x30, [sp], #16\n\tret\n"); \
    void t_##name(void);
#define UPPER "and x0, x0, #0xffffffff\n\tmovk x0, #0x5555, lsl #32\n\t"
#define L(name) THUNK(name, "", "")
#define I(name) THUNK(name, "", UPPER)
#define V(name) THUNK(name, "ldr x2, [sp]\n\t", UPPER)
L(read) L(write) L(pread) V(open) I(close) V(fcntl) I(stat) I(lstat) L(mmap) I(munmap) I(mprotect) I(poll) I(dup) I(dup2) I(getpid) I(getppid) I(setsid) I(getpgid) I(fork) I(getdtablesize) I(kqueue) I(kevent)
I(execve) I(wait4) I(kill) I(chdir) I(rename) I(mkdir) I(rmdir) I(unlink) L(readlink) I(chmod) L(getcwd) I(nanosleep) I(clock_gettime) I(getentropy) L(sysconf) I(setitimer) I(getrlimit)
I(setrlimit) L(fdopendir) L(readdir) I(closedir) I(sigaction) I(sigprocmask) I(socket) I(connect) I(bind) I(listen) I(getsockname) I(getpeername) I(accept) I(shutdown)
I(setsockopt) I(getsockopt) L(sendto) L(recvfrom) I(pipe) I(exit) L(error) I(exe) L(dlopen) L(dlerror) L(model_hello) L(model_weigh)
THUNK(model_stacked, "mov x0, sp\n\t", "")
void t_dlsym(void);
static const struct { const char *name; void (*fn)(void); } model[] = {{"hello", t_model_hello}, {"weigh", t_model_weigh}, {"mix", (void (*)(void))t_model_mix}, {"stacked", t_model_stacked}};
i64 d_dlsym(i64 handle, const char *name) {
    if (handle == 77) for (u64 i = 0; i < sizeof model / sizeof model[0]; i++) if (same(model[i].name, name)) return (i64)model[i].fn;
    return 0;
}
L(dlsym)
static const struct { const char *name; void (*fn)(void); i32 raw; void *direct; } table[] = {
#define E(sym, fn, raw) {sym, t_##fn, raw, d_##fn}
    E("_read", read, 3), E("_write", write, 4), E("_pread", pread, 153), E("_open", open, 5), E("_close", close, 6), E("_fcntl", fcntl, 92), E("_stat", stat, 338), E("_lstat", lstat, 340),
    E("_mmap", mmap, 197), E("_munmap", munmap, 73), E("_mprotect", mprotect, 74), E("_poll", poll, 230), E("_dup", dup, 41), E("_dup2", dup2, 90), E("_getpid", getpid, 20),
    E("_getppid", getppid, 39), E("_setsid", setsid, 147), E("_getpgid", getpgid, 151), E("_fork", fork, 2), E("_getdtablesize", getdtablesize, 89), E("_kqueue", kqueue, 362), E("_kevent", kevent, 363), E("_execve", execve, 59), E("_wait4", wait4, 7), E("_kill", kill, 37),
    E("_chdir", chdir, 12), E("_rename", rename, 128), E("_mkdir", mkdir, 136), E("_rmdir", rmdir, 137), E("_unlink", unlink, 10), E("_readlink", readlink, 58), E("_chmod", chmod, 15),
    E("_getcwd", getcwd, -1), E("_nanosleep", nanosleep, -1), E("_clock_gettime", clock_gettime, -1), E("_getentropy", getentropy, 500), E("_sysconf", sysconf, -1), E("_setitimer", setitimer, 83),
    E("_getrlimit", getrlimit, 194), E("_setrlimit", setrlimit, 195), E("_fdopendir", fdopendir, -1), E("_readdir", readdir, -1), E("_closedir", closedir, -1),
    E("_sigaction", sigaction, -1), E("_sigprocmask", sigprocmask, 48), E("_socket", socket, 97), E("_connect", connect, 98), E("_bind", bind, 104), E("_listen", listen, 106),
    E("_getsockname", getsockname, 32), E("_getpeername", getpeername, 31), E("_accept", accept, 30), E("_shutdown", shutdown, 134), E("_setsockopt", setsockopt, 105),
    E("_getsockopt", getsockopt, 118), E("_sendto", sendto, 133), E("_recvfrom", recvfrom, 29), E("_pipe", pipe, -1), E("__exit", exit, 1), E("___error", error, -1),
    E("__NSGetExecutablePath", exe, -1), E("_dlopen", dlopen, -1), E("_dlsym", dlsym, -1), E("_dlerror", dlerror, -1)};
#define COUNT (sizeof table / sizeof table[0])
static u64 resolve(const char *name) {
    for (u64 i = 0; i < COUNT; i++) if (same(table[i].name, name)) return (u64)table[i].fn;
    die("symbol not found in libSystem:", name);
    return 0;
}

/* raw system calls: ucontext of AArch64 Linux: uc_mcontext at 176 = fault_address, regs[31], sp, pc, pstate */
static void on_trap(int s, void *info, u8 *uc) {
    u64 *m = (u64 *)(uc + 176), *x = m + 1;
    u64 nr = x[16];
    i64 r = 0;
    int second = 0;
    u64 rv1 = 0;
    (void)s; (void)info;
    darwin_errno = 0;
    if (nr == 42) { i32 f[2]; r = d_pipe(f); if (r == 0) { r = f[0]; rv1 = (u64)f[1]; second = 1; } }
    else if (nr == 2) { u64 parent = (u64)d_getpid(); r = d_fork(); second = 1; rv1 = 0; if (r == 0) { r = (i64)parent; rv1 = 1; } }
    else if (nr == 93) { i64 t[2] = {((i64 *)x[4])[0], (i64)((u32 *)x[4])[2] * 1000}; r = d_nanosleep(t, 0); }
    else if (nr == 116) { r = d_clock_gettime(0, (void *)x[0]); if (r == 0) { ((u32 *)x[0])[2] = (u32)(((u64 *)x[0])[1] / 1000); ((u32 *)x[0])[3] = 0xa5a5a5a5; } }
    else if (nr == 46) { u8 *a = (u8 *)x[1]; u8 k[16]; if (*(u64 *)a > 1) die("raw sigaction with a handler", ""); memcpy(k, a, 8); memcpy(k + 8, a + 16, 8); r = d_sigaction((i64)x[0], k, (void *)x[2]); }
    else if (nr == 344) {
        r = done(S3(61, x[0], x[1], x[2] / 2));                       /* Linux records, moved to Darwin's layout (two bytes longer) from the end */
        if (r > 0) {
            u8 *b = (u8 *)x[1]; static u8 tmp[65536]; u32 out = 0;
            for (u32 at = 0; at < (u32)r;) { u8 *e = b + at; u32 n = (u32)len((char *)e + 19), rl = (21 + n + 1 + 7) & ~7u; memset(tmp + out, 0, rl); *(u64 *)(tmp + out) = *(u64 *)e;
                *(u16 *)(tmp + out + 16) = (u16)rl; *(u16 *)(tmp + out + 18) = (u16)n; tmp[out + 20] = e[18]; memcpy(tmp + out + 21, e + 19, n); out += rl; at += *(u16 *)(e + 16); }
            memcpy(b, tmp, out); r = out;
        }
    } else {
        u64 i = 0;
        while (i < COUNT && table[i].raw != (i32)nr) i++;
        if (i == COUNT) die("raw system call without a model", "");
        r = ((i64 (*)(u64, u64, u64, u64, u64, u64))table[i].direct)(x[0], x[1], x[2], x[3], x[4], x[5]);
    }
    if (r == -1 && darwin_errno) { x[0] = (u64)darwin_errno; m[34] |= 1ul << 29; } else { x[0] = (u64)r; m[34] &= ~(1ul << 29); }
    if (second) x[1] = rv1; else x[1] = 0xdeaddead;
    x[16] = x[17] = 0xdeaddead;
    m[33] += 4;
}

static u64 uleb(const u8 **p) { u64 v = 0, s = 0; u8 b; do { b = *(*p)++; v |= (u64)(b & 127) << s; s += 7; } while (b & 128); return v; }

void start_c(u64 *sp) {
    u64 argc = sp[0];
    char **argv = (char **)(sp + 1), **envp = argv + argc + 1;
    if (argc < 3) die("usage:", "machorun PROGRAM ARGV0 [ARGS...]");
    program_path = argv[1];
    i64 fd = S4(56, -100, argv[1], 0x80000, 0);
    if (fd < 0) die("cannot open", argv[1]);
    struct lstat st;
    S2(80, fd, &st);
    i64 image = S6(222, 0, st.size, 1, 2, fd, 0);
    if (image < 0) die("cannot map", argv[1]);
    const u8 *f = (const u8 *)image;
    const u32 *h = (const u32 *)f;
    if (h[0] != 0xfeedfacf || h[1] != 0x0100000c || h[3] != 2) die("not an arm64 Mach-O executable:", argv[1]);
    if ((h[6] & 0x200085) != 0x200085) die("header flags", "");
    u64 slide = 0x100000000ul, base = 0, entry = 0, segs[8], nsegs = 0;
    const u8 *binds = 0, *binds_end = 0, *chained = 0;
    int dylinker = 0, libsystem = 0, traps = 0, sig = 0;
    const u8 *c = f + 32;
    for (u32 i = 0; i < h[4]; i++, c += ((const u32 *)c)[1]) {
        const u32 *w = (const u32 *)c;
        if (w[0] == 0x19) {
            u64 va = *(u64 *)(c + 24), vs = *(u64 *)(c + 32), fo = *(u64 *)(c + 40), fs = *(u64 *)(c + 48);
            u32 prot = w[15];
            segs[nsegs++] = va;
            if (!prot) continue;
            if (va & PG || (vs & PG && prot != 1) || fo & PG || fs > vs) die("segment alignment", "");
            if (fo == 0 && fs) base = va;
            i64 r = S6(222, va + slide, (vs + PG) & ~PG, 3, 0x32 | 0x100000, -1, 0);
            if (r != (i64)(va + slide)) die("cannot map a segment", "");
            memcpy((void *)(va + slide), f + fo, fs);
            if (prot & 4) {
                for (u32 *q = (u32 *)(va + slide), *e = (u32 *)(va + slide + fs); q < e; q++) if (*q == 0xd4001001) { *q = 0xd4200000 | (0x80 << 5); traps = 1; }
                S3(226, va + slide, vs, 5);
                for (u64 q = va + slide; q < va + slide + vs; q += 64) __asm__ volatile("dc cvau, %0\n\tdsb ish\n\tic ivau, %0\n\tdsb ish\n\tisb" :: "r"(q));
            }
        } else if (w[0] == 0x80000022) { binds = f + w[4]; binds_end = binds + w[5]; if (w[3] || w[7] || w[9]) die("rebase or lazy binds", ""); }
        else if (w[0] == 0x80000034) chained = f + w[2];
        else if (w[0] == 0xe) dylinker = 1;
        else if (w[0] == 0x1d) sig = 1;
        else if (w[0] == 0xc) libsystem = same((const char *)c + w[2], "/usr/lib/libSystem.B.dylib");
        else if (w[0] == 0x80000028) entry = *(u64 *)(c + 8);
    }
    if (!dylinker || !libsystem || !sig || !entry) die("a load command is missing", "");
    if (binds) {
        const char *name = 0; u64 at = 0; int type = 0, lib = 0;
        while (binds < binds_end) {
            u8 op = *binds & 0xf0, im = *binds & 15;
            binds++;
            if (op == 0) break;
            else if (op == 0x10) lib = im;
            else if (op == 0x40) { name = (const char *)binds; binds += len(name) + 1; }
            else if (op == 0x50) type = im;
            else if (op == 0x70) at = segs[im] + slide + uleb(&binds);
            else if (op == 0x90) { if (lib != 1 || type != 1 || !name) die("bind state", ""); *(u64 *)at = resolve(name); at += 8; }
            else die("bind opcode", "");
        }
    }
    if (chained) {
        const u32 *q = (const u32 *)chained;
        if (q[0] || q[5] != 1 || q[6]) die("chained fixups header", "");
        const u32 *starts = (const u32 *)(chained + q[1]);
        const u32 *im = (const u32 *)(chained + q[2]);
        const char *names = (const char *)chained + q[3];
        if (starts[0] != nsegs) die("chained fixups: segment count", "");
        for (u32 s = 0; s < starts[0]; s++) {
            if (!starts[1 + s]) continue;
            const u8 *g = (const u8 *)starts + starts[1 + s];
            if (*(u16 *)(g + 4) != 16384 || (*(u16 *)(g + 6) != 6 && *(u16 *)(g + 6) != 2)) die("chained fixups: page size or pointer format", "");
            if (*(u64 *)(g + 8) != segs[s] - base) die("chained fixups: segment offset", "");
            for (u32 p = 0; p < *(u16 *)(g + 20); p++) {
                u16 start = *(u16 *)(g + 22 + 2 * p);
                if (start == 0xffff) continue;
                u64 at = segs[s] + slide + p * 16384ul + start, v, next;
                do {
                    v = *(u64 *)at;
                    next = (v >> 51) & 0xfff;
                    if (!(v >> 63)) die("chained fixups: rebase", "");
                    u32 k = v & 0xffffff;
                    if (k >= q[4] || (im[k] & 0xff) != 1) die("chained fixups: import", "");
                    *(u64 *)at = resolve(names + (im[k] >> 9));
                    at += next * 4;
                } while (next);
            }
        }
    }
    if (traps) {
        u64 k[4] = {(u64)on_trap, 0x04000000 | 4 | 0x40000000, (u64)restorer, 0};
        S4(134, 5, k, 0, 8);
    }
    S1(57, fd);
    /* argv, envp and apple somewhere else than on the initial stack: only the registers of LC_MAIN say where */
    static char *apple[2];
    u64 n = 0;
    while (envp[n]) n++;
    char **copy = (char **)S6(222, 0, (argc + n + 4) * 8, 3, 0x22, -1, 0);
    for (u64 i = 2; i <= argc; i++) copy[i - 2] = argv[i];
    char **ecopy = copy + argc;
    for (u64 i = 0; i <= n; i++) ecopy[i] = envp[i];
    ((void (*)(u64, char **, char **, char **))(base + slide + entry))(argc - 2, copy, ecopy, apple);
    die("the program returned from its entry", "");
}
__asm__(".text\n.global _start\n_start:\n\tmov x0, sp\n\tmov x29, #0\n\tand x1, x0, #-16\n\tmov sp, x1\n\tbl start_c\n");
