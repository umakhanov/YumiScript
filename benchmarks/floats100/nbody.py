from math import sqrt


class Body:
    __slots__ = ("x", "y", "z", "vx", "vy", "vz", "mass")

    def __init__(self, x, y, z, vx, vy, vz, mass):
        self.x, self.y, self.z, self.vx, self.vy, self.vz, self.mass = map(float, (x, y, z, vx, vy, vz, mass))


def energy(bodies):
    e = 0.0
    for i, a in enumerate(bodies):
        e += 0.5 * a.mass * (a.vx * a.vx + a.vy * a.vy + a.vz * a.vz)
        for b in bodies[i + 1:]:
            dx, dy, dz = a.x - b.x, a.y - b.y, a.z - b.z
            e -= a.mass * b.mass / sqrt(dx * dx + dy * dy + dz * dz)
    return e


def step(bodies, dt):
    n = len(bodies)
    for i in range(n):
        a = bodies[i]
        for j in range(i + 1, n):
            b = bodies[j]
            dx = a.x - b.x
            dy = a.y - b.y
            dz = a.z - b.z
            d2 = dx * dx + dy * dy + dz * dz
            pull = dt / (d2 * sqrt(d2))
            am = a.mass * pull
            bm = b.mass * pull
            a.vx = a.vx - dx * bm
            a.vy = a.vy - dy * bm
            a.vz = a.vz - dz * bm
            b.vx = b.vx + dx * am
            b.vy = b.vy + dy * am
            b.vz = b.vz + dz * am
    for a in bodies:
        a.x = a.x + dt * a.vx
        a.y = a.y + dt * a.vy
        a.z = a.z + dt * a.vz


bodies = [Body(0, 0, 0, 0, 0, 0, 40), Body(5, -1, 0, 0.5, 2.75, 0, 0.04), Body(8, 4, -0.5, -1, 1.75, 0, 0.01), Body(13, -15, -0.25, 1, 1, 0, 0.002), Body(15, -26, 0.25, 1, 0.5, -0.25, 0.002)]
print("%.9f" % energy(bodies))
for i in range(1000000):
    step(bodies, 0.01)
print("%.9f" % energy(bodies))
