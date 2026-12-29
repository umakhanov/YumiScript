s = 0.0
x = 1.0
i = 0
while i < 3000000:
    x = x * 1.0000001 + 0.000001
    s = s + x / 3.0
    i += 1
print(int(s))
