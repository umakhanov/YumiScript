function run() {
    let s = 0;
    let i = 0;
    while (i < 20000000) {
        s += i % 7;
        i += 1;
    }
    return s;
}
console.log(String(run()));
