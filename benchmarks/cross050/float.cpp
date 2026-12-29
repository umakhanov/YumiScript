#include <cstdio>

static void run() {
    double x = 1.0, acc = 0.0;
    for (long long i = 0; i < 2000000; i++) {
        x = x * 1.0000001 + 0.5 / static_cast<double>(i + 1);
        acc = acc + x * 0.000001;
    }
    std::printf("%lld %lld\n", static_cast<long long>(x * 1000000.0), static_cast<long long>(acc * 1000000.0));
}

int main() {
    run();
    return 0;
}
