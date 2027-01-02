// what a game asks for besides its picture (selfhost/std/draw.yus): sparks, sounds with a name, a melody, buttons for the fingers.  Sent only with a program that uses one of them
(() => {
  const M = YumiScriptMore, calm = matchMedia("(prefers-reduced-motion:reduce)").matches;
  // ---- sparks: they live here and not in the program, one call is enough
  let sparks = [], last = 0;
  M.ops.burst = (x, y, color, more) => { if (calm) return; const [many, size, speed] = more; for (let i = 0; i < many && sparks.length < 600; i++) { const a = Math.random() * 6.283, v = speed * (0.35 + Math.random() * 0.65); sparks.push({ x, y, dx: Math.cos(a) * v, dy: Math.sin(a) * v - speed * 0.35, life: 1, fall: 0.9 + Math.random() * 0.8, size: size * (0.5 + Math.random() * 0.8), color, turn: a }); } };
  M.over = (g) => {
    const now = performance.now(), dt = Math.min(0.05, (now - last) / 1000); last = now; if (!sparks.length) return;
    for (const s of sparks) { s.life -= dt * s.fall * 1.6; s.x += s.dx * dt; s.y += s.dy * dt; s.dy += 520 * dt; s.dx *= 1 - dt * 1.5; s.turn += dt * 6; if (s.life > 0) { g.save(); g.globalAlpha = Math.min(1, s.life * 1.6); g.translate(s.x, s.y); g.rotate(s.turn); g.fillStyle = s.color; const k = s.size * (0.4 + 0.6 * s.life); g.fillRect(-k / 2, -k / 2, k, k); g.restore(); } }
    sparks = sparks.filter((s) => s.life > 0);
  };
  // ---- sound: a browser is silent until the first press
  let audio = null, out = null, noise = null;
  const wake = () => { if (!audio && window.AudioContext) { audio = new AudioContext(); out = audio.createDynamicsCompressor(); const all = audio.createGain(); all.gain.value = 0.5; out.connect(all); all.connect(audio.destination); } if (audio && audio.state === "suspended") audio.resume().catch(() => {}); };
  for (const n of ["pointerdown", "keydown", "touchend"]) addEventListener(n, wake, { passive: true });
  const ready = () => audio && audio.state === "running";
  // a tone that slides from one height to another and fades
  function tone(at, from, to, long, kind = "triangle", loud = 0.3) { const o = audio.createOscillator(), v = audio.createGain(); o.type = kind; o.frequency.setValueAtTime(from, at); if (to !== from) o.frequency.exponentialRampToValueAtTime(to, at + long); v.gain.setValueAtTime(0.0001, at); v.gain.exponentialRampToValueAtTime(loud, at + 0.008); v.gain.exponentialRampToValueAtTime(0.0008, at + long); o.connect(v); v.connect(out); o.start(at); o.stop(at + long + 0.02); }
  function hiss(at, from, to, long, loud = 0.4) { if (!noise) { noise = audio.createBuffer(1, audio.sampleRate, audio.sampleRate); const d = noise.getChannelData(0); for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1; } const s = audio.createBufferSource(), f = audio.createBiquadFilter(), v = audio.createGain(); s.buffer = noise; s.loop = true; f.type = "lowpass"; f.frequency.setValueAtTime(from, at); f.frequency.exponentialRampToValueAtTime(to, at + long); v.gain.setValueAtTime(loud, at); v.gain.exponentialRampToValueAtTime(0.0008, at + long); s.connect(f); f.connect(v); v.connect(out); s.start(at); s.stop(at + long + 0.02); }
  const EFFECTS = {
    coin: (t, k) => { tone(t, 988, 988, 0.08, "square", 0.12 * k); tone(t + 0.07, 1319, 1319, 0.28, "square", 0.12 * k); }, jump: (t, k) => tone(t, 240, 620, 0.17, "triangle", 0.35 * k), land: (t, k) => { hiss(t, 500, 120, 0.09, 0.3 * k); }, step: (t, k) => hiss(t, 900, 300, 0.05, 0.12 * k),
    hit: (t, k) => { tone(t, 220, 60, 0.18, "sawtooth", 0.25 * k); hiss(t, 2500, 300, 0.12, 0.3 * k); }, boom: (t, k) => { hiss(t, 1800, 60, 0.7, 0.9 * k); tone(t, 120, 32, 0.6, "sine", 0.7 * k); }, shot: (t, k) => { tone(t, 1200, 180, 0.13, "square", 0.12 * k); hiss(t, 5000, 800, 0.06, 0.15 * k); },
    click: (t, k) => tone(t, 700, 500, 0.04, "sine", 0.25 * k), power: (t, k) => [392, 494, 587, 784, 988].forEach((f, i) => tone(t + i * 0.06, f, f, 0.16, "triangle", 0.25 * k)), win: (t, k) => [523, 659, 784, 1047, 784, 1047].forEach((f, i) => tone(t + i * 0.12, f, f, i === 5 ? 0.6 : 0.2, "triangle", 0.3 * k)), lose: (t, k) => [392, 370, 349, 262].forEach((f, i) => tone(t + i * 0.16, f, f * (i === 3 ? 0.7 : 1), i === 3 ? 0.7 : 0.22, "triangle", 0.3 * k)),
  };
  M.played = {};
  M.ops.effect = (name, loud) => { M.played[name] = (M.played[name] || 0) + 1; if (ready() && EFFECTS[name]) EFFECTS[name](audio.currentTime + 0.005, Math.max(0.01, loud)); };
  // ---- a melody: voices of [hertz (0: a rest), length], put down a little ahead of the clock
  let tune = null;
  const HALF = { c: 0, d: 2, e: 4, f: 5, g: 7, a: 9, b: 11 }, height = (n) => { const m = /^([a-g])(#?)(\d)$/.exec(n); return m ? 440 * 2 ** ((HALF[m[1]] + (m[2] ? 1 : 0) + (Number(m[3]) - 4) * 12 - 9) / 12) : 0; };
  M.ops.music = (text, speed, more) => {
    if (tune && tune.text === text) return; tune = null; if (!text) return;
    tune = { text, speed, again: more[0], loud: more[1], voices: text.split("|").map((v) => ({ notes: v.trim().split(/\s+/).map((n) => { const [name, long] = n.split(":"); return [height(name), Number(long || 1)]; }), i: 0, at: 0 })) };
  };
  setInterval(() => {
    if (!tune || !ready() || document.hidden) return;
    const now = audio.currentTime;
    tune.voices.forEach((v, k) => { if (v.at < now - 0.5) v.at = now + 0.05; while (v.at < now + 0.25 && v.i < v.notes.length) { const [hz, long] = v.notes[v.i], s = long / tune.speed; if (hz) tone(v.at, hz, hz, Math.max(0.09, s * 0.95), k % 2 ? "sine" : "triangle", (k % 2 ? 0.2 : 0.13) * tune.loud); v.at += s; v.i++; if (v.i === v.notes.length && tune.again) v.i = 0; } });
  }, 60);
  // ---- buttons for the fingers: they are keys for the program
  const CODES = { Left: "ArrowLeft", Right: "ArrowRight", Up: "ArrowUp", Down: "ArrowDown" };
  M.up("[data-key]", (b) => {
    const k = b.dataset.key, code = CODES[k] || (/^[A-Z]$/.test(k) ? "Key" + k : /^\d$/.test(k) ? "Digit" + k : k), say = (what) => document.body.dispatchEvent(new KeyboardEvent(what, { code, key: k, bubbles: true }));
    let down = false; const free = () => { if (down) { down = false; b.classList.remove("on"); say("keyup"); } };
    b.addEventListener("pointerdown", (e) => { e.preventDefault(); wake(); b.setPointerCapture(e.pointerId); down = true; b.classList.add("on"); say("keydown"); });
    b.addEventListener("pointerup", free); b.addEventListener("pointercancel", free); b.addEventListener("lostpointercapture", free); b.addEventListener("contextmenu", (e) => e.preventDefault());
  });
})();
