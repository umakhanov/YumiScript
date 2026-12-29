#include <cstdio>
#include <memory>
#include <vector>
struct P {
    double x, y;
    long n;
    void move(double dx, double dy) { x += dx; y += dy; n += 1; }
    double dot(double a, double b) const { return x * a + y * b; }
};
int main() {
    auto p = std::make_shared<P>(P{0.0, 1.0, 0});
    std::vector<std::shared_ptr<P>> q{p};
    double s = 0.0;
    for (long i = 0; i < 10000000; i++) {
        p->move(0.5, 1.5);
        s += q[0]->dot(0.25, 0.125);
    }
    printf("%.1f %.1f %.1f %ld\n", s, p->x, p->y, p->n);
}
