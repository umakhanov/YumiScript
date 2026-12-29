#include <cstdio>
static int steps(double cx, double cy, int most) {
    double x = 0, y = 0;
    for (int i = 0; i < most; i++) {
        double xx = x * x, yy = y * y;
        if (xx + yy > 4) return i;
        y = 2 * x * y + cy;
        x = xx - yy + cx;
    }
    return most;
}
int main() {
    int size = 600;
    long inside = 0, all = 0;
    for (int row = 0; row < size; row++) for (int column = 0; column < size; column++) {
        int n = steps((double)(3 * column) / size - 2, (double)(2 * row) / size - 1, 100);
        all += n;
        if (n == 100) inside++;
    }
    printf("%ld %ld\n", inside, all);
}
