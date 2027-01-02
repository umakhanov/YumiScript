"""The jobs of tasks.yus in Python, the way a person writes them: NAME MILLISECONDS ANSWER"""
import base64, csv, functools, hashlib, io, json, math, os, random, re, sys, time

only = sys.argv[1:]


def text(v):
    "the text that YumiScript's str() gives"
    if v is None: return "null"
    if v is True: return "true"
    if v is False: return "false"
    if isinstance(v, list): return "[" + ", ".join(repr(x) if isinstance(x, str) else text(x) for x in v) + "]"
    return str(v)


def job(name, work):
    if len(only) > 1 and name not in only: return
    start = time.perf_counter()
    for _ in range(int(only[0])): answer = work()
    print(name, f"{(time.perf_counter() - start) * 1000 / int(only[0]):.3f}", hashlib.sha256(text(answer).encode()).hexdigest()[:12], flush=True)


N = 100000
WORDS = "alpha beta gamma delta omega river stone cloud tea table window garden".split()
LINE = "the quick brown fox jumps over the lazy dog and runs away from the river"


def build_plus():
    s = ""
    for i in range(N): s += "x" + str(i % 10)
    return len(s)
def build_join():
    parts = []
    for i in range(N): parts.append("item " + str(i))
    return ",".join(parts)
def build_f():
    n = 0
    for i in range(N):
        w = WORDS[i % 12]
        n += len(f"id={i} name={w} total={i * 3}")
    return n
def format_money():
    n = 0
    for i in range(N): n += len(f"{i * 1.37:.2f} {i:,} {i:06}")
    return n
def split_words():
    n = 0
    for i in range(N // 5): n += len(LINE.split(" "))
    return n
def text_replace():
    n = 0
    for i in range(N): n += len(LINE.replace("river", "ocean"))
    return n
def text_find():
    n = 0
    for i in range(N):
        n += LINE.find("river")
        if "lazy" in LINE: n += 1
    return n
def text_chars():
    n = 0
    for i in range(N // 50):
        for c in LINE:
            if c == "o" or c == "e": n += 1
    return n
def text_index():
    n = 0
    for k in range(N // 50):
        for i in range(len(LINE)):
            if LINE[i] == "o": n += i
    return n
def text_slices():
    n = 0
    for i in range(N):
        k = i % 40
        n += len(LINE[k:k + 7])
    return n
def text_case():
    n = 0
    for i in range(N): n += len(LINE.upper()) + len("  Ann ".strip().lower())
    return n
def text_starts():
    n = 0
    for i in range(N):
        if LINE.startswith("the q"): n += 1
        if LINE.endswith("river"): n += 1
    return n
def text_number():
    n = 0
    for i in range(N): n += int(str(i))
    return n
def text_float():
    n = 0.0
    for i in range(N): n += float(str(i * 0.37))
    return round(n, 3)
def russian():
    n = 0
    for i in range(N // 10):
        s = "Привет, мир! Как дела сегодня? " + str(i)
        n += len(s.upper()) + len(s.split(" ")) + len(s.replace("мир", "друг"))
    return n
def compare_texts():
    xs = []
    for i in range(N // 5): xs.append(WORDS[i % 12] + str(i * 7919 % 10007))
    return sorted(xs)[100]


NUMBERS = [i * 7919 % 100003 for i in range(N)]
PEOPLE = [{"name": WORDS[i % 12] + str(i), "age": i * 7919 % 90, "city": WORDS[i % 7]} for i in range(N // 5)]


def list_add():
    xs = []
    for i in range(N * 5): xs.append(i)
    return len(xs)
def list_map_keep(): return sum([x for x in [x * 2 for x in NUMBERS] if x % 3 == 0])
def list_sort(): return sorted(NUMBERS)[500]
def list_sort_key(): return sorted(PEOPLE, key=lambda p: p["age"])[1000]["name"]
def list_sort_text_key(): return sorted(PEOPLE, key=lambda p: p["name"])[1000]["name"]
def list_in():
    xs = [i * 3 for i in range(1000)]
    n = 0
    for i in range(3000):
        if i in xs: n += 1
    return n
def list_slices():
    n = 0
    for i in range(N): n += len(NUMBERS[i % 100:i % 100 + 20])
    return n
def list_nested():
    g = [[0 for j in range(200)] for i in range(200)]
    for i in range(200):
        for j in range(200): g[i][j] = i * j
    n = 0
    for row in g: n += sum(row)
    return n
def list_insert():
    xs = []
    for i in range(5000): xs.insert(0, i)
    while len(xs) > 0: xs.pop(0)
    return len(xs)
def map_count():
    m = {}
    for i in range(N * 2):
        w = WORDS[i % 12]
        m[w] = m.get(w, 0) + 1
    return m["tea"]
def map_int():
    m = {}
    for i in range(N): m[i * 7919 % 100003] = i
    n = 0
    for i in range(N): n += m.get(i, 0)
    return n
def map_text():
    m = {}
    for i in range(N): m["key" + str(i)] = i
    n = 0
    for i in range(N): n += m["key" + str(i)]
    return n
def map_walk():
    n = 0
    for k in range(20):
        for i, p in enumerate(PEOPLE[:2000]):
            for key, v in p.items():
                if key == "age": n += v
    return n
def map_small():
    n = 0
    for i in range(N):
        p = {"x": i, "y": i + 1, "z": 2}
        n += p["x"] + p["y"]
    return n
def map_remove():
    m = {}
    for i in range(N): m[i] = i
    for i in range(N): m.pop(i)
    return len(m)
def sets():
    a, b = set(NUMBERS[:50000]), set(NUMBERS[25000:75000])
    return [len(a & b), len(a - b)]
def group_by():
    g = {}
    for p in PEOPLE:
        c = p["city"]
        if c not in g: g[c] = []
        g[c].append(p["age"])
    n = 0
    for c, ages in g.items(): n += len(ages)
    return n


class Point:
    def __init__(self, x, y): self.x = x; self.y = y
    def move(self, dx, dy): self.x += dx; self.y += dy
    def size(self): return self.x * self.x + self.y * self.y
class Shape:
    def __init__(self, w): self.w = w
    def area(self): return 0
class Square(Shape):
    def __init__(self, w, h): super().__init__(w); self.h = h
    def area(self): return self.w * self.w
class Circle(Shape):
    def __init__(self, w, h): super().__init__(w); self.h = h
    def area(self): return self.w * 3
def fib(n):
    if n < 2: return n
    return fib(n - 1) + fib(n - 2)
def calls(): return fib(25)
def adder(k): return lambda x: x + k
def closures():
    f = adder(3)
    n = 0
    for i in range(N * 5): n = f(n)
    return n
def objects_new():
    n = 0
    for i in range(N * 2):
        p = Point(i, 1)
        n += p.x
    return n
def methods():
    p = Point(1, 2)
    for i in range(N * 5): p.move(1, 2)
    return p.size()
def virtual_methods():
    all_ = [Square(2, 1), Circle(3, 1), Square(4, 1)]
    n = 0
    for i in range(N):
        for s in all_: n += s.area()
    return n
def whole_numbers():
    n = 0
    for i in range(N * 10): n = (n * 31 + i) % 1000003
    return n
def decimals():
    x = 0.5
    for i in range(N * 10): x = x * 3.7 * (1.0 - x)
    return round(x, 6)
def math_calls():
    x = 0.0
    for i in range(N): x += math.sqrt(i) + math.sin(i) + math.floor(i / 3)
    return round(x, 3)
def divisions():
    n = 0
    for i in range(1, N * 5): n += 1000000 // i + 1000000 % i
    return n
def throws():
    n = 0
    for i in range(N // 5):
        try:
            if i % 2 == 0: raise ValueError("even")
            n += 1
        except ValueError: n += 2
    return n
def random_numbers():
    n = 0
    for i in range(N):
        k = random.randint(1, 6)
        if k >= 1 and k <= 6: n += 1
    return n
def matches():
    n = 0
    for i in range(N * 5):
        match i % 5:
            case 0 | 1: n += 1
            case 2: n += 2
            case _: n += 3
    return n


ROWS = [{"id": i, "name": WORDS[i % 12] + str(i), "price": i * 0.37, "ok": i % 2 == 0, "tags": ["a", "b"], "note": None} for i in range(5000)]
dumps = functools.partial(json.dumps, ensure_ascii=False, separators=(",", ":"))
ROWS_TEXT = dumps(ROWS)
SMALL = {"id": 7, "name": "Ann", "price": 12.5, "ok": True, "tags": ["a", "b"]}
TABLE = "id,name,price\n" + "\n".join(f"{i},{WORDS[i % 12]},{i * 3}" for i in range(20000)) + "\n"
LOG = "\n".join(f"2026-12-{i % 28 + 1:02} GET /page/{i} {200 + i % 3} {i * 17 % 5000}ms" for i in range(5000))
PATH = f"/tmp/py_speed_{os.getpid()}.txt"


def json_read(): return len(json.loads(ROWS_TEXT))
def json_write(): return len(json.dumps(ROWS))
def json_small():
    n = 0
    for i in range(N // 5): n += json.loads(json.dumps(SMALL))["id"]
    return n
def csv_read(): return len(list(csv.reader(io.StringIO(TABLE))))
def csv_records():
    n = 0
    for r in csv.DictReader(io.StringIO(TABLE)): n += int(r["price"])
    return n
def csv_write():
    out = io.StringIO()
    csv.writer(out).writerows(csv.reader(io.StringIO(TABLE)))
    return len(out.getvalue())
def regex_all(): return len(re.findall(r"\d+ms", LOG))
def regex_groups():
    n = 0
    for line in LOG.splitlines(): n += int(re.findall(r"(\S+) GET /page/(\d+) (\d+)", line)[0][1])
    return n
def regex_replace(): return len(re.sub(r"/page/(\d+)", "/p", LOG))
def regex_email():
    n = 0
    for i in range(N // 10):
        if re.fullmatch(r"[\w.]+@[\w.]+\.\w+", "ann.lee" + str(i) + "@mail.example.com"): n += 1
    return n
def files_lines():
    with open(PATH, "w") as f: f.write(TABLE)
    n = 0
    with open(PATH) as f:
        for line in f: n += len(line.rstrip("\n"))
    os.remove(PATH)
    return n
def files_small():
    n = 0
    for i in range(500):
        with open(PATH, "w") as f: f.write("hello " + str(i))
        with open(PATH) as f: n += len(f.read())
    os.remove(PATH)
    return n
def hashes():
    n = 0
    for i in range(N // 10): n += len(hashlib.sha256(("text " + str(i)).encode()).hexdigest())
    return n
def base64_text():
    b = LOG.encode()
    return len(base64.b64encode(b).decode()) + len(base64.b64decode(base64.b64encode(b)))
def bytes_walk():
    n = 0
    for x in LOG.encode(): n += x
    return n
def bytes_file():
    with open(PATH, "wb") as f: f.write(TABLE.encode())
    with open(PATH, "rb") as f: c = f.read()
    os.remove(PATH)
    return len(c)


for line in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tasks.yus")):
    if line.startswith("job("):
        name = line.split('"')[1]
        job(name, globals()[name])
