function run() {
    const m = new Map();
    for (let i = 0; i < 200000; i++) { m.set(String(i), i * 3); }
    let total = 0;
    for (let i = 0; i < 200000; i++) { total += m.get(String(i)); }
    console.log(total + " " + m.size);
}
run();
