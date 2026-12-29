#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* amortised append buffer (the C counterpart of a string builder) */
typedef struct { char *p; size_t len, cap; } Buf;

static void buf_push(Buf *b, char c) {
    if (b->len + 1 >= b->cap) {
        b->cap = b->cap ? b->cap * 2 : 64;
        b->p = realloc(b->p, b->cap);
    }
    b->p[b->len++] = c;
    b->p[b->len] = 0;
}

static char *build(size_t *n) {
    Buf b = {0, 0, 0};
    for (int i = 0; i < 200000; i++) buf_push(&b, (char)(97 + i % 26));
    *n = b.len;
    return b.p;
}

/* replace every non-overlapping occurrence of `from` by `to`, scanning left to right; returns a new heap string */
static char *replace_all(const char *s, size_t n, const char *from, const char *to, size_t *outn) {
    size_t fl = strlen(from), tl = strlen(to);
    char *out = malloc(n * (tl > fl ? tl : 1) + 1);
    size_t o = 0, i = 0;
    while (i < n) {
        if (i + fl <= n && memcmp(s + i, from, fl) == 0) {
            memcpy(out + o, to, tl);
            o += tl;
            i += fl;
        } else {
            out[o++] = s[i++];
        }
    }
    out[o] = 0;
    *outn = o;
    return out;
}

static long long checksum(const char *s, size_t n) {
    long long h = 7;
    for (size_t i = 0; i < n; i++) h = (h * 31 + (unsigned char)s[i]) % 1000000007LL;
    return h;
}

static void run(void) {
    long long total = 0;
    size_t n = 0;
    for (int rep = 0; rep < 5; rep++) {
        size_t len;
        char *s = build(&len);
        size_t l1, l2;
        char *s1 = replace_all(s, len, "abc", "X", &l1);
        free(s);
        char *s2 = replace_all(s1, l1, "mno", "__", &l2);
        free(s1);
        total = (total + checksum(s2, l2)) % 1000000007LL;
        n = l2;
        free(s2);
    }
    printf("%zu %lld\n", n, total);
}

int main(void) {
    run();
    return 0;
}
