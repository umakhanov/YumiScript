def run():
    path = "/tmp/cross050_files.dat"
    parts = []
    for i in range(100000):
        parts.append("row " + str(i) + " abcdefghijklmnopqrstuvwxyz0123456789ABCD\n")
    text = "".join(parts)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    with open(path, "r", encoding="utf-8", newline="") as f:
        back = f.read()
    lines = back.split("\n")
    print(len(back), len(lines), "true" if back == text else "false")
run()
