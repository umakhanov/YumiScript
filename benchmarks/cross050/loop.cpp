#include <cstdio>

static long long run() {
    long long s = 0, i = 0;
    while (i < 20000000) {
        s += i % 7;
        i += 1;
    }
    return s;
}

int main() {
    std::printf("%lld\n", run());
    return 0;
}
