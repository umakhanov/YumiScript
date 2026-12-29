function run() {
    const lb = [];
    for (let i = 0; i < 1000000; i++) { lb.push(i % 1000); }
    let s1 = 0;
    let i = 0;
    while (i < lb.length) { s1 += lb[i]; i += 1; }
    let s2 = 0;
    for (let k = 0; k < 500000; k++) { s2 += lb.pop(); }
    console.log(s1 + " " + s2 + " " + lb.length);
}
run();
