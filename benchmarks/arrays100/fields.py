class Body:
    def __init__(self, x, y, vx, vy, m): self.x=x; self.y=y; self.vx=vx; self.vy=vy; self.m=m
def run(n):
    a = Body(0.0, 0.0, 0.0, 0.1, 1.0); b = Body(1.0, 0.0, 0.0, -0.1, 0.5)
    i = 0
    while i < n:
        dx = b.x - a.x; dy = b.y - a.y
        d = dx * dx + dy * dy + 0.01
        k = 0.0001 / d
        a.vx = a.vx + dx * k * b.m
        a.vy = a.vy + dy * k * b.m
        b.vx = b.vx - dx * k * a.m
        b.vy = b.vy - dy * k * a.m
        a.x = a.x + a.vx * 0.001
        a.y = a.y + a.vy * 0.001
        b.x = b.x + b.vx * 0.001
        b.y = b.y + b.vy * 0.001
        i += 1
    print(int(a.x * 1000000), int(b.y * 1000000))
run(1000000)
