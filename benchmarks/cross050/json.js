function makeDoc() {
    const parts = [];
    for (let i = 0; i < 30000; i++) {
        parts.push('{"id":' + i + ',"v":' + (i % 1000) + ',"tag":"t' + i + '"}');
    }
    return "[" + parts.join(",") + "]";
}
function run() {
    const doc = makeDoc();
    let total = 0;
    for (let rep = 0; rep < 3; rep++) {
        const items = JSON.parse(doc);
        for (const it of items) { total += it.v; }
    }
    console.log(doc.length + " " + total);
}
run();
