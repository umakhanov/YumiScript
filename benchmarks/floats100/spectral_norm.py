from math import sqrt


def item(i, j):
    return 1 / ((i + j) * (i + j + 1) / 2 + i + 1)


def times(v, turned):
    out = []
    n = len(v)
    for i in range(n):
        s = 0.0
        for j in range(n):
            s += (item(j, i) if turned else item(i, j)) * v[j]
        out.append(s)
    return out


def dot(a, b):
    s = 0.0
    for i in range(len(a)):
        s += a[i] * b[i]
    return s


u, v = [1.0] * 500, []
for k in range(10):
    v = times(times(u, False), True)
    u = times(times(v, False), True)
print("%.9f" % sqrt(dot(u, v) / dot(v, v)))
