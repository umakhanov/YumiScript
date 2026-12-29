# A calculator: one line "2 + 3", one answer; "quit" ends it.
while (line := input("> ")) != "quit":
    try:
        a, sign, b = line.split()
        a, b = float(a), float(b)
        match sign:
            case "+":
                print(a + b)
            case "-":
                print(a - b)
            case "*":
                print(a * b)
            case "/":
                print(a / b)
            case _:
                print("error: write it like 2 + 3")
    except ZeroDivisionError:
        print("error: division by zero")
    except ValueError:
        print("error: write it like 2 + 3")
