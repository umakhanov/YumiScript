function build() {
    let s = "";
    for (let i = 0; i < 200000; i++) { s += String.fromCharCode(97 + i % 26); }
    return s;
}
function checksum(s) {
    let h = 7;
    for (let i = 0; i < s.length; i++) { h = (h * 31 + s.charCodeAt(i)) % 1000000007; }
    return h;
}
function run() {
    let total = 0;
    let n = 0;
    for (let rep = 0; rep < 5; rep++) {
        let s = build();
        s = s.replaceAll("abc", "X");
        s = s.replaceAll("mno", "__");
        total = (total + checksum(s)) % 1000000007;
        n = s.length;
    }
    console.log(n + " " + total);
}
run();
