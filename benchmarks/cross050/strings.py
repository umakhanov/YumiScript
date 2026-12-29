def build():
    s = ""
    for i in range(200000):
        s += chr(97 + i % 26)
    return s
def checksum(s):
    h = 7
    for c in s:
        h = (h * 31 + ord(c)) % 1000000007
    return h
def run():
    total = 0
    n = 0
    for rep in range(5):
        s = build()
        s = s.replace("abc", "X")
        s = s.replace("mno", "__")
        total = (total + checksum(s)) % 1000000007
        n = len(s)
    print(n, total)
run()
