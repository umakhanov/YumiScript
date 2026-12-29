function run() {
    let x = 1.0;
    let acc = 0.0;
    for (let i = 0; i < 2000000; i++) {
        x = x * 1.0000001 + 0.5 / (i + 1);
        acc = acc + x * 0.000001;
    }
    console.log(String(Math.trunc(x * 1000000)) + " " + String(Math.trunc(acc * 1000000)));
}
run();
