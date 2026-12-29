// a picture that opens large, two pictures behind a slider, a menu of commands
(() => {
  const M = YumiScriptMore;
  // arrows and a swipe go to the neighbour; a film stops when its window closes
  M.up(".lb-box", (box) => {
    const go = (step) => {
      const all = [...document.querySelectorAll(".lb-box")], next = all[(all.indexOf(box) + step + all.length) % all.length];
      if (next && next !== box) { box.hidePopover(); next.showPopover(); }
    };
    let from = null;
    box.addEventListener("keydown", (e) => { const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (step && !e.target.closest("video,input,textarea")) { e.preventDefault(); go(step); } });
    box.addEventListener("pointerdown", (e) => { from = e.pointerType === "touch" ? e.clientX : null; });
    box.addEventListener("pointerup", (e) => { if (from !== null && Math.abs(e.clientX - from) > 60) go(e.clientX < from ? 1 : -1); from = null; });
    box.addEventListener("toggle", (e) => { if (e.newState === "open") { box.tabIndex = -1; box.focus({ preventScroll: true }); } else box.querySelectorAll("video").forEach((v) => v.pause()); });
  });
  M.up(".cmp>input", (range) => range.addEventListener("input", () => range.parentNode.style.setProperty("--at", range.value + "%")));
  M.up(".cmd", (box) => {
    const field = box.querySelector("input"), all = [...box.querySelectorAll("a")];
    let at = 0;
    const seen = () => all.filter((a) => !a.hidden), mark = () => { const s = seen(); at = Math.max(0, Math.min(at, s.length - 1)); all.forEach((a) => a.classList.toggle("on", a === s[at])); if (s[at]) s[at].scrollIntoView({ block: "nearest" }); };
    const look = () => { const words = field.value.toLowerCase().split(/\s+/); all.forEach((a) => { const t = a.textContent.toLowerCase(); a.hidden = !words.every((w) => t.includes(w)); }); at = 0; mark(); };
    field.addEventListener("input", look);
    field.addEventListener("keydown", (e) => {
      const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
      if (step) { e.preventDefault(); at += step; mark(); } else if (e.key === "Enter") { e.preventDefault(); const a = seen()[at]; if (a) { box.hidePopover(); a.click(); } }
    });
    box.addEventListener("toggle", (e) => { if (e.newState === "open") { field.value = ""; look(); field.focus(); } });
    addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.code === "KeyK" && box.isConnected) { e.preventDefault(); box.togglePopover(); } });
  });
  const calm = matchMedia("(prefers-reduced-motion:reduce)").matches;
  // both shapes become a ring of 160 points; the second ring is turned until its points lie next to those of the first
  M.up("[data-morph]", (svg) => {
    const path = svg.querySelector("path"), N = 160, area = (r) => r.reduce((s, p, i) => { const q = r[(i + 1) % N]; return s + p[0] * q[1] - q[0] * p[1]; }, 0);
    if (!path || calm) return;
    const rings = JSON.parse(svg.dataset.morph).map((d) => { path.setAttribute("d", d); const all = path.getTotalLength(), r = []; for (let i = 0; i < N; i++) { const p = path.getPointAtLength(all * i / N); r.push([p.x, p.y]); } return area(r) < 0 ? r.reverse() : r; });
    for (let k = 1; k < rings.length; k++) {
      const a = rings[k - 1], b = rings[k]; let best = 0, least = Infinity;
      for (let s = 0; s < N; s++) { let sum = 0; for (let i = 0; i < N; i += 4) { const p = a[i], q = b[(i + s) % N]; sum += (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2; } if (sum < least) { least = sum; best = s; } }
      rings[k] = b.slice(best).concat(b.slice(0, best));
    }
    const seconds = Number(svg.dataset.seconds); let shown = false, asked = false;
    const draw = (now) => {
      asked = false; if (!shown || !svg.isConnected) return;
      const at = now / 1000 / seconds % 1 * rings.length, k = Math.floor(at), raw = Math.min(1, Math.max(0, (at - k - 0.25) / 0.75)), f = raw * raw * (3 - 2 * raw), a = rings[k], b = rings[(k + 1) % rings.length];
      path.setAttribute("d", "M" + a.map((p, i) => (p[0] + (b[i][0] - p[0]) * f).toFixed(2) + " " + (p[1] + (b[i][1] - p[1]) * f).toFixed(2)).join("L") + "Z"); ask();
    };
    const ask = () => { if (!asked) { asked = true; requestAnimationFrame(draw); } };
    new IntersectionObserver((list) => { shown = list[list.length - 1].isIntersecting; if (shown) ask(); }).observe(svg);
  });
  // the graphics card is taken when the mouse comes and given back when the picture is at rest again: a page may have a hundred of them
  const BEND = `precision highp float;uniform sampler2D s;uniform vec2 m,v,r,c;uniform float k;varying vec2 u;
void main(){vec2 d=(u-m)*vec2(r.x/r.y,1.);float f=exp(-dot(d,d)*14.)*k,w=sin(length(d)*34.-k*5.)*.012*f;vec2 p=u-(u-m)*f*.22-v*f*.5+normalize(d+1e-5)*w;p=clamp(p,0.,1.);vec2 q=(p-.5)*c+.5;float a=f*.006;
gl_FragColor=vec4(texture2D(s,q+vec2(a,0)).r,texture2D(s,q).g,texture2D(s,q-vec2(a,0)).b,1.);}`;
  M.up("[data-bend]", (box) => {
    const item = box.querySelector("img,video");
    if (!item || calm || !matchMedia("(hover:hover)").matches) return;
    let g = null, canvas = null, at = {}, inside = false, k = 0, x = 0.5, y = 0.5, tx = 0.5, ty = 0.5;
    const begin = () => {
      const w = item.naturalWidth || item.videoWidth, h = item.naturalHeight || item.videoHeight; if (!w) return false;
      canvas = document.createElement("canvas"); canvas.setAttribute("aria-hidden", "true"); const dpr = Math.min(2, devicePixelRatio || 1); canvas.width = item.clientWidth * dpr; canvas.height = item.clientHeight * dpr;
      g = canvas.getContext("webgl", { alpha: false, antialias: false }); if (!g) return false;
      const part = (kind, code) => { const s = g.createShader(kind); g.shaderSource(s, code); g.compileShader(s); return s; }, p = g.createProgram();
      g.attachShader(p, part(g.VERTEX_SHADER, "attribute vec2 a;varying vec2 u;void main(){u=vec2(a.x*.5+.5,.5-a.y*.5);gl_Position=vec4(a,0,1);}")); g.attachShader(p, part(g.FRAGMENT_SHADER, BEND)); g.linkProgram(p);
      if (!g.getProgramParameter(p, g.LINK_STATUS)) return false;
      g.useProgram(p); g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer()); g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), g.STATIC_DRAW); const a = g.getAttribLocation(p, "a"); g.enableVertexAttribArray(a); g.vertexAttribPointer(a, 2, g.FLOAT, false, 0, 0);
      g.bindTexture(g.TEXTURE_2D, g.createTexture()); for (const [n, v] of [[g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE], [g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE], [g.TEXTURE_MIN_FILTER, g.LINEAR]]) g.texParameteri(g.TEXTURE_2D, n, v);
      try { g.texImage2D(g.TEXTURE_2D, 0, g.RGB, g.RGB, g.UNSIGNED_BYTE, item); } catch (e) { return false; }
      for (const n of ["m", "v", "r", "c", "k"]) at[n] = g.getUniformLocation(p, n);
      // the part of the picture that is seen, like object-fit: cover
      const seen = canvas.width / canvas.height, own = w / h; g.uniform2f(at.c, own > seen && getComputedStyle(item).objectFit === "cover" ? seen / own : 1, own < seen && getComputedStyle(item).objectFit === "cover" ? own / seen : 1);
      g.uniform2f(at.r, canvas.width, canvas.height); g.viewport(0, 0, canvas.width, canvas.height); return true;
    };
    const end = () => { if (g) { const lose = g.getExtension("WEBGL_lose_context"); if (lose) lose.loseContext(); } if (canvas) canvas.remove(); g = canvas = null; };
    const draw = () => {
      if (!g || !box.isConnected) { end(); return; }
      const vx = (tx - x) * 0.14, vy = (ty - y) * 0.14; x += vx; y += vy; k += ((inside ? Number(box.dataset.bend) : 0) - k) * 0.09;
      if (!inside && k < 0.01) { end(); return; }
      if (item.tagName === "VIDEO") g.texImage2D(g.TEXTURE_2D, 0, g.RGB, g.RGB, g.UNSIGNED_BYTE, item);
      g.uniform2f(at.m, x, y); g.uniform2f(at.v, vx, vy); g.uniform1f(at.k, k); g.drawArrays(g.TRIANGLES, 0, 3); if (!canvas.isConnected) box.append(canvas); requestAnimationFrame(draw);
    };
    const place = (e) => { const b = item.getBoundingClientRect(); tx = (e.clientX - b.left) / b.width; ty = (e.clientY - b.top) / b.height; };
    box.addEventListener("pointerenter", (e) => { inside = true; place(e); if (!g) { x = tx; y = ty; k = 0; if (begin()) requestAnimationFrame(draw); else end(); } });
    box.addEventListener("pointermove", place, { passive: true }); box.addEventListener("pointerleave", () => { inside = false; });
  });
})();
