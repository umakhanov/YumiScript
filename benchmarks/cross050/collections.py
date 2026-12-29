def run():
    lb = []
    for i in range(1000000):
        lb.append(i % 1000)
    s1 = 0
    i = 0
    while i < len(lb):
        s1 += lb[i]
        i += 1
    s2 = 0
    for k in range(500000):
        s2 += lb.pop()
    print(s1, s2, len(lb))
run()
