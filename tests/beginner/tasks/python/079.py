from random import randint

if all(1 <= randint(1, 6) <= 6 for _ in range(100)):
    print("ok")
