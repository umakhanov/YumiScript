use std::fs;

fn run() {
    let path = "/tmp/cross050_files.dat";
    let mut text = String::new();
    for i in 0..100000 {
        text.push_str(&format!("row {} abcdefghijklmnopqrstuvwxyz0123456789ABCD\n", i));
    }
    fs::write(path, &text).unwrap();
    let back = fs::read_to_string(path).unwrap();
    let lines = back.split('\n').count();
    println!("{} {} {}", back.len(), lines, if back == text { "true" } else { "false" });
}

fn main() {
    run();
}
