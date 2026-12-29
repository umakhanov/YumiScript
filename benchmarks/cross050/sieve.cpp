#include <cstdio>
#include <vector>

static int run() {
    const int n = 3000;
    std::vector<bool> flags(n + 1, true);
    int i = 2;
    while (i * i <= n) {
        if (flags[i]) {
            int j = i * i;
            while (j <= n) {
                flags[j] = false;
                j += i;
            }
        }
        i += 1;
    }
    int count = 0;
    for (int m = 2; m <= n; m++)
        if (flags[m]) count++;
    return count;
}

int main() {
    std::printf("%d\n", run());
    return 0;
}
