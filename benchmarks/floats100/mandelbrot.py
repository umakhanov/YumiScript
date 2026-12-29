def steps(cx, cy, most):
    x = y = 0.0
    for i in range(most):
        xx = x * x
        yy = y * y
        if xx + yy > 4:
            return i
        y = 2 * x * y + cy
        x = xx - yy + cx
    return most


size = 600
inside = total = 0
for row in range(size):
    for column in range(size):
        n = steps(3 * column / size - 2, 2 * row / size - 1, 100)
        total += n
        if n == 100:
            inside += 1
print(inside, total)
