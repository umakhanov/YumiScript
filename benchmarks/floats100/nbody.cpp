#include <cmath>
#include <cstdio>
#include <vector>
struct Body { double x, y, z, vx, vy, vz, mass; };
static double energy(const std::vector<Body>& s) {
    double e = 0;
    for (size_t i = 0; i < s.size(); i++) {
        const Body& a = s[i];
        e += 0.5 * a.mass * (a.vx * a.vx + a.vy * a.vy + a.vz * a.vz);
        for (size_t j = i + 1; j < s.size(); j++) {
            const Body& b = s[j];
            double dx = a.x - b.x, dy = a.y - b.y, dz = a.z - b.z;
            e -= a.mass * b.mass / std::sqrt(dx * dx + dy * dy + dz * dz);
        }
    }
    return e;
}
static void step(std::vector<Body>& s, double dt) {
    size_t n = s.size();
    for (size_t i = 0; i < n; i++) {
        Body& a = s[i];
        for (size_t j = i + 1; j < n; j++) {
            Body& b = s[j];
            double dx = a.x - b.x, dy = a.y - b.y, dz = a.z - b.z;
            double d2 = dx * dx + dy * dy + dz * dz, pull = dt / (d2 * std::sqrt(d2));
            double am = a.mass * pull, bm = b.mass * pull;
            a.vx = a.vx - dx * bm; a.vy = a.vy - dy * bm; a.vz = a.vz - dz * bm;
            b.vx = b.vx + dx * am; b.vy = b.vy + dy * am; b.vz = b.vz + dz * am;
        }
    }
    for (Body& a : s) { a.x = a.x + dt * a.vx; a.y = a.y + dt * a.vy; a.z = a.z + dt * a.vz; }
}
int main() {
    std::vector<Body> s = {{0, 0, 0, 0, 0, 0, 40}, {5, -1, 0, 0.5, 2.75, 0, 0.04}, {8, 4, -0.5, -1, 1.75, 0, 0.01}, {13, -15, -0.25, 1, 1, 0, 0.002}, {15, -26, 0.25, 1, 0.5, -0.25, 0.002}};
    printf("%.9f\n", energy(s));
    for (int i = 0; i < 1000000; i++) step(s, 0.01);
    printf("%.9f\n", energy(s));
}
