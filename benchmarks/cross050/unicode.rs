// char::is_alphabetic (Alphabetic property) and char::is_numeric (Nd, Nl, No): identical to the other languages' L / Nd classes on this text.
fn run() {
    let text = "Привет, мир! 日本語のテキスト 123 😀 hello Ёё 你好世界 42 🎉 ok";
    let mut letters = 0;
    let mut digits = 0;
    let mut chars = 0;
    for _ in 0..20000 {
        for c in text.chars() {
            chars += 1;
            if c.is_alphabetic() {
                letters += 1;
            } else if c.is_numeric() {
                digits += 1;
            }
        }
    }
    println!("{} {} {}", letters, digits, chars);
}

fn main() {
    run();
}
