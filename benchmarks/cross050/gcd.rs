fn gcd(mut a: i64, mut b: i64) -> i64 {
    while b != 0 {
        let t = a % b;
        a = b;
        b = t;
    }
    a
}

fn run() -> i64 {
    let mut total: i64 = 0;
    for a in 1..=2000i64 {
        for b in 1..=2000i64 {
            total += gcd(a, b);
        }
    }
    total
}

fn main() {
    println!("{}", run());
}
