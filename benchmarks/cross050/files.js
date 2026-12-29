const fs = require("fs");
function run() {
    const path = "/tmp/cross050_files.dat";
    const parts = [];
    for (let i = 0; i < 100000; i++) {
        parts.push("row " + i + " abcdefghijklmnopqrstuvwxyz0123456789ABCD\n");
    }
    const text = parts.join("");
    fs.writeFileSync(path, text, "utf8");
    const back = fs.readFileSync(path, "utf8");
    const lines = back.split("\n");
    console.log(Buffer.byteLength(back) + " " + lines.length + " " + (back === text ? "true" : "false"));
}
run();
