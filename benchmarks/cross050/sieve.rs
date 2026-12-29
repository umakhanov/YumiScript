fn run() -> usize {
    let n = 3000usize;
    let mut flags = vec![true; n + 1];
    let mut i = 2;
    while i * i <= n {
        if flags[i] {
            let mut j = i * i;
            while j <= n {
                flags[j] = false;
                j += i;
            }
        }
        i += 1;
    }
    let mut count = 0;
    let mut m = 2;
    while m <= n {
        if flags[m] {
            count += 1;
        }
        m += 1;
    }
    count
}

fn main() {
    println!("{}", run());
}
