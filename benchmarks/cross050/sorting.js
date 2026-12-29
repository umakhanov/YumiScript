function run() {
    const xs = new Array(200000);
    let x = 12345;
    for (let i = 0; i < 200000; i++) {
        // x * 1103515245 exceeds 2^53 (doubles): split the multiplier 1103515245 = 16838 * 65536 + 20077, same value mod 2^31
        x = (((x * 16838) % 2147483648) * 65536 + x * 20077 + 12345) % 2147483648;
        xs[i] = x;
    }
    xs.sort((a, b) => a - b);
    let h = 7;
    for (let i = 0; i < xs.length; i++) { h = (h * 31 + xs[i]) % 1000000007; }
    console.log(xs[0] + " " + xs[100000] + " " + xs[199999] + " " + h);
}
run();
