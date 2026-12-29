class P:
    def __init__(self, x, y, n=0):
        self.x = x
        self.y = y
        self.n = n

    def move(self, dx, dy):
        self.x = self.x + dx
        self.y = self.y + dy
        self.n = self.n + 1

    def dot(self, a, b):
        return self.x * a + self.y * b


def run(n):
    p = P(0.0, 1.0)
    q = [p]
    s = 0.0
    for i in range(n):
        p.move(0.5, 1.5)
        s = s + q[0].dot(0.25, 0.125)
    print(s, p.x, p.y, p.n)


run(10000000)
