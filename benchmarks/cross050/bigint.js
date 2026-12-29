function fact(n) {
    let f = 1n;
    for (let i = 2n; i <= BigInt(n); i++) { f *= i; }
    return f;
}
function run() {
    let s = "";
    for (let rep = 0; rep < 20; rep++) { s = fact(1000).toString(); }
    let digitSum = 0;
    for (let i = 0; i < s.length; i++) { digitSum += s.charCodeAt(i) - 48; }
    console.log(s.length + " " + digitSum + " " + s.slice(0, 5) + " " + s.slice(-5));
}
run();
