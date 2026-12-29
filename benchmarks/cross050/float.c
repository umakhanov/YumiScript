#include <stdio.h>

static void run(void) {
    double x = 1.0, acc = 0.0;
    for (long long i = 0; i < 2000000; i++) {
        x = x * 1.0000001 + 0.5 / (double)(i + 1);
        acc = acc + x * 0.000001;
    }
    printf("%lld %lld\n", (long long)(x * 1000000.0), (long long)(acc * 1000000.0));
}

int main(void) {
    run();
    return 0;
}
