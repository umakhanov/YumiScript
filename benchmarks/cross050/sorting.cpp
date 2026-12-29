#include <algorithm>
#include <cstdio>
#include <vector>

static void run() {
    std::vector<long long> xs;
    xs.reserve(200000);
    long long x = 12345;
    for (int i = 0; i < 200000; i++) {
        x = (x * 1103515245LL + 12345) % 2147483648LL;
        xs.push_back(x);
    }
    std::sort(xs.begin(), xs.end());
    long long h = 7;
    for (long long v : xs) h = (h * 31 + v) % 1000000007LL;
    std::printf("%lld %lld %lld %lld\n", xs[0], xs[100000], xs[199999], h);
}

int main() {
    run();
    return 0;
}
