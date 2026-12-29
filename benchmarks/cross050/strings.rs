fn build() -> String {
    let mut s = String::new();
    for i in 0..200000u32 {
        s.push((97 + (i % 26)) as u8 as char);
    }
    s
}

fn checksum(s: &str) -> i64 {
    let mut h: i64 = 7;
    for b in s.bytes() {
        h = (h * 31 + b as i64) % 1000000007;
    }
    h
}

fn run() {
    let mut total: i64 = 0;
    let mut n = 0;
    for _ in 0..5 {
        let mut s = build();
        s = s.replace("abc", "X");
        s = s.replace("mno", "__");
        total = (total + checksum(&s)) % 1000000007;
        n = s.len();
    }
    println!("{} {}", n, total);
}

fn main() {
    run();
}
