#include <stdio.h>

static long long gcd(long long a, long long b) {
    while (b != 0) {
        long long t = a % b;
        a = b;
        b = t;
    }
    return a;
}

static long long run(void) {
    long long total = 0;
    for (long long a = 1; a <= 2000; a++)
        for (long long b = 1; b <= 2000; b++)
            total += gcd(a, b);
    return total;
}

int main(void) {
    printf("%lld\n", run());
    return 0;
}
