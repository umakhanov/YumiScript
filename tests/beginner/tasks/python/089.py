def make_counter():
    number = 0
    while True:
        number += 1
        yield number


counter = make_counter()
print(next(counter))
print(next(counter))
print(next(counter))
