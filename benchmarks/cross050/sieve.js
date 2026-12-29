function run() {
    const n = 3000;
    const flags = new Array(n + 1).fill(true);
    let i = 2;
    while (i * i <= n) {
        if (flags[i]) {
            let j = i * i;
            while (j <= n) {
                flags[j] = false;
                j += i;
            }
        }
        i += 1;
    }
    let count = 0;
    let m = 2;
    while (m <= n) {
        if (flags[m]) { count += 1; }
        m += 1;
    }
    return count;
}
console.log(String(run()));
