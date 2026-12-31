rows = [[1, 2], [3], [4, 5]]
flat = [number for row in rows for number in row]
print(*flat)
