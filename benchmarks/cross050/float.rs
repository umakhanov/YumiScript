fn run() {
    let mut x: f64 = 1.0;
    let mut acc: f64 = 0.0;
    for i in 0..2000000i64 {
        x = x * 1.0000001 + 0.5 / ((i + 1) as f64);
        acc = acc + x * 0.000001;
    }
    println!("{} {}", (x * 1000000.0) as i64, (acc * 1000000.0) as i64);
}

fn main() {
    run();
}
