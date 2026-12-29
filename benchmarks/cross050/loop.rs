fn run() -> i64 {
    let mut s: i64 = 0;
    let mut i: i64 = 0;
    while i < 20000000 {
        s += i % 7;
        i += 1;
    }
    s
}

fn main() {
    println!("{}", run());
}
