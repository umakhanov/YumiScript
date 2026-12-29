#include <cmath>
#include <cstdio>
#include <vector>
using V = std::vector<double>;
static double item(long i, long j) { return 1.0 / ((double)((i + j) * (i + j + 1)) / 2 + i + 1); }
static V times(const V& v, bool turned) {
    V out;
    long n = v.size();
    for (long i = 0; i < n; i++) {
        double s = 0;
        for (long j = 0; j < n; j++) s += (turned ? item(j, i) : item(i, j)) * v[j];
        out.push_back(s);
    }
    return out;
}
static double dot(const V& a, const V& b) { double s = 0; for (size_t i = 0; i < a.size(); i++) s += a[i] * b[i]; return s; }
int main() {
    V u(500, 1.0), v;
    for (int k = 0; k < 10; k++) { v = times(times(u, false), true); u = times(times(v, false), true); }
    printf("%.9f\n", std::sqrt(dot(u, v) / dot(v, v)));
}
