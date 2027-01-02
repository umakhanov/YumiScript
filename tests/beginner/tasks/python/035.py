text = "tea\nmilk\nbread"
for number, line in enumerate(text.splitlines(), start=1):
    print(f"{number}. {line}")
