numbers = [0, 1]
while len(numbers) < 10:
    numbers.append(numbers[-1] + numbers[-2])
print(*numbers)
