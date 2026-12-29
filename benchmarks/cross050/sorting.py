def run():
    xs = []
    x = 12345
    for i in range(200000):
        x = (x * 1103515245 + 12345) % 2147483648
        xs.append(x)
    xs = sorted(xs)
    h = 7
    for v in xs:
        h = (h * 31 + v) % 1000000007
    print(xs[0], xs[100000], xs[199999], h)
run()
