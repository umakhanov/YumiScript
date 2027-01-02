numbers = [3, 8, 15, 23, 42, 57]
target = 23
low = 0
high = len(numbers) - 1
while low <= high:
    middle = (low + high) // 2
    if numbers[middle] == target:
        print(middle)
        break
    if numbers[middle] < target:
        low = middle + 1
    else:
        high = middle - 1
