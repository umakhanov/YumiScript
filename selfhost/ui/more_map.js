// a map of tiles of 256 points in the usual projection: moved with a finger or the mouse, larger and smaller with two fingers, the wheel, the buttons and the keys
YumiScriptMore.up(".map", (box) => {
  const M = YumiScriptMore, d = box.dataset, layer = document.createElement("div"), pins = document.createElement("div"), tiles = new Map(), touches = new Map(); box.prepend(layer, pins); box.tabIndex = 0;
  let z = 0, x = 0, y = 0, moved = 0, wait = 0;
  const X = (lon) => (lon + 180) / 360, Y = (lat) => { const s = Math.sin(Math.max(-85.05, Math.min(85.05, lat)) * Math.PI / 180); return 0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI); }, lat = (v) => Math.atan(Math.sinh(Math.PI * (1 - 2 * v))) * 180 / Math.PI;
  const world = () => 256 * 2 ** z, clampZ = (n) => Math.max(Number(d.least), Math.min(Number(d.most), n));
  function draw() {
    const w = box.clientWidth, h = box.clientHeight, n = 2 ** z, left = x * world() - w / 2, top = y * world() - h / 2, seen = new Set();
    for (let i = Math.floor(left / 256); i <= Math.floor((left + w) / 256); i++) for (let k = Math.max(0, Math.floor(top / 256)); k <= Math.min(n - 1, Math.floor((top + h) / 256)); k++) {
      const key = z + "/" + i + "/" + k; seen.add(key); let t = tiles.get(key);
      if (!t) { t = new Image(256, 256); t.alt = ""; t.draggable = false; t.referrerPolicy = "origin"; t.src = d.tiles.replace("{z}", z).replace("{x}", ((i % n) + n) % n).replace("{y}", k); tiles.set(key, t); layer.append(t); }
      t.style.left = Math.round(i * 256 - left) + "px"; t.style.top = Math.round(k * 256 - top) + "px";
    }
    for (const [key, t] of tiles) if (!seen.has(key)) { t.remove(); tiles.delete(key); }
    [...pins.children].forEach((p) => { p.style.left = X(p.at[1]) * world() - left + "px"; p.style.top = Y(p.at[0]) * world() - top + "px"; });
  }
  const move = (dx, dy) => { x -= dx / world(); y = Math.max(0, Math.min(1, y - dy / world())); x -= Math.floor(x); draw(); };
  function zoom(step, px = box.clientWidth / 2, py = box.clientHeight / 2) { const next = clampZ(z + step); if (next === z) return; const a = px - box.clientWidth / 2, b = py - box.clientHeight / 2, wx = x + a / world(), wy = y + b / world(); z = next; x = wx - a / world(); y = wy - b / world(); draw(); }
  function marks() { pins.replaceChildren(...JSON.parse(d.marks).map((m, i) => { const b = document.createElement("button"); b.type = "button"; b.className = "mark"; b.textContent = m[2]; b.at = m; b.addEventListener("click", () => M.tell(box, "chosen", i)); return b; })); }
  const go = () => { z = clampZ(Number(d.zoom)); x = X(Number(d.longitude)); y = Y(Number(d.latitude)); draw(); };
  const buttons = document.createElement("div"); buttons.className = "zoom";
  for (const [sign, step] of [["+", 1], ["\u2212", -1]]) { const b = document.createElement("button"); b.type = "button"; b.textContent = sign; b.addEventListener("click", () => zoom(step)); buttons.append(b); }
  box.append(buttons); marks(); go();
  const place = (e) => { const r = box.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  let spread = 0;
  box.addEventListener("pointerdown", (e) => { if (e.target.closest("button,a")) return; box.setPointerCapture(e.pointerId); touches.set(e.pointerId, place(e)); moved = touches.size > 1 ? 99 : 0; spread = 0; });
  box.addEventListener("pointermove", (e) => {
    const was = touches.get(e.pointerId); if (!was) return; const now = place(e); touches.set(e.pointerId, now);
    if (touches.size === 1) { moved += Math.hypot(now[0] - was[0], now[1] - was[1]); move(now[0] - was[0], now[1] - was[1]); return; }
    const [a, b] = [...touches.values()], far = Math.hypot(a[0] - b[0], a[1] - b[1]); if (!spread) spread = far; const turn = Math.log2(far / spread); if (Math.abs(turn) >= 0.6) { zoom(Math.sign(turn), (a[0] + b[0]) / 2, (a[1] + b[1]) / 2); spread = far; }
  });
  box.addEventListener("pointerup", (e) => { if (touches.delete(e.pointerId) && moved < 5) { const [a, b] = place(e); M.tell(box, "place", [lat(y + (b - box.clientHeight / 2) / world()), ((x + (a - box.clientWidth / 2) / world()) % 1) * 360 - 180]); } });
  box.addEventListener("pointercancel", (e) => touches.delete(e.pointerId));
  box.addEventListener("wheel", (e) => { e.preventDefault(); if (Date.now() - wait < 120) return; wait = Date.now(); zoom(e.deltaY < 0 ? 1 : -1, ...place(e)); }, { passive: false });
  box.addEventListener("keydown", (e) => { const s = { ArrowLeft: [60, 0], ArrowRight: [-60, 0], ArrowUp: [0, 60], ArrowDown: [0, -60] }[e.key]; if (s) { e.preventDefault(); move(...s); } else if (e.key === "+" || e.key === "=") zoom(1); else if (e.key === "-") zoom(-1); });
  new ResizeObserver(draw).observe(box);
  new MutationObserver((all) => { if (all.some((m) => m.attributeName === "data-marks")) marks(); if (all.some((m) => /latitude|longitude|zoom/.test(m.attributeName))) go(); else draw(); }).observe(box, { attributeFilter: ["data-marks", "data-latitude", "data-longitude", "data-zoom"] });
});
