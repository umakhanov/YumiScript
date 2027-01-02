for _ in range(2):
    with open("t67.txt", "a") as file:
        file.write("tea\n")
with open("t67.txt") as file:
    print(file.read(), end="")
