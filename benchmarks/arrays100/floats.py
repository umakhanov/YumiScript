def run(n, rounds):
    xs = []; ys = []
    i = 0
    while i < n:
        xs.append(i * 0.5); ys.append(1.0 / (i + 1)); i += 1
    s = 0.0; r = 0
    while r < rounds:
        i = 0
        while i < n:
            s = s + xs[i] * ys[i]
            xs[i] = xs[i] * 0.99 + 0.25
            i += 1
        r += 1
    print(int(s * 1000))
run(100000, 100)
