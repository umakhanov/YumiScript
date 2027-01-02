number = 97
is_prime = all(number % d for d in range(2, number))
print("yes" if is_prime else "no")
