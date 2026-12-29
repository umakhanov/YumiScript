#include <stdio.h>
#include <stdlib.h>

static int cmp(const void *a, const void *b) {
    long long x = *(const long long *)a, y = *(const long long *)b;
    return (x > y) - (x < y);
}

static void run(void) {
    enum { N = 200000 };
    long long *xs = malloc(sizeof(long long) * N);
    long long x = 12345;
    for (int i = 0; i < N; i++) {
        x = (x * 1103515245LL + 12345) % 2147483648LL;
        xs[i] = x;
    }
    qsort(xs, N, sizeof(long long), cmp);
    long long h = 7;
    for (int i = 0; i < N; i++) h = (h * 31 + xs[i]) % 1000000007LL;
    printf("%lld %lld %lld %lld\n", xs[0], xs[100000], xs[199999], h);
    free(xs);
}

int main(void) {
    run();
    return 0;
}
