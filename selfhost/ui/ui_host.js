// The host side of YumiScript interfaces (selfhost/std/ui.yus has the protocol).  Supplied by the toolchain and put into every page it builds; a user never writes or
// sees it.  It knows nothing about the program: it draws parts, applies operations, reports events.  `send(event) -> operations` is a call into the WebAssembly
// module (browser, phone) or a loopback request to the native program (desktop window).
"use strict";
const YumiScriptUI = (() => {
  const CSS = `*{box-sizing:border-box}[hidden]{display:none!important}html,body{margin:0;min-height:100%}body{padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);background:var(--background);color:var(--text);font:16px/1.5 var(--font)}
.column,.card,.list{display:flex;flex-direction:column;gap:var(--space)}.row{display:flex;flex-wrap:wrap;align-items:center;gap:var(--space)}.grid{display:grid;gap:var(--space);grid-template-columns:repeat(auto-fit,minmax(min(100%,220px),1fr))}
.card{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:calc(var(--space)*1.4)}.list{gap:0;margin:0;padding:0;list-style:none}.list>*{padding:8px 0;border-bottom:1px solid var(--line)}
:where(form){display:grid;grid-template-columns:minmax(0,1fr);gap:var(--space)}:where(form>button){justify-self:start}h1,p{margin:0;overflow-wrap:anywhere;text-wrap:pretty}h1{font-size:28px;line-height:1.2}button{font:inherit;font-weight:600;min-height:44px;padding:8px 18px;border:0;border-radius:calc(var(--radius)*.75);background:var(--accent);color:var(--on_accent);cursor:pointer}
button:disabled{opacity:.45;cursor:default}button:focus-visible,input:focus-visible{outline:3px solid var(--accent);outline-offset:2px}.field{display:grid;gap:4px;font-size:14px;color:var(--muted)}.field input{font:16px/1.5 var(--font);min-height:44px;padding:8px 12px;border:1px solid var(--line);border-radius:calc(var(--radius)*.75);background:var(--surface);color:var(--text);width:100%}
.toggle{display:flex;gap:10px;align-items:center;min-height:44px}.toggle input{flex:none;width:20px;height:20px;accent-color:var(--accent)}progress{appearance:none;border:0;width:100%;height:10px;border-radius:5px;overflow:hidden;background:var(--line);color:var(--accent)}progress::-webkit-progress-bar{background:none}progress::-webkit-progress-value{background:currentColor;border-radius:5px}progress::-moz-progress-bar{background:currentColor;border-radius:5px}.area{display:grid;gap:4px;font-size:14px;color:var(--muted)}.choice,.date,.slider{display:grid;gap:4px;font-size:14px;color:var(--muted)}.area textarea,.choice select,.date input{font:16px/1.5 var(--font);min-height:44px;padding:8px 12px;border:1px solid var(--line);border-radius:calc(var(--radius)*.75);background:var(--surface);color:var(--text);width:100%;resize:vertical}.choice select{appearance:none;-webkit-appearance:none;padding-inline-end:36px;text-overflow:ellipsis;background-image:linear-gradient(45deg,transparent 50%,currentColor 50%),linear-gradient(135deg,currentColor 50%,transparent 50%)!important;background-size:6px 6px!important;background-repeat:no-repeat!important;background-position:calc(100% - 20px) 50%,calc(100% - 14px) 50%!important}[dir=rtl] .choice select{background-position:14px 50%,20px 50%!important}.slider input{width:100%;min-height:32px;accent-color:var(--accent)}
textarea:focus-visible,select:focus-visible,a:focus-visible,.open_file:focus-within{outline:3px solid var(--accent);outline-offset:2px}a{color:var(--accent);overflow-wrap:anywhere}img{max-width:100%;height:auto;display:block;border-radius:var(--radius)}.tap{display:flex;flex-direction:column;align-items:stretch;gap:4px;width:100%;background:none;color:inherit;font-weight:400;text-align:start;padding:10px 12px}.open_file{display:inline-flex;align-items:center;justify-content:center;min-height:44px;padding:8px 18px;border:1px dashed var(--line);border-radius:calc(var(--radius)*.75);color:var(--accent);font-weight:600;cursor:pointer}.open_file input{position:absolute;opacity:0;width:1px;height:1px}
dialog{border:1px solid var(--line);border-radius:var(--radius);background:var(--surface);color:var(--text);padding:calc(var(--space)*1.6);width:min(440px,calc(100vw - 32px));max-height:85vh;overflow:auto}dialog[open]{display:flex;flex-direction:column;gap:var(--space)}dialog::backdrop{background:rgba(8,10,16,.55)}
#yumiscript-notices{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);display:grid;gap:8px;width:max-content;max-width:calc(100vw - 32px);z-index:9}#yumiscript-notices p{background:var(--text);color:var(--background);padding:10px 16px;border-radius:var(--radius);box-shadow:0 6px 24px rgba(0,0,0,.25)}@media(prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}canvas{max-width:100%;height:auto;display:block;touch-action:none;border-radius:var(--radius)}
h2,h3,h4{margin:0;overflow-wrap:anywhere;line-height:1.2}h2{font-size:22px}h3{font-size:18px}h4{font-size:16px}nav{display:flex;flex-wrap:wrap;align-items:center;gap:var(--space)}.slot{display:flex;flex-direction:column;gap:var(--space)}.unseen{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}.skip{position:absolute;left:-9999px;top:0;z-index:9;padding:10px 16px;background:var(--accent);color:var(--on_accent)}.skip:focus{left:8px;top:8px}.trap{position:absolute;left:-9999px;width:1px;height:1px;overflow:hidden}.icon{width:1.5em;height:1.5em;flex:none;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}.list:where(.bare)>*{padding:0;border:0}h2 a,h3 a,h4 a{color:inherit;text-decoration:none}h2 a:hover,h3 a:hover,h4 a:hover{color:var(--accent)}.table{border-collapse:collapse;width:100%}.table th,.table td{text-align:start;padding:10px 12px;border-bottom:1px solid var(--line);vertical-align:top}.table th{font-size:14px;color:var(--muted)}@media(max-width:600px){.table thead{display:none}.table tr{display:block;padding:10px 0;border-bottom:1px solid var(--line)}.table td{display:grid;grid-template-columns:100px minmax(0,1fr);gap:8px;padding:3px 0;border:0}.table td::before{content:attr(data-label);color:var(--muted);font-size:14px}.table[data-sort] thead,.table[data-sort] thead tr{display:flex;flex-wrap:wrap;gap:8px;border:0;padding:4px 0}.table[data-sort] th{padding:0;border:0}.table[data-sort] .sort{padding:8px 12px;border:1px solid var(--line);border-radius:999px}}.note{font-size:14px;color:var(--muted)}.problem{color:#c62f3b;font-weight:600}.alert,.flash{padding:12px 16px;border-radius:calc(var(--radius)*.75);border:2px solid #c62f3b;background:var(--surface)}.flash{border-color:#1f8a5b}[aria-invalid=true]{border-color:#c62f3b!important}@media(prefers-color-scheme:dark){.problem{color:#ff8a92}}
.theme-button{display:none}.js .theme-button{display:inline-block}.said:empty{display:none}
.menu{display:contents}.nav-toggle{display:none;width:44px;min-height:44px;padding:0;position:relative;background:none;border:1px solid var(--line);color:var(--text)}.nav-toggle .bars,.nav-toggle .bars::before,.nav-toggle .bars::after{content:"";position:absolute;left:11px;width:20px;height:2px;background:currentColor;border-radius:2px;transition:transform .2s}.nav-toggle .bars{top:20px}.nav-toggle .bars::before{left:0;top:-6px}.nav-toggle .bars::after{left:0;top:6px}.nav-open .bars{background:none!important}.nav-open .bars::before{background:var(--text)!important;transform:translateY(6px) rotate(45deg)}.nav-open .bars::after{background:var(--text)!important;transform:translateY(-6px) rotate(-45deg)}
@media(max-width:799px){.js .nav-toggle{display:block}.nav{width:100%;flex-direction:column;align-items:stretch}.js .nav{display:none}.js.nav-open .nav{display:flex}}
.js .appear{opacity:0;transform:translateY(16px);transition:opacity .6s ease,transform .6s ease}.js .appear.in{opacity:1;transform:none}@media(prefers-reduced-motion:reduce){.js .appear{opacity:1;transform:none}}`;
  const TAGS = { text: "p", title: "h1", button: "button", column: "div", row: "div", grid: "div", card: "section", list: "ul", progress: "progress", canvas: "canvas", scene: "canvas", link: "a", picture: "img", dialog: "dialog", tap: "button", words: "p", plain: "span", span: "span", unseen: "span", skip: "a", link_to: "a", item: "li", menu: "nav", form: "form", submit: "button", main_button: "button", back_button: "button", hidden: "input", trap: "span", table: "table", line: "tr", cell: "td", video: "video", embed: "iframe" };
  const INPUTS = { field: "input", toggle: "input", area: "textarea", choice: "select", date: "input", slider: "input", open_file: "input" };
  let root = null, send = null, rules = null, looping = false, last = 0, queued = 0, audio = null, busy = Promise.resolve();
  // `tapped`, `touched`: a key or a touch that came and went between two frames is still reported in the next one
  const keys = new Set(), tapped = new Set(), textures = new Map(), pointer = { x: 0, y: 0, down: false, touched: false };
  const stats = { frames: 0, events: 0, spent: 0 };

  const keyName = (e) => e.code.replace(/^(Arrow|Key|Digit|Numpad(?=\d))/, "").replace("NumpadEnter", "Enter") || e.key;
  // letters by the rules of Unicode that some phones draw as coloured pictures: the mark behind them says "as a letter" (_signs in selfhost/std/ui.yus)
  const SIGNS = /[↔↕↖↗↘↙↩↪⌨⏏⏭⏮⏯⏱⏲⏸⏹⏺Ⓜ▪▫▶◀◻◼☀☁☂☃☄☎☑☘☠☢☣☦☪☮☯☸☹☺♀♂♟♠♣♥♦♨♻♾⚒⚔⚕⚖⚗⚙⚛⚜⚠⚧⚰⚱⛈⛏⛑⛓⛩⛰⛱⛴⛷⛸✂✈✉✏✒✔✖✝✡✳✴❄❇❣❤➡⤴⤵⬅⬆⬇〰〽](?![\uFE0E\uFE0F\u200D])/g, signs = (v) => (typeof v === "string" ? v.replace(SIGNS, "$&\uFE0E") : v);
  const pathOf = (item) => { const p = []; for (; item.up; item = item.up) p.unshift(item.up.kids.indexOf(item)); return p; };
  const fire = (item, on, v) => push({ on, id: pathOf(item), v });

  function make(node, up) {
    const item = { kind: node.k, kids: [], up, el: null, input: null };
    if (INPUTS[node.k]) {
      item.el = document.createElement("label");
      item.input = document.createElement(INPUTS[node.k]);
      item.name = document.createElement("span");
      if (node.k === "toggle") { item.input.type = "checkbox"; item.input.value = "yes"; item.el.append(item.input, item.name); } else item.el.append(item.name, item.input);
      if (node.k === "area") item.input.addEventListener("keydown", (e) => { if (e.key === "Enter" && item.input.dataset.send === "enter" && !e.shiftKey && !e.isComposing && item.input.form && matchMedia("(hover:hover)").matches) { e.preventDefault(); item.input.form.requestSubmit(); } });
      if (node.k === "date") item.input.type = "date";
      if (node.k === "slider") item.input.type = "range";
      if (node.k === "open_file") item.input.type = "file";
      if (node.p.note) { const note = document.createElement("p"); note.className = "note"; note.textContent = node.p.note; item.el.append(note); }
      if (node.p.problem !== undefined) item.el.append(item.wrong = document.createElement("p"));
    } else if (node.k === "icon") {
      item.el = document.createElementNS("http://www.w3.org/2000/svg", "svg"); item.el.setAttribute("viewBox", "0 0 24 24");
      item.el.append(document.createElementNS("http://www.w3.org/2000/svg", "path"));
    } else item.el = document.createElement(node.k === "el" || node.k === "tag" ? node.p.tag : node.k === "heading" ? "h" + node.p.level : node.k === "region" ? node.p.kind : TAGS[node.k] || "div");
    item.base = node.k === "el" || node.k === "tag" ? "" : node.k;
    if (item.el.tagName === "BUTTON") item.el.type = node.k === "submit" ? "submit" : "button";
    if (item.base) item.el.setAttribute("class", node.k);
    if (node.k === "table") {
      const row = document.createElement("tr"), head = document.createElement("thead");
      for (const h of node.p.heads) { const th = document.createElement("th"); th.scope = "col"; th.textContent = h; row.append(th); }
      head.append(row); item.box = document.createElement("tbody"); item.el.append(head, item.box);
    }
    if (node.k === "cell") item.el.dataset.label = node.p.label;
    if (node.k === "alert" || node.k === "flash") item.el.setAttribute("role", node.k === "alert" ? "alert" : "status");
    if (node.k === "hidden") item.el.type = "hidden";
    if (node.k === "video") { item.el.playsInline = true; if (node.p.silent) { item.el.muted = item.el.loop = item.el.autoplay = true; item.el.dataset.quiet = ""; } else item.el.controls = true; }
    if (node.k === "form") item.el.addEventListener("submit", (e) => { e.preventDefault(); if (item.ask && !confirm(item.ask)) return; fire(item, "send", Object.fromEntries(new FormData(item.el, e.submitter))); });
    for (const on of node.on) {
      if (node.k === "el" || on === "moved") { item.el.addEventListener("yumiscript-" + on, (e) => fire(item, on, e.detail)); continue; }
      if (on === "press") item.el.addEventListener("click", () => fire(item, "press", null));
      if (on === "input") item.input.addEventListener("input", () => { if (item.input.dataset.groups) grouped(item.input); fire(item, "input", item.input.value); });
      if (on === "enter") item.input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); fire(item, "enter", null); } });
      if (on === "change") item.input.addEventListener(node.k === "slider" ? "input" : "change", () => fire(item, "change", node.k === "toggle" ? item.input.checked : node.k === "slider" ? Number(item.input.value) : item.input.value));
      if (on === "file") item.input.addEventListener("change", () => { const f = item.input.files[0]; if (!f) return; const r = new FileReader(); r.onload = () => { item.input.value = ""; fire(item, "file", { name: f.name, data: r.result.slice(r.result.indexOf(",") + 1) }); }; r.readAsDataURL(f); });
      if (on === "close") item.el.addEventListener("cancel", (e) => { e.preventDefault(); fire(item, "close", null); });
    }
    if (/^(link|link_to|skip)$/.test(node.k)) item.el.addEventListener("click", (e) => { e.preventDefault(); outside(item.el.href); });
    set(item, node.p);
    for (const c of node.c) add(item, c);
    if (node.k === "dialog") queueMicrotask(() => { if (item.el.isConnected && !item.el.open) item.el.showModal(); });
    return item;
  }
  function add(item, node) { const kid = make(node, item); item.kids.push(kid); (item.box || item.el).append(kid.el); }

  function set(item, props) {
    const el = item.el;
    for (const [name, v] of Object.entries(props)) {
      if (name === "class" || name === "names") { item[name] = v; el.setAttribute("class", [item.base, item.names, item.class].filter(Boolean).join(" ")); }
      else if (name === "a") { for (const k in item.a || {}) if (!(k in v)) el.removeAttribute(k); for (const k in v) el.setAttribute(k, k === "src" ? asset(v[k]) : v[k]); item.a = v; }
      else if (name === "data") for (const [k, x] of Object.entries(v || {})) el.dataset[k] = x;
      else if (name === "follow") { followers.add(item); item.jump = true; }
      else if (item.kind === "main_button" && name === "busy") { item.busy = v; if (!tg) el.disabled = v; }
      else if (item.kind === "main_button" && name === "shown") { item.shown = v; if (!tg) el.hidden = !v; }
      else if (name === "id") { (item.input || el).id = v || ""; }
      else if (name === "name") (item.input || el).name = v;
      else if (name === "problem") { if (!item.wrong) item.el.append(item.wrong = document.createElement("p")); item.wrong.className = "problem"; item.wrong.textContent = v || ""; item.input.setAttribute("aria-invalid", String(Boolean(v))); }
      else if (name === "required") item.input.required = v;
      else if (name === "max" || name === "min") item.input.setAttribute(name + "length", v);
      else if (name === "hint") item.input.placeholder = v || "";
      else if (name === "groups") { item.input.inputMode = "numeric"; item.input.dataset.groups = v; }
      else if (name === "complete") item.input.autocomplete = v;
      else if (name === "kind") { if (item.input) item.input.type = v; }
      else if (name === "quiet") item.name.className = v ? "unseen" : "";
      else if (name === "current") { if (v) el.setAttribute("aria-current", "page"); else el.removeAttribute("aria-current"); }
      else if (name === "lines" && item.kind === "icon") el.firstChild.setAttribute("d", v);
      else if (name === "drawn") el.firstChild.setAttribute("pathLength", "1");
      else if (name === "start") el.start = v;
      else if (name === "text") (item.name || el).textContent = signs(v);
      else if (name === "send") item.input.dataset.send = v;
      else if (name === "enabled") el.disabled = !v;
      else if (name === "hidden") item.input.type = v ? "password" : "text";
      else if (name === "lines") item.input.rows = v;
      else if (name === "options" && item.kind === "field") { let l = item.list; if (!l) { l = item.list = document.createElement("datalist"); l.id = "list" + Math.random().toString(36).slice(2); item.input.setAttribute("list", l.id); item.el.append(l); } l.replaceChildren(...(v || []).map((t) => new Option("", t))); }
      else if (name === "options") item.input.replaceChildren(...v.map((t) => (Array.isArray(t) ? new Option(t[1], t[0]) : new Option(t, t))));
      else if (name === "low" || name === "high") item.input[name === "low" ? "min" : "max"] = v;
      else if (name === "step") item.input.step = v;
      else if (name === "kinds") item.input.accept = v;
      else if (name === "address") { if (item.kind === "form") item.address = v; else if (item.kind === "embed") el.dataset.later = v; else if (!/^(picture|video)$/.test(item.kind)) el.href = v; else el.src = asset(v); }
      else if (name === "mute") { el.setAttribute("aria-hidden", "true"); el.inert = true; }
      else if (name === "label") { if (item.kind === "picture") el.alt = v; else if (item.kind === "embed") el.title = v; else if (/^(tap|button|link|link_to|submit|region|menu|video)$/.test(item.kind)) { if (v) el.setAttribute("aria-label", v); } else if (v) { el.setAttribute("role", "img"); el.setAttribute("aria-label", v); } }
      else if (name === "value" && item.kind === "toggle") item.input.checked = v;
      else if (name === "value" && item.input) { if (item.input.value !== v) item.input.value = v; }
      else if (name === "value") el.value = v;
      else item[name] = v;
    }
    if (item.kind === "canvas") draw2(item);
    if (item.kind === "scene") draw3(item);
    if (tg && /^(main|back)_button$/.test(item.kind)) el.hidden = true;
  }

  const grouped = (el) => { const digits = el.value.replace(/[^0-9]/g, "").slice(0, 19); el.value = digits.replace(new RegExp(`(.{${Number(el.dataset.groups)}})`, "g"), "$1 ").trim(); };
  // bring the kids into a new order: [old index, or -1 for the next of `fresh`].  Only what is out of place is moved, and a field keeps its cursor
  function order(item, places, fresh) {
    const old = item.kids, active = document.activeElement, at = active && "selectionStart" in active ? [active.selectionStart, active.selectionEnd] : null;
    let next = 0;
    item.kids = places.map((from) => (from >= 0 ? old[from] : make(fresh[next++], item)));
    for (const kid of old) if (!item.kids.includes(kid)) kid.el.remove();
    const box = item.box || item.el;
    let here = box.firstChild;
    for (const kid of item.kids) { if (kid.el === here) here = here.nextSibling; else box.insertBefore(kid.el, here); }
    if (active && active !== document.activeElement && active.isConnected) { active.focus({ preventScroll: true }); if (at) try { active.setSelectionRange(...at); } catch (e) { /* not a text */ } }
  }

  // ---------------------------------------------------------------- pictures: every field of every shape is one float of a packed text (rt/draw.yus), a text field is a place in `texts`
  function unpack(text) {
    const raw = atob(text), bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    return new Float32Array(bytes.buffer, 0, raw.length >> 2);
  }
  // the drawing size of the element is the size on the screen in real pixels, so that a picture is sharp; the program counts in its own units.  A phone has up to three real pixels for one:
  // while a program draws all the time and the pictures come too slowly, it gets fewer (never fewer than one).  When even one does not help, the pixels were not the reason, and they come back
  let sharp = 0, before = null, settled = false;
  const pace = [], full = () => Math.min(3, window.devicePixelRatio || 1);
  function measure(gap) {
    if (settled || gap <= 0 || gap > 250) return;
    if (pace.push(gap) < 45) return;
    const middle = pace.sort((a, b) => a - b)[22], now = sharp || full();
    pace.length = 0;
    if (middle > 21 && now > 1) { before = before || { middle, sharp: now }; sharp = Math.max(1, now * 0.7); }
    else { if (before && middle > before.middle * 0.92) { sharp = before.sharp; settled = true; } before = null; }
    stats.sharp = sharp || full();
  }
  function fit(item) {
    // fill: as large as the place and the height of the window allow, in the same proportions; the program still counts in its own units
    const el = item.el, wide = item.fill && el.parentElement ? Math.max(80, Math.min(el.parentElement.clientWidth - (parseFloat(getComputedStyle(el.parentElement).paddingLeft) || 0) * 2, (innerHeight - 110) * item.width / item.height)) : item.width, ratio = (sharp || full()) * wide / item.width;
    if (el.width !== Math.round(item.width * ratio)) el.width = Math.round(item.width * ratio);
    if (el.height !== Math.round(item.height * ratio)) el.height = Math.round(item.height * ratio);
    el.style.width = wide + "px"; if (item.fill) el.style.margin = "0 auto";
    el.dataset.unit = item.width;
    return ratio;
  }

  // ---------------------------------------------------------------- 2D: Shape(kind, x, y, w, h, color, text, picture, size, turn, alpha)
  function draw2(item) {
    if (item.shapes === undefined) return;
    const ratio = fit(item), g = item.el.getContext("2d"), f = unpack(item.shapes), t = item.texts;
    g.setTransform(ratio, 0, 0, ratio, 0, 0);
    g.imageSmoothingEnabled = false;
    g.globalAlpha = 1;
    g.fillStyle = Array.isArray(item.background) ? fall(g, item.background, 0, item.height) : item.background; g.fillRect(0, 0, item.width, item.height);
    // the camera: it glides to the shape that it follows and stays inside of the world
    let left = 0, top = 0; const cam = item.camera;
    if (cam) {
      const now = performance.now(), to = [0, 1].map((k) => { const seen = k ? item.height : item.width, all = cam[2 + k]; return all && all <= seen ? (all - seen) / 2 : Math.max(0, Math.min((all || 1e9) - seen, cam[k] - seen / 2)); }), old = item.eye, k = old && now - item.seen < 500 && Math.hypot(to[0] - old[0], to[1] - old[1]) < item.width ? 1 - Math.exp((item.seen - now) / 90) : 1;
      item.eye = old ? [old[0] + (to[0] - old[0]) * k, old[1] + (to[1] - old[1]) * k] : to; item.seen = now; [left, top] = item.eye.map((v) => Math.round(v * ratio) / ratio);
    }
    eyes.set(item.el, [left, top]);
    for (const [share, shapes, texts] of item.far || []) { g.setTransform(ratio, 0, 0, ratio, -left * share * ratio, -top * share * ratio); figures(g, unpack(shapes), texts, ratio, true); }
    g.setTransform(ratio, 0, 0, ratio, -left * ratio, -top * ratio); figures(g, f, t, ratio, Boolean(item.fill || cam));
    if (window.YumiScriptMore && YumiScriptMore.over) { g.globalAlpha = 1; YumiScriptMore.over(g); }
  }
  // two colours (or more) are a run of colours from above to below
  const eyes = new WeakMap(), paths = new Map(), fall = (g, all, from, to) => { const run = g.createLinearGradient(0, from, 0, to); all.forEach((c, i) => run.addColorStop(i / Math.max(1, all.length - 1), c)); return run; };
  function figures(g, f, t, ratio, snap) {
    let color = "", many = null;
    for (let i = 0; i + 10 < f.length; i += 11) {
      const kind = f[i], x = f[i + 1], y = f[i + 2], w = f[i + 3], h = f[i + 4], size = f[i + 8], turn = f[i + 9];
      if (kind !== 5 && t[f[i + 5]] !== color) { color = t[f[i + 5]]; many = color.includes(" #") ? color.split(" ") : null; if (!many) g.fillStyle = color; }
      g.globalAlpha = Math.max(0, Math.min(1, f[i + 10]));
      let left = x, top = y;
      if (turn) { const mx = kind === 2 ? x : x + w / 2, my = kind === 2 ? y : y + h / 2; g.save(); g.translate(mx, my); g.rotate(turn); left = x - mx; top = y - my; }
      if (many && kind !== 3) g.fillStyle = kind === 2 ? fall(g, many, top - w / 2, top + w / 2) : fall(g, many, top, top + (kind === 4 ? size : h));
      if (kind === 1) { if (size) { g.beginPath(); g.roundRect(left, top, w, h, size); g.fill(); } else if (snap && !turn) { const a = Math.round(left * ratio) / ratio, b = Math.round(top * ratio) / ratio; g.fillRect(a, b, Math.round((left + w) * ratio) / ratio - a, Math.round((top + h) * ratio) / ratio - b); } else g.fillRect(left, top, w, h); }
      else if (kind === 2) { g.beginPath(); g.arc(left, top, w / 2, 0, 7); g.fill(); }
      else if (kind === 3) { g.strokeStyle = color; g.lineWidth = size; g.lineCap = "round"; g.beginPath(); g.moveTo(left, top); g.lineTo(left + w, top + h); g.stroke(); }
      else if (kind === 4) { g.font = "600 " + size + "px " + (getComputedStyle(document.body).fontFamily || "sans-serif"); g.textBaseline = "top"; g.textAlign = t[f[i + 7]]; g.fillText(t[f[i + 6]], left, top); }
      else if (kind === 6) { const d = t[f[i + 6]]; if (!paths.has(d)) paths.set(d, new Path2D(d)); g.save(); g.translate(left + (w < 0 ? -w : 0), top + (h < 0 ? -h : 0)); g.scale(w / 24, h / 24); if (many) g.fillStyle = fall(g, many, 0, 24); g.fill(paths.get(d)); g.restore(); }
      else if (kind === 5) {
        const picture = textures.get(t[f[i + 7]]);
        // a negative width or height shows the picture mirrored
        if (picture && picture.width) { g.imageSmoothingEnabled = picture.width > Math.abs(w) * ratio; if (w < 0 || h < 0) { g.save(); g.translate(left + (w < 0 ? -w : 0), top + (h < 0 ? -h : 0)); g.scale(w < 0 ? -1 : 1, h < 0 ? -1 : 1); g.drawImage(picture, 0, 0, Math.abs(w), Math.abs(h)); g.restore(); } else g.drawImage(picture, left, top, w, h); }
      }
      if (turn) g.restore();
    }
  }
  function texture(name, w, h, colors) {
    const c = document.createElement("canvas"); c.width = w; c.height = h;
    const g = c.getContext("2d");
    colors.forEach((color, i) => { if (color) { g.fillStyle = color; g.fillRect(i % w, Math.floor(i / w), 1, 1); } });
    textures.set(name, c);
  }
  function image(name, address) {
    const p = new Image();
    p.onload = () => { textures.set(name, p); const all = (item) => { if (item.kind === "canvas") draw2(item); if (item.kind === "scene") { if (item.gl) item.gl.made.delete(name); if (item.space) item.space.forget(name); draw3(item); } item.kids.forEach(all); }; if (root) all(root); };
    p.src = asset(address);
  }

  // ---------------------------------------------------------------- 3D: column-major 4x4 matrices, one program, cubes
  const mul = (a, b) => { const o = new Float32Array(16); for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) { let s = 0; for (let k = 0; k < 4; k++) s += a[k * 4 + r] * b[c * 4 + k]; o[c * 4 + r] = s; } return o; };
  const norm = (v) => { const l = Math.hypot(...v) || 1; return v.map((x) => x / l); };
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  function camera(cam, aspect) {
    const z = norm(cam.at.map((v, i) => v - cam.to[i])), x = norm(cross([0, 1, 0], z)), y = cross(z, x), f = 1 / Math.tan((cam.angle || 60) * Math.PI / 360), n = 0.05, far = 500;
    const view = [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, cam.at), -dot(y, cam.at), -dot(z, cam.at), 1];
    return mul([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + n) / (n - far), -1, 0, 0, 2 * far * n / (n - far), 0], view);
  }
  function turned([a, b, c]) {
    const [sa, ca, sb, cb, sc, cc] = [Math.sin(a), Math.cos(a), Math.sin(b), Math.cos(b), Math.sin(c), Math.cos(c)];
    const X = [1, 0, 0, 0, 0, ca, sa, 0, 0, -sa, ca, 0, 0, 0, 0, 1], Y = [cb, 0, -sb, 0, 0, 1, 0, 0, sb, 0, cb, 0, 0, 0, 0, 1], Z = [cc, sc, 0, 0, -sc, cc, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
    return mul(Y, mul(X, Z));
  }
  function open3(item) {
    const g = item.el.getContext("webgl", { antialias: true, preserveDrawingBuffer: true });
    if (!g) return null;
    const shader = (type, src) => { const s = g.createShader(type); g.shaderSource(s, src); g.compileShader(s); if (!g.getShaderParameter(s, g.COMPILE_STATUS)) throw new Error(g.getShaderInfoLog(s)); return s; };
    const p = g.createProgram();
    g.attachShader(p, shader(g.VERTEX_SHADER, "attribute vec3 p,n;attribute vec2 t;uniform mat4 vp,m;uniform vec3 s,eye;varying vec3 vn;varying vec2 vt;varying float far;void main(){vn=mat3(m)*(n/s);vt=t;vec4 w=m*vec4(p*s,1.);far=distance(w.xyz,eye);gl_Position=vp*w;}"));
    g.attachShader(p, shader(g.FRAGMENT_SHADER, "precision mediump float;varying vec3 vn;varying vec2 vt;varying float far;uniform vec3 light,color,back;uniform float glow,fog;uniform sampler2D tex;void main(){vec3 n=normalize(vn);float d=max(dot(n,light),0.);float a=.3+.12*n.y;vec3 c=texture2D(tex,vt).rgb*color*mix(a+.7*d,1.,glow);gl_FragColor=vec4(mix(c,back,fog>0.?clamp((far-fog*.45)/(fog*.55),0.,1.):0.),1.);}"));
    g.linkProgram(p); g.useProgram(p);
    const data = [];
    for (const [n, u, v] of [[[1, 0, 0], [0, 0, -1], [0, 1, 0]], [[-1, 0, 0], [0, 0, 1], [0, 1, 0]], [[0, 1, 0], [1, 0, 0], [0, 0, -1]], [[0, -1, 0], [1, 0, 0], [0, 0, 1]], [[0, 0, 1], [1, 0, 0], [0, 1, 0]], [[0, 0, -1], [-1, 0, 0], [0, 1, 0]]])
      for (const [a, b] of [[0, 0], [1, 0], [1, 1], [0, 0], [1, 1], [0, 1]]) data.push(...n.map((c, i) => (c + u[i] * (2 * a - 1) + v[i] * (2 * b - 1)) / 2), ...n, a, 1 - b);
    const round = (u, v) => { const a = u * 2 * Math.PI, b = v * Math.PI, n = [Math.sin(b) * Math.sin(a), Math.cos(b), Math.sin(b) * Math.cos(a)]; return [...n.map((c) => c / 2), ...n, u, v]; };
    for (let i = 0; i < 24; i++) for (let k = 0; k < 16; k++) for (const [a, b] of [[0, 0], [0, 1], [1, 1], [0, 0], [1, 1], [1, 0]]) data.push(...round((i + a) / 24, (k + b) / 16));
    g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer()); g.bufferData(g.ARRAY_BUFFER, new Float32Array(data), g.STATIC_DRAW);
    [["p", 3, 0], ["n", 3, 12], ["t", 2, 24]].forEach(([name, size, at]) => { const l = g.getAttribLocation(p, name); g.enableVertexAttribArray(l); g.vertexAttribPointer(l, size, g.FLOAT, false, 32, at); });
    g.enable(g.DEPTH_TEST);
    const u = (name) => g.getUniformLocation(p, name);
    return { g, vp: u("vp"), m: u("m"), light: u("light"), color: u("color"), size: u("s"), eye: u("eye"), back: u("back"), glow: u("glow"), fog: u("fog"), made: new Map() };
  }
  const colors = new Map();
  // any colour of a style: the 2D context reads it
  function rgb(c) {
    if (!colors.has(c)) { const g = document.createElement("canvas").getContext("2d", { willReadFrequently: true }); g.fillStyle = c; g.fillRect(0, 0, 1, 1); colors.set(c, [...g.getImageData(0, 0, 1, 1).data].slice(0, 3).map((v) => v / 255)); }
    return colors.get(c);
  }
  // Solid(kind, x, y, z, w, h, d, turn_x, turn_y, turn_z, color, picture, glow, shine, metal, corner, play).  A scene with shadows is drawn by selfhost/ui/more_space.js
  function draw3(item) {
    if (item.shapes === undefined) return;
    fit(item);
    if (item.real && item.gl === undefined && window.YumiScriptMore && YumiScriptMore.scene && YumiScriptMore.scene(item, unpack(item.shapes), textures, () => draw3(item))) return;
    if (item.gl === undefined) item.gl = open3(item);                    // asked once: a browser without WebGL would answer no at every frame, and slowly
    if (!item.gl && item.told !== item.el.width) {
      item.told = item.el.width;
      const g = item.el.getContext("2d");
      if (g) { g.fillStyle = item.background; g.fillRect(0, 0, item.el.width, item.el.height); g.fillStyle = rgb(item.background)[1] > 128 ? "#000" : "#fff"; g.font = "16px sans-serif"; g.textAlign = "center"; g.fillText("This browser shows no 3D (WebGL)", item.el.width / 2, item.el.height / 2); }
    }
    const s = item.gl;
    if (!s) return;
    const g = s.g, f = unpack(item.shapes), t = item.texts, back = rgb(item.background);
    g.viewport(0, 0, item.el.width, item.el.height);
    g.clearColor(...back, 1); g.clear(g.COLOR_BUFFER_BIT | g.DEPTH_BUFFER_BIT);
    g.uniformMatrix4fv(s.vp, false, camera(item.camera, item.width / item.height));
    g.uniform3fv(s.light, norm(item.light)); g.uniform3fv(s.eye, item.camera.at); g.uniform3fv(s.back, back); g.uniform1f(s.fog, item.fog || 0);
    let bound = null;
    for (let i = 0; i + 16 < f.length; i += 17) {
      const name = t[f[i + 11]];
      if (name !== bound) {
        bound = name;
        if (!s.made.has(name)) {
          g.bindTexture(g.TEXTURE_2D, s.made.set(name, g.createTexture()).get(name));
          if (textures.has(name)) g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, g.RGBA, g.UNSIGNED_BYTE, textures.get(name));
          else g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, 1, 1, 0, g.RGBA, g.UNSIGNED_BYTE, new Uint8Array([255, 255, 255, 255]));
          for (const [k, v] of [[g.TEXTURE_MIN_FILTER, g.NEAREST], [g.TEXTURE_MAG_FILTER, g.NEAREST], [g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE], [g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE]]) g.texParameteri(g.TEXTURE_2D, k, v);
        } else g.bindTexture(g.TEXTURE_2D, s.made.get(name));
      }
      const m = turned([f[i + 7], f[i + 8], f[i + 9]]);
      m[12] = f[i + 1]; m[13] = f[i + 2]; m[14] = f[i + 3];
      g.uniformMatrix4fv(s.m, false, m);
      g.uniform3f(s.size, f[i + 4] || 1e-6, f[i + 5] || 1e-6, f[i + 6] || 1e-6);
      g.uniform3fv(s.color, rgb(t[f[i + 10]]));
      g.uniform1f(s.glow, f[i + 12]);
      if (f[i] === 2) g.drawArrays(g.TRIANGLES, 36, 2304); else g.drawArrays(g.TRIANGLES, 0, 36);
    }
  }

  // ---------------------------------------------------------------- what a program asks for
  const timers = new Map();
  let PREFIX = "yumiscript:" + location.pathname + ":";
  const asset = (address) => address.startsWith("assets/") && pictures[address.slice(7)] || address;
  let outside = (address) => { if (/^http/.test(location.origin) && new URL(address).origin === location.origin) location.assign(address); else window.open(address, "_blank", "noopener"); }, pictures = {};
  function notice(text) {
    let box = document.getElementById("yumiscript-notices");
    if (!box) { box = document.createElement("div"); box.id = "yumiscript-notices"; box.setAttribute("role", "status"); }
    (document.querySelector("dialog[open]") || document.body).append(box);
    const p = document.createElement("p"); p.textContent = text; box.append(p);
    setTimeout(() => p.remove(), 4000);
  }
  // in an Android package the two classes around the page do what a page cannot (selfhost/cli/android_code.yus); they answer "ok" or "no"
  let system = null;
  const android = () => { system = (what, first, rest) => window.prompt("yumiscript-" + what, first.replace(/\n/g, " ") + "\n" + rest) === "ok"; };
  async function notify(title, text) {
    if (system) { if (!system("notify", title, text)) notice(title + ": " + text); return; }
    try { if ("Notification" in window && (Notification.permission !== "default" || !navigator.userActivation || navigator.userActivation.hasBeenActive) && (Notification.permission === "granted" || await Notification.requestPermission() === "granted")) { new Notification(title, { body: text }); return; } } catch (e) { /* not allowed here */ }
    notice(title + ": " + text);
  }
  function copy(text) {
    const t = document.createElement("textarea"); t.value = text; t.style.cssText = "position:fixed;opacity:0";
    const active = document.activeElement; (document.querySelector("dialog[open]") || document.body).append(t); t.select();
    let done = false; try { done = document.execCommand("copy"); } catch (e) { /* below */ }
    t.remove(); if (active) active.focus({ preventScroll: true });
    if (!done && navigator.clipboard) navigator.clipboard.writeText(text).catch(() => notice("The text could not be copied"));
  }
  function save(name, data) { if (system) { if (!system("save", name, data)) notice("The file could not be saved"); return; } const a = document.createElement("a"); a.download = name; a.href = "data:application/octet-stream;base64," + data; document.body.append(a); a.click(); a.remove(); }
  async function answer(id, q) {
    let v;
    try { const r = await fetch(q.address, { method: q.method, body: q.body, headers: q.headers, cache: "no-store" }); v = { status: r.status, headers: Object.fromEntries(r.headers), body: await r.text(), error: "" }; }
    catch (e) { v = { status: 0, headers: {}, body: "", error: String(e && e.message || e) }; }
    push({ on: "answer", id, v });
  }
  const here = () => { try { return decodeURIComponent(location.hash.slice(1)); } catch (e) { return ""; } };
  let place = here();
  addEventListener("hashchange", () => { if (send && here() !== place) { place = here(); turning = changing; push({ on: "go", v: place }); turning = false; } });

  // ---------------------------------------------------------------- a live connection (ui.connect): the program decides what is sent again and when to connect again
  const sockets = new Map();
  let online = false;
  function leave(id) { const s = sockets.get(id); sockets.delete(id); if (s) s.close(); }
  function connect(id, address) {
    leave(id);
    if (!online) {
      online = true;
      const again = () => push({ on: "socket", id: 0, v: { what: "online", text: "", code: 0 } });
      addEventListener("online", again);
      document.addEventListener("visibilitychange", () => { if (!document.hidden) again(); });
    }
    let s = null;
    try { s = new WebSocket(new URL(address, location.href).href.replace(/^http/, "ws")); } catch (e) { setTimeout(() => push({ on: "socket", id, v: { what: "close", text: String(e.message), code: 1006 } })); return; }
    sockets.set(id, s);
    const tell = (what, text, code) => { if (sockets.get(id) === s) push({ on: "socket", id, v: { what, text, code } }); };
    s.onopen = () => tell("open", s.extensions, 0);
    s.onmessage = (e) => { if (typeof e.data === "string") tell("text", e.data, 0); };
    s.onclose = (e) => { tell("close", e.reason, e.code); if (sockets.get(id) === s) sockets.delete(id); };
  }

  // ---------------------------------------------------------------- a Telegram Mini App: its colours, its two buttons, its vibration.  Outside Telegram `tg` is null
  const tg = window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData ? window.Telegram.WebApp : null;
  const COLORS = { bg_color: "background", secondary_bg_color: "surface", text_color: "text", hint_color: "muted", button_color: "accent", button_text_color: "on_accent" };
  const ask = (what, ...rest) => { try { if (tg[what]) tg[what](...rest); } catch (e) { /* an older Telegram does not know it */ } };
  let bright = {}, dark = null;
  const system_dark = matchMedia("(prefers-color-scheme:dark)");
  function look() {
    const root = document.documentElement, night = tg ? tg.colorScheme === "dark" : system_dark.matches, all = { ...(night && dark ? dark : bright) };
    if (dark) { root.dataset.theme = night ? "dark" : "light"; root.style.colorScheme = root.dataset.theme; }
    else { const [r, g, b] = rgb(all.background); root.style.colorScheme = r * 3 + g * 6 + b < 1100 ? "dark" : "light"; }   // the browser's own lists, calendars and bars follow the page
    if (tg) {
      const given = tg.themeParams || {};
      for (const [from, to] of Object.entries(COLORS)) if (/^#[0-9a-fA-F]{6}$/.test(given[from] || "")) all[to] = given[from];
      if (/^#[0-9a-fA-F]{6}$/.test(all.background)) { ask("setBackgroundColor", all.background); ask("setHeaderColor", /^#[0-9a-fA-F]{6}$/.test(all.surface) ? all.surface : all.background); }
    }
    for (const [k, v] of Object.entries(all)) root.style.setProperty("--" + k, k === "radius" || k === "space" ? v + "px" : v);
  }
  let pressed = {}, shown = "";
  function buttons() {
    const now = {}, walk = (item) => { if (/^(main|back)_button$/.test(item.kind)) now[item.kind] = item; item.kids.forEach(walk); };
    if (root) walk(root);
    pressed = now;
    const m = now.main_button, state = JSON.stringify([Boolean(now.back_button), m ? [m.el.textContent, m.shown, m.busy] : null]);
    if (state === shown) return;
    shown = state;
    const main = tg.MainButton, back = tg.BackButton;
    try {
      if (back) { if (now.back_button) back.show(); else back.hide(); }
      if (main && m) { main.setText(m.el.textContent); if (m.shown) main.show(); else main.hide(); if (m.busy) main.showProgress(); else main.hideProgress(); } else if (main) main.hide();
    } catch (e) { /* an older Telegram */ }
  }
  function haptic(kind) { const h = tg && tg.HapticFeedback; try { if (!h) return; if (/^(success|warning|error)$/.test(kind)) h.notificationOccurred(kind); else if (kind === "selection") h.selectionChanged(); else h.impactOccurred(kind); } catch (e) { /* an older Telegram */ } }
  function telegram() {
    system_dark.addEventListener("change", look);
    if (!tg) return;
    ask("expand");
    ask("onEvent", "themeChanged", look);
    try {
      if (tg.MainButton) tg.MainButton.onClick(() => { const m = pressed.main_button; if (m && !m.busy) fire(m, "press", null); });
      if (tg.BackButton) tg.BackButton.onClick(() => { if (pressed.back_button) fire(pressed.back_button, "press", null); });
    } catch (e) { /* an older Telegram */ }
  }

  // a list that stays at its end while new entries come, and does not jump when older ones are put above (ui.follow)
  const followers = new Set();
  function held() {
    const all = [];
    for (const item of followers) {
      const el = item.el;
      if (!el.isConnected) { if (item.placed) followers.delete(item); continue; }
      const low = el.getBoundingClientRect().bottom, at = [...el.children].filter((k) => k.getBoundingClientRect().top < low).pop();
      all.push([item, el.scrollHeight - el.scrollTop - el.clientHeight < 90, at, at ? at.getBoundingClientRect().top : 0]);
    }
    return all;
  }
  function settle(all) {
    for (const item of followers) if (item.jump) { item.jump = false; item.placed = true; item.el.scrollTop = item.el.scrollHeight; }
      else { const was = all.find((x) => x[0] === item); if (was) { if (was[1]) item.el.scrollTop = item.el.scrollHeight; else if (was[2] && was[2].isConnected) item.el.scrollTop += was[2].getBoundingClientRect().top - was[3]; } }
  }

  // ---------------------------------------------------------------- operations and events
  const sounds = new Map();
  function play(address, volume) {
    stats.sounds = (stats.sounds || 0) + 1;
    if (!sounds.has(address)) sounds.set(address, new Audio(asset(address)));
    const a = sounds.get(address).cloneNode(); a.volume = Math.max(0, Math.min(1, volume)); a.play().catch(() => {});
  }
  function sound(hertz, seconds, volume = 1) {
    stats.sounds = (stats.sounds || 0) + 1;
    if (!audio || audio.state !== "running") return;
    const o = audio.createOscillator(), v = audio.createGain();
    o.frequency.value = hertz; v.gain.setValueAtTime(0.08 * Math.max(0.001, volume), audio.currentTime); v.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + seconds);
    o.connect(v); v.connect(audio.destination); o.start(); o.stop(audio.currentTime + seconds);
    stats.played = (stats.played || 0) + 1;
  }
  // one place gives way to the next one with a movement (ui.page_change): the browser takes a picture first, what comes in the meantime waits for it
  let changing = false, turning = false, waiting = null;
  function apply(ops) {
    if (waiting) { waiting.push(...ops); return; }
    if (!changing || !(turning || ops.some(([op]) => op === "go"))) { change(ops); return; }
    waiting = [...ops];
    document.startViewTransition(() => { const all = waiting; waiting = null; change(all); });
  }
  function change(ops) {
    const places = followers.size ? held() : [];
    const find = (path) => path.reduce((item, i) => item.kids[i], root);
    for (const [op, a, b, c, d] of ops) {
      if (op === "set") set(find(a), b);
      else if (op === "add") add(find(a), b);
      else if (op === "cut") { const item = find(a); for (const kid of item.kids.splice(b)) kid.el.remove(); }
      else if (op === "new") {
        const old = find(a), fresh = make(b, old.up);
        if (old.up) old.up.kids[old.up.kids.indexOf(old)] = fresh; else root = fresh;
        old.el.replaceWith(fresh.el);
      } else if (op === "mount") { root = make(a, null); document.body.replaceChildren(root.el); }
      else if (op === "order") order(find(a), b, c);
      else if (op === "language") { if (a) document.documentElement.lang = a; }
      else if (op === "timer") timers.set(a, (c ? setInterval : setTimeout)(() => push({ on: "timer", id: a }), b * 1000));
      else if (op === "stop") { clearTimeout(timers.get(a)); clearInterval(timers.get(a)); timers.delete(a); }
      else if (op === "wake") requestAnimationFrame(() => setTimeout(() => push({ on: "wake" }), 0));
      else if (op === "fetch") answer(a, b);
      else if (op === "go") { place = a; location.hash = encodeURIComponent(a); scrollTo(0, 0); }
      else if (op === "back") history.back();
      else if (op === "keep") { try { localStorage.setItem(PREFIX + a, b); } catch (e) { notice("The data could not be saved"); } }
      else if (op === "copy") copy(a);
      else if (op === "notice") notice(a);
      else if (op === "notify") notify(a, b);
      else if (op === "save") save(a, b);
      else if (op === "css") rules.append(a);
      else if (op === "font") document.fonts.add(new FontFace(a, `url("${asset(b)}")`, { weight: c }));
      else if (op === "change") changing = document.startViewTransition && !matchMedia("(prefers-reduced-motion:reduce)").matches;
      else if (op === "socket") connect(a, b);
      else if (op === "socket_send") { const s = sockets.get(a); if (s && s.readyState === 1) s.send(b); }
      else if (op === "socket_end") leave(a);
      else if (op === "haptic") haptic(a);
      else if (op === "session") { try { if (b === null) sessionStorage.removeItem(PREFIX + a); else sessionStorage.setItem(PREFIX + a, b); } catch (e) { /* no storage here */ } }
      else if (op === "address") history.replaceState(null, "", a);
      else if (op === "focus") queueMicrotask(() => { const el = document.getElementById(a); if (el) el.focus(); })
      else if (op === "theme") { bright = a; dark = b || null; look(); }
      else if (op === "title") document.title = a;
      else if (op === "texture") texture(a, b, c, d);
      else if (op === "image") image(a, b);
      else if (op === "play") play(a, b);
      else if (op === "sound") sound(a, b, c);
      else if (window.YumiScriptMore && YumiScriptMore.ops[op]) YumiScriptMore.ops[op](a, b, c, d);
      else if (op === "loop") { looping = a; if (a) requestAnimationFrame(frame); }
    }
    if (followers.size) settle(places);
    if (tg) buttons();
  }
  // an event is answered before the next one is taken; a transport without `direct` may answer later (a remote program), then events wait in a queue
  function push(event) {
    if (event.on !== "frame") stats.events++;
    const now = () => { const t = performance.now(), r = send(event); const done = (ops) => { apply(ops); stats.spent += performance.now() - t; }; return r instanceof Promise ? r.then(done) : done(r); };
    if (send.direct && !queued && !(send.slow && event.on === "frame")) { try { now(); } catch (e) { failed(e); } return busy; }
    queued++;
    return (busy = busy.then(now).catch(failed).finally(() => { queued--; }));
  }
  function failed(e) { looping = false; const b = document.createElement("pre"); b.id = "yumiscript-error"; b.style.cssText = "margin:16px;padding:16px;background:#7a1212;color:#fff;white-space:pre-wrap;border-radius:8px"; b.textContent = String(e && e.message || e); document.body.prepend(b); }
  // a gamepad is the same keys: the stick and the cross are the arrows, the lower button is Space, the right one Enter, the others X and Y, start is Escape
  let pad = new Set();
  function gamepad() {
    const one = navigator.getGamepads && document.hasFocus() ? [...navigator.getGamepads()].find((x) => x && x.connected) : null; if (!one) { if (pad.size) pad = new Set(); return; }
    const now = new Set(), on = (i) => one.buttons[i] && one.buttons[i].pressed, [x, y] = one.axes;
    if (x < -0.4 || on(14)) now.add("Left"); if (x > 0.4 || on(15)) now.add("Right"); if (y < -0.4 || on(12)) now.add("Up"); if (y > 0.4 || on(13)) now.add("Down");
    ["Space", "Enter", "X", "Y"].forEach((k, i) => { if (on(i)) now.add(k); }); if (on(9)) now.add("Escape");
    for (const k of now) if (!pad.has(k)) tapped.add(k); pad = now;
  }
  async function frame(now) {
    if (!looping) return;
    const gap = now - (last || now), dt = Math.min(0.05, gap / 1000); last = now;
    measure(gap);
    gamepad();
    // away: the page was hidden (another tab, a locked phone); no pictures are asked for then, and the program stands still
    const event = { on: "frame", dt, away: gap > 1000, keys: [...new Set([...keys, ...tapped, ...pad])], fresh: [...tapped], x: pointer.x, y: pointer.y, down: pointer.down || pointer.touched, tapped: pointer.touched };
    tapped.clear(); pointer.touched = false;
    await push(event);
    stats.frames++;
    requestAnimationFrame(frame);
  }
  function start(transport, ops) {
    send = transport;
    // a page of a server has the shared style in its head; the rules of the program go through the CSSOM, which a strict content policy allows
    if (!document.head.querySelector("style")) { const base = document.createElement("style"); base.textContent = CSS; document.head.append(base); }
    try {
      const own = new CSSStyleSheet();
      document.adoptedStyleSheets = [...document.adoptedStyleSheets, own];
      rules = { append: (css) => { const s = new CSSStyleSheet(); s.replaceSync(css); for (const r of s.cssRules) own.insertRule(r.cssText, own.cssRules.length); } };
    } catch (e) { rules = document.createElement("style"); document.head.append(rules); }
    telegram();
    if (window.YumiScriptMore) { YumiScriptMore.host(push); YumiScriptMore.asset = asset; rules.append(YumiScriptMore.css || ""); }
    const unlock = () => { if (!audio && window.AudioContext) audio = new AudioContext(); if (audio && audio.state === "suspended") audio.resume().catch(() => {}); };
    addEventListener("keydown", (e) => { unlock(); if (looping && !/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) { const k = keyName(e); if (!e.repeat) tapped.add(k); keys.add(k); if (/^(Left|Right|Up|Down|Space)$/.test(k) && !/^(BUTTON|A)$/.test(e.target.tagName)) e.preventDefault(); } });
    addEventListener("keyup", (e) => keys.delete(keyName(e)));
    addEventListener("blur", () => { keys.clear(); pointer.down = false; });
    const point = (e) => { const c = e.target.closest && e.target.closest("canvas"); if (c) { const r = c.getBoundingClientRect(); const k = c.dataset.unit / r.width; pointer.x = (e.clientX - r.left) * k; pointer.y = (e.clientY - r.top) * k; const eye = eyes.get(c); if (eye) { pointer.x += eye[0]; pointer.y += eye[1]; } } return Boolean(c); };
    addEventListener("pointerdown", (e) => { unlock(); if (point(e)) pointer.down = pointer.touched = true; });
    addEventListener("pointermove", point);
    addEventListener("pointerup", () => { pointer.down = false; });
    addEventListener("pointercancel", () => { pointer.down = false; });
    apply(ops);
    document.documentElement.dataset.ready = "1";
    if (tg) ask("ready");
  }

  // ---------------------------------------------------------------- transports
  async function wasm(base64, files, name) {
    pictures = files || {};
    // the values that a served program keeps belong to the program, whatever address of it is open
    if (name) PREFIX = "yumiscript:" + name + ":";
    const saved = {}, session = {};
    try { for (let i = 0; i < sessionStorage.length; i++) { const k = sessionStorage.key(i); if (k.startsWith(PREFIX)) session[k.slice(PREFIX.length)] = sessionStorage.getItem(k); } } catch (e) { /* no storage here */ }
    try { for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); if (k.startsWith(PREFIX)) saved[k.slice(PREFIX.length)] = localStorage.getItem(k); } } catch (e) { /* no storage here */ }
    const t0 = performance.now(), raw = atob(base64), bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    let answer = null, problem = "";
    const text = new TextDecoder(), enc = new TextEncoder();
    const run = await YumiScriptHost.run(bytes, {
      args: ["app"],
      stdin: JSON.stringify({ saved, session, place, offset: -new Date().getTimezoneOffset(), address: location.pathname, screen: [innerWidth, innerHeight], telegram: tg ? tg.initData : "" }) + "\n",
      stdout: (c) => { if (c[0] === 0x1e) answer = text.decode(c.subarray(1)); else console.log(text.decode(c)); },
      stderr: (c) => { problem += text.decode(c); console.error(text.decode(c)); },
    });
    const take = () => { const a = answer; answer = null; if (a === null) throw new Error(problem || "the program gave no answer"); return JSON.parse(a); };
    const call = (event) => { problem = ""; run.feed(enc.encode(JSON.stringify(event) + "\n")); run.instance.exports.yumiscript_event(); return take(); };
    call.direct = true;
    start(call, take());
    stats.start = performance.now() - t0;
  }
  async function native() {
    const t0 = performance.now();
    // synchronous on purpose: with an asynchronous answer a fast typist's next key would meet a field that the program has already emptied (found by the test); the
    // program is on the same machine, and a slow handler stops the interface here exactly as it does in the WebAssembly build
    // Firefox forgets a click that comes while a synchronous request runs, and a program that moves asks at every frame: there a frame is asked for in the background,
    // and what the person does in these few milliseconds waits for it
    const slow = navigator.userAgent.includes("Firefox/"), ended = (words) => { throw new Error(words || "the program has ended"); };
    const later = async (event) => { const r = await fetch("event", { method: "POST", body: JSON.stringify(event) }); return r.ok ? r.json() : ended(await r.text()); };
    const call = (event) => { if (slow && event.on === "frame") return later(event); const r = new XMLHttpRequest(); r.open("POST", "event", false); r.send(JSON.stringify(event)); if (r.status !== 200) ended(r.responseText); return JSON.parse(r.responseText); };
    call.slow = slow;
    call.direct = true;
    outside = (address) => { fetch("open", { method: "POST", body: address }); };
    start(call, call({ on: "start", v: place, screen: [innerWidth, innerHeight], offset: -new Date().getTimezoneOffset() }));
    // the program says when work beside the interface has ended; what it has to show comes as the answer to an ordinary event, so nothing overtakes anything
    (async () => { for (;;) { const r = await fetch("wait", { cache: "no-store" }).catch(() => null); if (!r || !r.ok) return; push({ on: "wake" }); } })();
    stats.start = performance.now() - t0;
  }
  return { wasm, native, android, stats, failed };
})();
