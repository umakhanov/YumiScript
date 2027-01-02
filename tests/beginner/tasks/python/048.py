from itertools import batched

for piece in batched(range(1, 8), 3):
    print(*piece)
