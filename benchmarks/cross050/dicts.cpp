#include <cstdio>
#include <string>
#include <unordered_map>

static void run() {
    std::unordered_map<std::string, long long> m;
    for (long long i = 0; i < 200000; i++) m[std::to_string(i)] = i * 3;
    long long total = 0;
    for (long long i = 0; i < 200000; i++) total += m[std::to_string(i)];
    std::printf("%lld %zu\n", total, m.size());
}

int main() {
    run();
    return 0;
}
