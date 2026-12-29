const fs = require("node:fs");
const start = performance.now();
let total = 0;
for (const n of JSON.parse(fs.readFileSync("values.json", "utf8"))) total += n;
console.log(total, (performance.now() - start) / 1000);
