def repeat(times, f):
    for _ in range(times):
        f()


def tick():
    print("tick")


repeat(3, tick)
