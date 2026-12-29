def run():
    m = {}
    for i in range(200000):
        m[str(i)] = i * 3
    total = 0
    for i in range(200000):
        total += m[str(i)]
    print(total, len(m))
run()
