def run():
    n = 3000
    flags = [True] * (n + 1)
    i = 2
    while i * i <= n:
        if flags[i]:
            j = i * i
            while j <= n:
                flags[j] = False
                j += i
        i += 1
    count = 0
    m = 2
    while m <= n:
        if flags[m]:
            count += 1
        m += 1
    return count
print(run())
