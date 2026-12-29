def run():
    x = 1.0
    acc = 0.0
    for i in range(2000000):
        x = x * 1.0000001 + 0.5 / float(i + 1)
        acc = acc + x * 0.000001
    print(int(x * 1000000), int(acc * 1000000))
run()
