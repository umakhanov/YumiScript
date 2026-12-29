def gcd(a, b):
    while b != 0:
        a, b = b, a % b
    return a
def run():
    total = 0
    for a in range(1, 2001):
        for b in range(1, 2001):
            total += gcd(a, b)
    return total
print(run())
