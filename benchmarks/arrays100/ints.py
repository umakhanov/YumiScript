def run(n, rounds):
    xs = []; i = 0
    while i < n: xs.append(i % 1000); i += 1
    s = 0; r = 0
    while r < rounds:
        i = 1
        while i < n:
            xs[i] = (xs[i] + xs[i - 1] + r) % 1000
            i += 1
        for x in xs: s += x
        r += 1
    print(s)
run(100000, 100)
