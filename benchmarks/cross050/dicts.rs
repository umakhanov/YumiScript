use std::collections::HashMap;

fn run() {
    let mut m: HashMap<String, i64> = HashMap::new();
    for i in 0..200000i64 {
        m.insert(i.to_string(), i * 3);
    }
    let mut total: i64 = 0;
    for i in 0..200000i64 {
        total += m[&i.to_string()];
    }
    println!("{} {}", total, m.len());
}

fn main() {
    run();
}
