fn run() {
    let mut lb: Vec<i64> = Vec::new();
    for i in 0..1000000i64 {
        lb.push(i % 1000);
    }
    let mut s1: i64 = 0;
    let mut i = 0;
    while i < lb.len() {
        s1 += lb[i];
        i += 1;
    }
    let mut s2: i64 = 0;
    for _ in 0..500000 {
        s2 += lb.pop().unwrap();
    }
    println!("{} {} {}", s1, s2, lb.len());
}

fn main() {
    run();
}
