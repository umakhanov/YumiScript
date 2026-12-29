// ABI probe: raw system calls, no libc. Prints facts that differ between linux-x86_64 and linux-aarch64.
typedef long L;
#if defined(__aarch64__)
static L sc(L n, L a, L b, L c, L d) {
    register L x8 __asm__("x8") = n; register L x0 __asm__("x0") = a; register L x1 __asm__("x1") = b; register L x2 __asm__("x2") = c; register L x3 __asm__("x3") = d;
    __asm__ volatile("svc 0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3) : "memory"); return x0; }
#define SYS_WRITE 64
#define SYS_EXIT 93
#define OPEN(path, flags) sc(56, -100, (L)(path), (flags), 0)
#define STAT(path, buf) sc(79, -100, (L)(path), (L)(buf), 0)
#define NAME "linux-aarch64"
__asm__(".globl _start\n_start:\n mov x0, sp\n bl c_main\n");
#else
static L sc(L n, L a, L b, L c, L d) {
    L r; register L r10 __asm__("r10") = d;
    __asm__ volatile("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b), "d"(c), "r"(r10) : "rcx", "r11", "memory"); return r; }
#define SYS_WRITE 1
#define SYS_EXIT 60
#define OPEN(path, flags) sc(2, (L)(path), (flags), 0, 0)
#define STAT(path, buf) sc(4, (L)(path), (L)(buf), 0, 0)
#define NAME "linux-x86_64"
__asm__(".globl _start\n_start:\n mov %rsp, %rdi\n call c_main\n");
#endif
static void out(const char *s) { int n = 0; while (s[n]) n++; sc(SYS_WRITE, 1, (L)s, n, 0); }
static void num(L v) { char b[24]; int i = 23; b[i] = 0; int neg = v < 0; if (neg) v = -v; do { b[--i] = '0' + v % 10; v /= 10; } while (v); if (neg) b[--i] = '-'; out(b + i); }
void c_main(L *sp) {
    unsigned char buf[256];
    out(NAME "\n");
    for (int i = 0; i < 256; i++) buf[i] = 0;
    L r = STAT(DIR "/file", buf);
    out("stat result "); num(r); out("\n");
    for (int off = 0; off + 4 <= 144; off += 4) {
        unsigned v = buf[off] | buf[off + 1] << 8 | buf[off + 2] << 16 | (unsigned)buf[off + 3] << 24;
        if (v == 0100640) { out("st_mode (0100640) at offset "); num(off); out("\n"); }
    }
    L a = OPEN(DIR "/link", 0x20000);   // the value rt/sys.yus uses for O_NOFOLLOW (x86-64 numbering)
    out("open(symlink, 0x20000) = "); num(a); out(a < 0 ? " (refused)\n" : " (followed the link)\n");
    L b = OPEN(DIR "/link", 0x8000);    // O_NOFOLLOW in the asm-generic numbering used by aarch64
    out("open(symlink, 0x8000)  = "); num(b); out(b < 0 ? " (refused)\n" : " (followed the link)\n");
    sc(SYS_EXIT, 0, 0, 0, 0);
}
