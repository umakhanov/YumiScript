#include <stdio.h>
#include <stdbool.h>

static int run(void) {
    enum { N = 3000 };
    static bool flags[N + 1];
    for (int k = 0; k <= N; k++) flags[k] = true;
    int i = 2;
    while (i * i <= N) {
        if (flags[i]) {
            int j = i * i;
            while (j <= N) {
                flags[j] = false;
                j += i;
            }
        }
        i += 1;
    }
    int count = 0;
    for (int m = 2; m <= N; m++)
        if (flags[m]) count++;
    return count;
}

int main(void) {
    printf("%d\n", run());
    return 0;
}
