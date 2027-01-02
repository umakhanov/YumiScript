def divide(a, b):
    if b == 0:
        raise ValueError("no division by zero")
    return a / b


try:
    print(divide(1, 0))
except ValueError as error:
    print(error)
