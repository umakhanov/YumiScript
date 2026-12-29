// No big-integer type in Rust's std and no external crates: a hand-written base-10^9 limb vector (multiply by a small int).
fn fact(n: u64) -> Vec<u32> {
    let mut limbs: Vec<u32> = vec![1];
    for i in 2..=n {
        let mut carry: u64 = 0;
        for l in limbs.iter_mut() {
            let v = (*l as u64) * i + carry;
            *l = (v % 1_000_000_000) as u32;
            carry = v / 1_000_000_000;
        }
        while carry > 0 {
            limbs.push((carry % 1_000_000_000) as u32);
            carry /= 1_000_000_000;
        }
    }
    limbs
}

fn to_string(limbs: &[u32]) -> String {
    let mut s = format!("{}", limbs[limbs.len() - 1]);
    for l in limbs[..limbs.len() - 1].iter().rev() {
        s.push_str(&format!("{:09}", l));
    }
    s
}

fn run() {
    let mut s = String::new();
    for _ in 0..20 {
        s = to_string(&fact(1000));
    }
    let digit_sum: u32 = s.bytes().map(|b| (b - 48) as u32).sum();
    println!("{} {} {} {}", s.len(), digit_sum, &s[..5], &s[s.len() - 5..]);
}

fn main() {
    run();
}
