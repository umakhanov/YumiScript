fn run() {
    let mut xs: Vec<i64> = Vec::with_capacity(200000);
    let mut x: i64 = 12345;
    for _ in 0..200000 {
        x = (x * 1103515245 + 12345) % 2147483648;
        xs.push(x);
    }
    xs.sort();
    let mut h: i64 = 7;
    for v in &xs {
        h = (h * 31 + v) % 1000000007;
    }
    println!("{} {} {} {}", xs[0], xs[100000], xs[199999], h);
}

fn main() {
    run();
}
