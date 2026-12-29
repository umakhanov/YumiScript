// Host side of a YumiScript WebAssembly module (selfhost/native/targets/wasm/codegen_wasm.yus).  One file for node and for browsers; no dependencies.
//
//   const r = await YumiScriptHost.run(bytes, { args: ["prog", "x"], env: {}, stdin: Uint8Array|string, stdout: (u8) => {}, stderr: (u8) => {}, entropy: fn });
//   r.code      the exit status (0 when main returns)
//
// The module imports yumiscript.sys(nr, a0..a5) -> i64 (Linux x86-64 numbering; the runtime of the YumiScript compiler is written with them) and yumiscript.trap(kind).
// What the host implements (docs/PLATFORMS.md section 6.3): read(0) from `stdin`, write(1|2) to the callbacks, close(0..2), mmap / munmap (anonymous only, over memory.grow, with
// a free list so that released regions are reused), mremap (new region + copy), brk (refused), exit / exit_group, clock_gettime, gettimeofday, time, nanosleep,
// getpid, getrandom, rt_sigaction / rt_sigprocmask (accepted, no signals exist), ioctl (ENOTTY).  Every other number answers -ENOSYS (-38): files, sockets,
// processes and threads do not exist for a module in a browser or in a bare engine.
"use strict";
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.YumiScriptHost = factory();
})(typeof self !== "undefined" ? self : this, function () {
  const PAGE = 65536;
  const ENOSYS = -38n, EBADF = -9n, ENOMEM = -12n, EINVAL = -22n, ENOTTY = -25n, ENODEV = -19n;
  class Exit { constructor(code) { this.code = code; } }

  function encode(text) { return new TextEncoder().encode(text); }

  // exceptions of WebAssembly (Chrome and Edge 95, Safari 15.2, Firefox 100): the smallest module with a section of tags.  An older browser refuses every program of
  // YumiScript with "unexpected section <Exception>", which helps nobody
  const NEEDS = new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0, 1, 4, 1, 96, 0, 0, 13, 3, 1, 0, 0]);
  const modern = () => typeof WebAssembly === "object" && WebAssembly.validate(NEEDS);
  function too_old() {
    const agent = typeof navigator === "object" && navigator.userAgent || "";
    let ru = "Обновите браузер и откройте страницу снова.", en = "Update the browser and open the page again.";
    if (/Android/.test(agent)) {
      ru = "Что сделать: откройте Google Play, обновите «Android System WebView» и «Chrome», потом откройте программу снова.";
      en = "What to do: open Google Play, update \"Android System WebView\" and \"Chrome\", then open the program again.";
    } else if (/iPhone|iPad/.test(agent)) {
      ru = "Что сделать: Настройки, Основные, Обновление ПО. Потом откройте страницу снова.";
      en = "What to do: Settings, General, Software Update. Then open the page again.";
    }
    return "Браузер слишком старый для этой программы.\nНужен Chrome или Edge 95, Safari 15.2 (iOS 15.2), Firefox 100 или новее.\n" + ru +
      "\n\nThis browser is too old for this program.\nIt needs Chrome or Edge 95, Safari 15.2 (iOS 15.2), Firefox 100 or newer.\n" + en;
  }

  async function run(bytes, options) {
    if (!modern()) throw new Error(too_old());
    options = options || {};
    const args = options.args || ["program"];
    const env = options.env || {};
    const sinkOut = options.stdout || (() => {});
    const sinkErr = options.stderr || (() => {});
    let stdin = options.stdin == null ? new Uint8Array(0) : (typeof options.stdin === "string" ? encode(options.stdin) : options.stdin);
    let stdin_at = 0;
    let memory = null;
    let free = [];            // released regions [address, bytes], sorted, coalesced
    const view = () => new DataView(memory.buffer);
    let cached = null, cachedBuffer = null;
    const u8 = () => { if (cachedBuffer !== memory.buffer) { cachedBuffer = memory.buffer; cached = new Uint8Array(cachedBuffer); } return cached; };

    const entropy = options.entropy || ((buf) => {
      if (typeof crypto !== "undefined" && crypto.getRandomValues) { for (let i = 0; i < buf.length; i += 65536) crypto.getRandomValues(buf.subarray(i, Math.min(buf.length, i + 65536))); }
      else for (let i = 0; i < buf.length; i++) buf[i] = Math.floor(Math.random() * 256);
    });
    const now_ms = () => (options.now ? options.now() : Date.now());
    const mono_ms = () => (typeof performance !== "undefined" ? performance.now() : Date.now());

    // memory.grow detaches the old ArrayBuffer (costly for the engine), so the memory grows in steps of at least GROW_STEP pages and the surplus goes to the free list
    const GROW_STEP = 256;    // 16 MiB
    function insertFree(at, size) {
      let lo = 0, hi = free.length;
      while (lo < hi) { const mid = (lo + hi) >> 1; if (free[mid][0] < at) lo = mid + 1; else hi = mid; }
      const prev = free[lo - 1], next = free[lo];
      if (prev && prev[0] + prev[1] === at) {
        prev[1] += size;
        if (next && prev[0] + prev[1] === next[0]) { prev[1] += next[1]; free.splice(lo, 1); }
      } else if (next && at + size === next[0]) {
        next[0] = at; next[1] += size;
      } else free.splice(lo, 0, [at, size]);
    }
    function take(bytes_) {
      for (let i = 0; i < free.length; i++) {
        const [at, size] = free[i];
        if (size >= bytes_) {
          if (size === bytes_) free.splice(i, 1); else free[i] = [at + bytes_, size - bytes_];
          return at;
        }
      }
      return -1;
    }
    function map(len) {
      const bytes_ = Math.ceil(len / PAGE) * PAGE;
      if (bytes_ === 0) return -1;
      let at = take(bytes_);
      if (at < 0) {
        const pages = Math.max(bytes_ / PAGE, GROW_STEP);
        const start = memory.buffer.byteLength;
        try { memory.grow(pages); } catch (e) {
          try { memory.grow(bytes_ / PAGE); } catch (e2) { return -1; }
          return start;           // fresh pages are zero
        }
        if (pages * PAGE > bytes_) insertFree(start + bytes_, pages * PAGE - bytes_);
        return start;             // fresh pages are zero, and so is the surplus in the free list
      }
      u8().fill(0, at, at + bytes_);
      return at;
    }
    function unmap(at, len) {
      const bytes_ = Math.ceil(len / PAGE) * PAGE;
      if (at % PAGE !== 0 || bytes_ === 0) return;
      insertFree(at, bytes_);
    }

    const sys = (nr, a0, a1, a2, a3, a4, a5) => {
      switch (Number(nr)) {
        case 0: {   // read(fd, buf, n)
          if (a0 !== 0n) return EBADF;
          const n = Math.min(Number(a2), stdin.length - stdin_at);
          if (n > 0) u8().set(stdin.subarray(stdin_at, stdin_at + n), Number(a1));
          stdin_at += Math.max(n, 0);
          return BigInt(Math.max(n, 0));
        }
        case 1: {   // write(fd, buf, n)
          const n = Number(a2);
          if (a0 === 1n || a0 === 2n) {
            const chunk = u8().slice(Number(a1), Number(a1) + n);
            (a0 === 1n ? sinkOut : sinkErr)(chunk);
            return BigInt(n);
          }
          return EBADF;
        }
        case 3: return a0 <= 2n ? 0n : EBADF;
        case 9: {   // mmap(addr, len, prot, flags, fd, off): anonymous private only
          if ((Number(a3) & 0x20) === 0) return ENODEV;
          const at = map(Number(a1));
          return at < 0 ? ENOMEM : BigInt(at);
        }
        case 11: unmap(Number(a0), Number(a1)); return 0n;
        case 25: {  // mremap(old, oldlen, newlen, flags): always moves
          const at = map(Number(a2));
          if (at < 0) return ENOMEM;
          u8().copyWithin(at, Number(a0), Number(a0) + Math.min(Number(a1), Number(a2)));
          unmap(Number(a0), Number(a1));
          return BigInt(at);
        }
        case 12: return ENOMEM;
        case 13: case 14: return 0n;
        case 16: return ENOTTY;
        case 35: {  // nanosleep(req, rem)
          const sec = view().getBigInt64(Number(a0), true), nsec = view().getBigInt64(Number(a0) + 8, true);
          const ms = Number(sec) * 1000 + Number(nsec) / 1e6;
          if (typeof SharedArrayBuffer !== "undefined" && typeof Atomics !== "undefined") {
            try { Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms); return 0n; } catch (e) { /* main thread of a browser */ }
          }
          const end = mono_ms() + ms;
          while (mono_ms() < end) { /* spin */ }
          return 0n;
        }
        case 39: return 1n;
        case 60: case 231: throw new Exit(Number(BigInt.asIntN(32, a0)));
        case 96: {  // gettimeofday(tv, tz)
          const ms = now_ms();
          view().setBigInt64(Number(a0), BigInt(Math.floor(ms / 1000)), true);
          view().setBigInt64(Number(a0) + 8, BigInt(Math.floor((ms % 1000) * 1000)), true);
          return 0n;
        }
        case 201: { const s = BigInt(Math.floor(now_ms() / 1000)); if (a0 !== 0n) view().setBigInt64(Number(a0), s, true); return s; }
        case 228: { // clock_gettime(clock, ts): 0 realtime, 1 monotonic (others behave as monotonic)
          const ms = Number(a0) === 0 ? now_ms() : mono_ms();
          const ns = BigInt(Math.floor(ms * 1e6));
          view().setBigInt64(Number(a1), ns / 1000000000n, true);
          view().setBigInt64(Number(a1) + 8, ns % 1000000000n, true);
          return 0n;
        }
        case 318: { // getrandom(buf, n, flags)
          const buf = new Uint8Array(memory.buffer, Number(a0), Number(a1));
          entropy(buf);
          return a1;
        }
        default: return ENOSYS;
      }
    };
    const trap = (kind) => {
      if (kind === 1) { sinkErr(encode("YumiScript error: maximum nesting or recursion depth exceeded\n")); throw new Exit(1); }
      throw new Error("yumiscript.trap " + kind);
    };

    const module = await WebAssembly.compile(bytes);
    const instance = await WebAssembly.instantiate(module, { yumiscript: { sys, trap } });
    memory = instance.exports.memory;
    // the initial stack of a process: argc, argv pointers, 0, envp pointers, 0, then the strings (the runtime reads it from the entry stack pointer)
    const entry = instance.exports.entry_sp.value;
    const strings = [], pointers = [];
    const envList = Object.keys(env).map((k) => k + "=" + env[k]);
    let used = 8 * (1 + args.length + 1 + envList.length + 1);
    const m = u8();
    const place = (text) => { const b = encode(text); const at = entry + used; if (used + b.length + 1 > 16384) throw new Error("arguments and environment exceed 16 KiB"); m.set(b, at); m[at + b.length] = 0; used += b.length + 1; return at; };
    const argv = args.map(place), envp = envList.map(place);
    const dv = view();
    let w = entry;
    dv.setBigInt64(w, BigInt(args.length), true); w += 8;
    for (const p of argv) { dv.setBigInt64(w, BigInt(p), true); w += 8; }
    dv.setBigInt64(w, 0n, true); w += 8;
    for (const p of envp) { dv.setBigInt64(w, BigInt(p), true); w += 8; }
    dv.setBigInt64(w, 0n, true);
    let code = 0;
    try {
      instance.exports._start();
    } catch (e) {
      if (e instanceof Exit) code = e.code;
      else if (e instanceof RangeError && /call stack/i.test(String(e.message))) { sinkErr(encode("YumiScript error: maximum nesting or recursion depth exceeded\n")); code = 1; }
      else throw e;
    }
    // more standard input for a later call of an exported function (yumic-wasm --event=NAME)
    const feed = (chunk) => { stdin = chunk; stdin_at = 0; };
    return { code, instance, feed };
  }
  return { run, Exit };
});
