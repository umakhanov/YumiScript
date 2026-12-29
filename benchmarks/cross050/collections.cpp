#include <cstdio>
#include <vector>

static void run() {
    std::vector<long long> lb;
    for (long long i = 0; i < 1000000; i++) lb.push_back(i % 1000);
    long long s1 = 0;
    std::size_t i = 0;
    while (i < lb.size()) {
        s1 += lb[i];
        i += 1;
    }
    long long s2 = 0;
    for (int k = 0; k < 500000; k++) {
        s2 += lb.back();
        lb.pop_back();
    }
    std::printf("%lld %lld %zu\n", s1, s2, lb.size());
}

int main() {
    run();
    return 0;
}
