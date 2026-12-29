function run() {
    const text = "Привет, мир! 日本語のテキスト 123 😀 hello Ёё 你好世界 42 🎉 ok";
    const isLetter = /^\p{L}$/u;
    const isDigit = /^\p{Nd}$/u;
    let letters = 0, digits = 0, chars = 0;
    for (let rep = 0; rep < 20000; rep++) {
        for (const c of text) {
            chars += 1;
            if (isLetter.test(c)) { letters += 1; }
            else if (isDigit.test(c)) { digits += 1; }
        }
    }
    console.log(letters + " " + digits + " " + chars);
}
run();
