def make(n, k): return [[(i * k + j) % 10 + 0.5 for j in range(n)] for i in range(n)]
def times(a, b, n):
    c = []
    for i in range(n):
        row = []
        for j in range(n):
            s = 0.0
            for k in range(n): s = s + a[i][k] * b[k][j]
            row.append(s)
        c.append(row)
    return c
n = 200
c = times(make(n, 3), make(n, 7), n)
print(int(c[3][5] * 1000), int(c[n - 1][n - 1] * 1000))
