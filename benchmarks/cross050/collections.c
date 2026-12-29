#include <stdio.h>
#include <stdlib.h>

static void run(void) {
    /* growable array with amortised doubling */
    long long *lb = NULL;
    size_t len = 0, cap = 0;
    for (long long i = 0; i < 1000000; i++) {
        if (len == cap) {
            cap = cap ? cap * 2 : 1024;
            lb = realloc(lb, cap * sizeof(long long));
        }
        lb[len++] = i % 1000;
    }
    long long s1 = 0;
    size_t i = 0;
    while (i < len) {
        s1 += lb[i];
        i += 1;
    }
    long long s2 = 0;
    for (int k = 0; k < 500000; k++) s2 += lb[--len];
    printf("%lld %lld %zu\n", s1, s2, len);
    free(lb);
}

int main(void) {
    run();
    return 0;
}
