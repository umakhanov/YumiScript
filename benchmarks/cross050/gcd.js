function gcd(a, b) {
    while (b !== 0) {
        const t = a % b;
        a = b;
        b = t;
    }
    return a;
}
function run() {
    let total = 0;
    for (let a = 1; a <= 2000; a++) {
        for (let b = 1; b <= 2000; b++) {
            total += gcd(a, b);
        }
    }
    return total;
}
console.log(String(run()));
