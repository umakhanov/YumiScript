"""One desktop run inside a private mount namespace (started by test_ui.py):  desktop_case.py ROOT PROGRAM CASE OUT.png
ROOT: unpacked packages (WebKitGTK 4.1, xdotool) laid over /usr for this process only, or "-" when they are installed.  Prints one JSON line."""
import ctypes, json, os, struct, subprocess, sys, tempfile, time, zlib
root, program, case, picture = sys.argv[1:5]
if root != "-":
    subprocess.run(["mount", "-t", "overlay", "overlay", "-o", f"lowerdir={root}/usr:/usr", "/usr"], check=True)
if os.path.isdir("/dev/dri"):
    subprocess.run(["mount", "-t", "tmpfs", "none", "/dev/dri"], check=True)   # software drawing only: the virtual card of a server can block a reader for ever
os.environ.pop("LD_LIBRARY_PATH", None)
work = tempfile.mkdtemp()
display = f":{200 + os.getpid() % 700}"
os.environ.update(DISPLAY=display, HOME=work, XDG_RUNTIME_DIR=work, LIBGL_ALWAYS_SOFTWARE="1", GDK_BACKEND="x11", NO_AT_BRIDGE="1")
server = subprocess.Popen(["Xvfb", display, "-screen", "0", "1000x760x24", "-fbdir", work], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
result = {}


def screen():
    data = open(f"{work}/Xvfb_screen0", "rb").read()
    head = struct.unpack(">25I", data[:100])
    width, height, line, start = head[4], head[5], head[12], head[0] + 12 * head[19]
    return width, height, [data[start + y * line:start + y * line + 4 * width] for y in range(height)]


def color(pixel):
    return screen()[2][pixel[1]][4 * pixel[0]:4 * pixel[0] + 3][::-1].hex()


def count(wanted):
    return sum(row[i:i + 3] == wanted for row in screen()[2] for i in range(0, len(row), 4))


def save(file):
    width, height, rows = screen()
    raw = b"".join(b"\0" + b"".join(r[i:i + 3][::-1] for i in range(0, len(r), 4)) for r in rows)
    chunk = lambda name, body: struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))
    with open(file, "wb") as out:
        out.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def tool(*words):
    return subprocess.run(["xdotool", *map(str, words)], capture_output=True, text=True).stdout.split()


def close(window):
    """what the window's own close button does: WM_DELETE_WINDOW"""
    x = ctypes.CDLL("libX11.so.6")
    x.XOpenDisplay.restype = ctypes.c_void_p
    x.XInternAtom.restype = ctypes.c_ulong
    d = ctypes.c_void_p(x.XOpenDisplay(None))
    event = (ctypes.c_long * 24)()
    ctypes.cast(event, ctypes.POINTER(ctypes.c_int))[0] = 33
    event[4], event[5] = window, x.XInternAtom(d, b"WM_PROTOCOLS", 0)
    ctypes.cast(ctypes.addressof(event) + 48, ctypes.POINTER(ctypes.c_int))[0] = 32
    event[7] = x.XInternAtom(d, b"WM_DELETE_WINDOW", 0)
    x.XSendEvent(d, ctypes.c_ulong(window), 0, 0, ctypes.byref(event))
    x.XSync(d, 0)


try:
    time.sleep(1)
    began = time.time()
    app = subprocess.Popen([program], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    title = {"notes": "Notes", "cube": "Cube", "moving": "Moving"}[case]
    windows = []
    while not windows and time.time() - began < 40:
        time.sleep(0.1)
        windows = tool("search", "--onlyvisible", "--name", f"^{title}$")
    result["window"] = bool(windows)
    result["window_ms"] = round(1000 * (time.time() - began))
    if case == "notes":
        while color((500, 150)) != "0f7b6c" and time.time() - began < 40:
            time.sleep(0.05)
        result["drawn_ms"] = round(1000 * (time.time() - began))
        before = screen()[2]
        tool("mousemove", 500, 150, "click", 1)
        time.sleep(0.6)
        result["count_changed"] = [r[1120:1900] for r in before[95:118]] != [r[1120:1900] for r in screen()[2][95:118]]
        line = [r[1080:2840] for r in screen()[2][400:425]]
        tool("mousemove", 500, 268, "click", 1)
        time.sleep(0.3)
        tool("type", "Bread")
        tool("key", "Return")
        time.sleep(1)
        result["list_grew"] = line != [r[1080:2840] for r in screen()[2][400:425]]
    elif case == "moving":
        green, red = bytes.fromhex("88ff00"), bytes.fromhex("6600ff")      # the memory of the screen has blue first
        where = lambda rows: next((row.index(green) // 4 for row in rows[60:200] if green in row), None)
        while where(screen()[2]) is None and time.time() - began < 40:
            time.sleep(0.05)
        result["drawn_ms"] = round(1000 * (time.time() - began))
        time.sleep(1.5)
        places = []
        for _ in range(12):
            places.append(where(screen()[2]))
            time.sleep(0.15)
        result["places"] = len(set(places))
        rows = screen()[2]
        result["silk_colors"] = len({row[i:i + 3] for row in rows[200:300] for i in range(0, len(row), 4)})
        time.sleep(0.7)
        result["film_moves"] = [r[80:1300] for r in rows[340:480]] != [r[80:1300] for r in screen()[2][340:480]]
        result["before"] = count(red)
        save(picture.replace(".png", "-top.png"))
        tool("mousemove", 700, 400)
        for _ in range(40):
            tool("click", 5)
            time.sleep(0.05)
        time.sleep(1.5)
        result["after"] = count(red)
    else:
        # the window is there before its first picture: wait for the picture, then for the next one (the cube turns by itself, the key moves it)
        colors = lambda rows: len({row[i:i + 3] for row in rows[100:470] for i in range(0, len(row), 4)})
        while colors(screen()[2]) <= 6 and time.time() - began < 40:
            time.sleep(0.05)
        result["drawn_ms"] = round(1000 * (time.time() - began))
        first = screen()[2]
        result["lit_colors"] = colors(first)
        tool("keydown", "Up")
        time.sleep(1)
        while first[100:470] == screen()[2][100:470] and time.time() - began < 40:
            time.sleep(0.05)
        tool("keyup", "Up")
        result["moved"] = first[100:470] != screen()[2][100:470]
    save(picture)
    children = subprocess.run(["ps", "-eo", "pid,ppid,rss"], capture_output=True, text=True).stdout.split("\n")[1:]
    table = [tuple(map(int, c.split())) for c in children if c.strip()]
    family = {app.pid}
    for _ in range(4):
        family |= {pid for pid, parent, _ in table if parent in family}
    result["rss_kib"] = {"program": sum(r for p, _, r in table if p == app.pid), "all": sum(r for p, _, r in table if p in family)}
    if windows:
        close(int(windows[0]))
    try:
        result["exit"] = app.wait(15)
    except subprocess.TimeoutExpired:
        result["exit"] = "still running"
        app.kill()
    result["output"] = app.stdout.read()[-400:]
finally:
    server.terminate()
    server.wait()
print(json.dumps(result))
