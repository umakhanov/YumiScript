def fact(n):
    f = 1
    for i in range(2, n + 1):
        f *= i
    return f
def run():
    s = ""
    for rep in range(20):
        s = str(fact(1000))
    digit_sum = sum(ord(c) - 48 for c in s)
    print(len(s), digit_sum, s[:5], s[-5:])
run()
