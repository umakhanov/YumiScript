def run():
    text = "Привет, мир! 日本語のテキスト 123 😀 hello Ёё 你好世界 42 🎉 ok"
    letters = 0
    digits = 0
    chars = 0
    for rep in range(20000):
        for c in text:
            chars += 1
            if c.isalpha():
                letters += 1
            elif c.isdigit():
                digits += 1
    print(letters, digits, chars)
run()
