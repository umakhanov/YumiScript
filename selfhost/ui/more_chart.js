// Charts that move (ui.chart): drawn in the page out of the numbers, so they fit every width, answer to the mouse, the finger and the arrow keys, and run to new numbers when those change.
// Without this script the numbers stand there as a table; a screen reader reads that table always.
(() => {
  const M = YumiScriptMore, NS = "http://www.w3.org/2000/svg", calm = matchMedia("(prefers-reduced-motion:reduce)").matches, before = new Map();
  const LIGHT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"], DARK = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"];
  const put = (up, tag, a, text) => { const e = document.createElementNS(NS, tag); for (const k in a) e.setAttribute(k, a[k]); if (text !== undefined) e.textContent = text; up.append(e); return e; };
  const tag = (name, kind, text) => { const e = document.createElement(name); e.className = kind; if (text !== undefined) e.textContent = text; return e; };
  const steps = (lo, hi, many) => { const raw = (hi - lo) / many || 1, p = 10 ** Math.floor(Math.log10(raw)), s = [1, 2, 2.5, 5, 10].map((x) => x * p).find((x) => x >= raw * 0.999), out = []; for (let v = Math.floor(lo / s) * s; v < hi + s * 0.999; v += s) out.push(Number(v.toFixed(10))); return out; };
  M.up("[data-chart]", (box) => {
    const legend = tag("div", "ch-names"), field = tag("div", "ch-field"), tip = tag("div", "ch-tip"), off = new Set(); let svg = null, now = null, at = -1, spot = null, born = false, run = 0, seen = false, first = true;
    box.append(legend, field); field.append(tip); tip.hidden = true; box.classList.add("ch-on");
    const read = () => JSON.parse(box.dataset.chart), key = () => read().kind + "|" + (read().title || box.id || "");
    let d = read(), lang = document.documentElement.lang || undefined;
    const said = (v, short) => (v === null || v === undefined ? "–" : new Intl.NumberFormat(lang, short && Math.abs(v) >= 10000 ? { notation: "compact", maximumFractionDigits: 1 } : { maximumFractionDigits: 2 }).format(v) + (d.unit ? (/^[%°]/.test(d.unit) ? "" : "\u00a0") + d.unit : ""));
    const palette = () => { const c = (getComputedStyle(box).color.match(/[\d.]+/g) || [0, 0, 0]).map(Number); return d.colors.length ? d.colors : c[0] * 3 + c[1] * 6 + c[2] > 1400 ? DARK : LIGHT; };
    const names = () => { const many = d.kind === "ring" ? d.names : d.series.map((s) => s[0]), c = palette(); legend.replaceChildren(); if (d.kind === "spark" || many.length < 2) return; many.forEach((n, i) => { const b = tag("button", "ch-name"); b.type = "button"; b.setAttribute("aria-pressed", String(!off.has(i))); const dot = tag("i", ""); dot.style.background = c[i % c.length]; b.append(dot, n); if (d.kind === "ring") b.append(tag("b", "", said(d.series[0][1][i]))); b.addEventListener("click", () => { if (off.has(i)) off.delete(i); else if (off.size < many.length - 1) off.add(i); names(); go(); }); legend.append(b); }); };
    // the numbers that are shown now, on their way to the ones that are wanted
    const wish = () => d.series.map((s, i) => s[1].map((v, k) => (d.kind === "ring" ? (off.has(k) ? 0 : v || 0) : v)));
    function go() {
      const to = wish(), from = now && now.length === to.length ? to.map((s, i) => s.map((v, k) => (v === null ? null : now[i][k] ?? v))) : to.map((s) => s.map((v) => (v === null ? null : calm ? v : 0))), t0 = performance.now(), long = calm ? 0 : first ? 1000 : 650, id = ++run; first = false;
      const step = (t) => { if (id !== run || !box.isConnected) return; const x = long ? Math.min(1, (t - t0) / long) : 1, f = 1 - (1 - x) ** 4; now = to.map((s, i) => s.map((v, k) => (v === null ? null : from[i][k] + (v - from[i][k]) * f))); paint(); if (x < 1) requestAnimationFrame(step); else before.set(key(), now); };
      if (long) requestAnimationFrame(step); else step(t0);
    }
    function paint() {
      const w = Math.max(80, field.clientWidth), h = Math.max(40, field.clientHeight), c = palette(); if (svg) svg.remove(); svg = put(field, "svg", { viewBox: `0 0 ${w} ${h}`, "aria-hidden": "true" }); field.prepend(svg);
      if (d.kind === "ring") return ring(w, h, c);
      const spark = d.kind === "spark", shown = d.series.map((s, i) => i).filter((i) => !off.has(i)), flat = shown.flatMap((i) => d.series[i][1]).filter((v) => v !== null), zero = d.kind === "bar" || d.kind === "area";
      let lo = Math.min(...flat, zero ? 0 : Infinity), hi = Math.max(...flat, zero ? 0 : -Infinity); if (!flat.length) lo = hi = 0; if (lo === hi) { hi += 1; if (!zero) lo -= 1; }
      if (!zero && !spark && lo > 0 && lo < hi * 0.4) lo = 0;
      const marks = spark ? [lo, hi] : steps(lo, hi, Math.max(2, Math.round(h / 70))); lo = Math.min(lo, marks[0]); hi = Math.max(hi, marks[marks.length - 1]);
      const words = marks.map((m) => said(m, true)), left = spark ? 4 : Math.max(...words.map((x) => x.length)) * 7 + 12, right = spark ? 6 : 10, top = spark ? 6 : 12, low = h - (spark ? 6 : 28), n = d.names.length, bar = d.kind === "bar", gap = (w - left - right) / Math.max(1, bar ? n : n - 1), X = (i) => left + (bar ? gap * (i + 0.5) : n < 2 ? (w - left - right) / 2 : gap * i), Y = (v) => low - (v - lo) / (hi - lo) * (low - top);
      if (!spark) {
        marks.forEach((m, i) => { put(svg, "line", { x1: left, x2: w - right, y1: Y(m), y2: Y(m), class: m === 0 ? "ch-zero" : "ch-line" }); put(svg, "text", { x: left - 8, y: Y(m) + 4, "text-anchor": "end" }, words[i]); });
        const wide = Math.max(...d.names.map((x) => x.length)) * 7 + 14, every = Math.max(1, Math.ceil(wide / Math.max(1, gap))); d.names.forEach((x, i) => { if (i % every === 0) put(svg, "text", { x: Math.max(left, Math.min(w - right, X(i))), y: h - 8, "text-anchor": !bar && i === 0 ? "start" : !bar && i === n - 1 ? "end" : "middle" }, x); });
      }
      if (at >= 0 && at < n && !spark) put(svg, bar ? "rect" : "line", bar ? { x: X(at) - gap / 2, width: gap, y: top, height: low - top, class: "ch-over" } : { x1: X(at), x2: X(at), y1: top, y2: low, class: "ch-at" });
      shown.forEach((i, place) => {
        const s = now[i], color = c[i % c.length];
        if (bar) { const one = Math.min(46, gap * 0.72 / shown.length), x0 = (k) => X(k) - one * shown.length / 2 + one * place; s.forEach((v, k) => { if (v === null) return; const y = Math.min(Y(v), Y(0)), b = Math.abs(Y(v) - Y(0)), r = Math.min(5, one / 3, b), bw = Math.max(1, one - 2), x = x0(k) + 1; put(svg, "path", { d: v >= 0 ? `M${x} ${y + b}V${y + r}q0 ${-r} ${r} ${-r}h${bw - 2 * r}q${r} 0 ${r} ${r}V${y + b}z` : `M${x} ${y}V${y + b - r}q0 ${r} ${r} ${r}h${bw - 2 * r}q${r} 0 ${r} ${-r}V${y}z`, fill: color, opacity: at >= 0 && at !== k ? 0.45 : 1 }); }); return; }
        // a line that runs through its points and never swings above them
        const runs = []; let part = []; s.forEach((v, k) => { if (v === null) { if (part.length) runs.push(part); part = []; } else part.push([X(k), Y(v)]); }); if (part.length) runs.push(part);
        for (const p of runs) {
          const m = p.map((q, k) => { if (!k || k === p.length - 1) return 0; const a = (q[1] - p[k - 1][1]) / (q[0] - p[k - 1][0]), b = (p[k + 1][1] - q[1]) / (p[k + 1][0] - q[0]); return a * b <= 0 ? 0 : 2 * a * b / (a + b); });
          let line = `M${p[0][0]} ${p[0][1]}`; for (let k = 1; k < p.length; k++) { const e = (p[k][0] - p[k - 1][0]) / 3; line += `C${p[k - 1][0] + e} ${p[k - 1][1] + m[k - 1] * e} ${p[k][0] - e} ${p[k][1] - m[k] * e} ${p[k][0]} ${p[k][1]}`; }
          if (d.kind === "area" || spark || shown.length === 1) { const id = "ch" + Math.random().toString(36).slice(2), g = put(put(svg, "defs", {}), "linearGradient", { id, x1: 0, x2: 0, y1: 0, y2: 1 }); put(g, "stop", { offset: 0, "stop-color": color, "stop-opacity": d.kind === "area" ? 0.4 : 0.2 }); put(g, "stop", { offset: 1, "stop-color": color, "stop-opacity": 0 }); put(svg, "path", { d: line + `L${p[p.length - 1][0]} ${low}L${p[0][0]} ${low}z`, fill: `url(#${id})` }); }
          put(svg, "path", { d: line, fill: "none", stroke: color, "stroke-width": 2.5, "stroke-linecap": "round", "stroke-linejoin": "round" });
          if (p.length === 1) put(svg, "circle", { cx: p[0][0], cy: p[0][1], r: 4, fill: color });
        }
        const k = at >= 0 ? at : n - 1; if (s[k] !== null && s[k] !== undefined) put(svg, "circle", { cx: X(k), cy: Y(s[k]), r: at >= 0 ? 5.5 : 4, fill: color, class: "ch-dot" });
      });
      spot = { X, n, top, low, gap };
      if (at >= 0 && !spark) tell(X(at), w, c, shown);
    }
    function ring(w, h, c) {
      const s = now[0], all = s.reduce((a, b) => a + b, 0) || 1, r = Math.min(w, h) / 2 - 6, x = w / 2, y = h / 2, q = r * 0.66; let a = -Math.PI / 2; const parts = [];
      s.forEach((v, i) => { const b = a + v / all * Math.PI * 2; if (v > 0) { const e = Math.min(b, a + Math.PI * 1.9999), big = e - a > Math.PI ? 1 : 0, far = at === i ? r + 5 : r, P = (t, z) => `${x + Math.cos(t) * z} ${y + Math.sin(t) * z}`; put(svg, "path", { d: `M${P(a, far)}A${far} ${far} 0 ${big} 1 ${P(e, far)}L${P(e, q)}A${q} ${q} 0 ${big} 0 ${P(a, q)}z`, fill: c[i % c.length], class: "ch-part", opacity: at >= 0 && at !== i ? 0.45 : 1 }); } parts.push([a, b]); a = b; });
      const i = at >= 0 && at < s.length ? at : -1; put(svg, "text", { x, y: y + 2, "text-anchor": "middle", class: "ch-big" }, i < 0 ? said(Math.round(all * 100) / 100, true) : Math.round(s[i] / all * 100) + "%"); put(svg, "text", { x, y: y + 24, "text-anchor": "middle" }, i < 0 ? d.total || "" : d.names[i]);
      spot = { parts, x, y, r };
    }
    function tell(x, w, c, shown) {
      tip.replaceChildren(tag("b", "", d.names[at])); shown.forEach((i) => { const l = tag("div", ""), dot = tag("i", ""); dot.style.background = c[i % c.length]; l.append(dot, tag("span", "", d.series[i][0] || d.title || ""), tag("b", "", said(d.series[i][1][at]))); tip.append(l); });
      tip.hidden = false; const r = tip.offsetWidth; tip.style.left = Math.max(0, x + 14 + r > w ? x - r - 14 : x + 14) + "px";
    }
    const show = (i) => { if (i === at) return; at = i; if (i < 0) tip.hidden = true; if (now) paint(); };
    field.addEventListener("pointermove", (e) => { if (!spot || d.kind === "spark") return; const r = field.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top; if (d.kind === "ring") { const t = Math.hypot(x - spot.x, y - spot.y); let a = Math.atan2(y - spot.y, x - spot.x); if (a < -Math.PI / 2) a += Math.PI * 2; show(t < spot.r * 0.6 || t > spot.r + 8 ? -1 : spot.parts.findIndex((p) => a >= p[0] && a < p[1])); return; } let best = 0; for (let i = 1; i < spot.n; i++) if (Math.abs(spot.X(i) - x) < Math.abs(spot.X(best) - x)) best = i; show(best); });
    field.addEventListener("pointerleave", () => show(-1));
    if (d.kind !== "spark") { field.tabIndex = 0; field.setAttribute("role", "group"); field.setAttribute("aria-label", d.title || ""); field.addEventListener("blur", () => show(-1)); field.addEventListener("keydown", (e) => { const s = { ArrowRight: 1, ArrowLeft: -1 }[e.key], n = d.names.length; if (s) { e.preventDefault(); show(at < 0 ? (s > 0 ? 0 : n - 1) : (at + s + n) % n); } else if (e.key === "Escape") show(-1); }); }
    // a chart that comes in the place of another one with the same title goes on from its numbers
    const old = before.get(key()); if (old) { now = old; first = false; seen = true; }
    names(); if (seen) go();
    new IntersectionObserver((all) => { if (!seen && all.some((x) => x.isIntersecting)) { seen = true; go(); } }).observe(box);
    let wide = 0; new ResizeObserver(() => { const w = field.clientWidth; if (w !== wide) { wide = w; if (now && seen) paint(); } }).observe(field);
    new MutationObserver(() => { d = read(); names(); if (seen) go(); }).observe(box, { attributes: true, attributeFilter: ["data-chart"] });
  });
})();
