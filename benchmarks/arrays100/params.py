def f(x, y): return x * x * 0.5 + y / (x + 1.5)
def run(n):
    s = 0.0; i = 0
    while i < n:
        s = s + f(i * 0.001, s) * 0.0001; i += 1
    print(int(s))
run(5000000)
