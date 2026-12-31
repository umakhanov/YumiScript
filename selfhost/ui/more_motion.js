// Movement of a page (selfhost/std/ui.yus, "movement").  Supplied by the toolchain, sent only with a page that asks for it, the same for a page of a server and for a program.
// The movement itself is CSS: without this script everything is visible and plays once when the page opens.  The script only holds back what is not in sight yet, ties
// movement to the scroll position and to the pointer, and counts.  Its own marks are data- attributes and custom properties, which a strict content policy allows.
"use strict";
(() => {
  const root = document.documentElement, calm = matchMedia("(prefers-reduced-motion:reduce)").matches, mouse = matchMedia("(hover:hover) and (pointer:fine)").matches;
  const clamp = (x) => Math.max(0, Math.min(1, x)), each = (el, what, act) => { if (el.matches(what)) act(el); el.querySelectorAll(what).forEach(act); };
  const known = new WeakSet(), rolls = new Set(), pins = new Set();
  let running = false, height = innerHeight, lowest = 0;

  // ---- what waits until it is in sight
  const free = (el) => { delete el.dataset.wait; };
  const seen = !calm && window.IntersectionObserver && new IntersectionObserver((list) => list.forEach((x) => {
    const el = x.target;
    if (x.isIntersecting) {
      free(el);
      if (el.dataset.count) count(el);
      if (el.tagName === "VIDEO") el.play().catch(() => {});
      if (!("again" in el.dataset) && el.tagName !== "VIDEO") seen.unobserve(el);
    } else if (el.tagName === "VIDEO") el.pause();
    else if (el.dataset.again === "start") { hold(el); for (const a of el.getAnimations({ subtree: true })) a.currentTime = 0; } else if ("again" in el.dataset) hold(el);
  }), { rootMargin: "0px 0px -5% 0px" });
  const hold = (el) => { el.dataset.wait = ""; };
  function later(el) {
    if (!seen) return;
    const r = el.getBoundingClientRect();
    if (r.top > height * 0.95) hold(el);
    seen.observe(el);
  }

  // ---- numbers that run up; the page holds the last one
  function count(el) {
    const last = Number(el.dataset.count), digits = Number(el.dataset.digits), long = Number(el.dataset.seconds) * 1000, whole = el.textContent, at = whole.search(/\d/);
    delete el.dataset.count;
    const shown = (n) => n.toFixed(digits).replace(/\B(?=(\d{3})+(?!\d))/g, el.dataset.split), tail = whole.slice(at + shown(last).length), t0 = performance.now();
    const step = (now) => { const t = clamp((now - t0) / long); el.textContent = t < 1 ? whole.slice(0, at) + shown(last * (1 - (1 - t) ** 4)) + tail : whole; if (t < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  }

  // ---- the scroll position.  Places are taken without the movement itself, so that nothing feeds on its own movement
  const top = (el) => { let y = 0; for (; el; el = el.offsetParent) y += el.offsetTop; return y; };
  function places() {
    height = innerHeight; lowest = Math.max(1, root.scrollHeight - height);
    for (const p of pins) { p.y = top(p.el); p.h = p.el.offsetHeight; }
    for (const r of rolls) {
      if (!r.el.isConnected) { rolls.delete(r); continue; }
      const pin = r.el.closest("[data-pin]");
      if (pin && r.how !== "bar") { r.from = top(pin); r.to = r.from + Math.max(1, pin.offsetHeight - height); } else {
        const y = top(r.el), h = r.el.offsetHeight;
        r.from = y - height; r.to = y + h; r.middle = Math.max(0, y + h / 2 - height / 2);
      }
    }
    wake();
  }
  function target(r, y) {
    if (r.how === "bar") return clamp(y / lowest);
    if (r.how === "slow") return (y - r.middle) * r.speed;
    const p = (y - r.from) / (r.to - r.from), end = (lowest - r.from) / (r.to - r.from);
    // what stands so low that the page ends before its middle is reached comes to its middle at the end of the page
    return clamp(end < 0.5 && !r.el.closest("[data-pin]") ? p * 0.5 / Math.max(end, 0.01) : p);
  }
  function step() {
    const y = scrollY; let moving = false;
    for (const r of rolls) {
      if (r.how !== "bar" && (y < r.from - height || y > r.to + height)) continue;
      const want = target(r, y), gap = want - r.now, small = r.how === "slow" ? 0.3 : 0.0008;
      if (r.now === null || Math.abs(gap) < small) { if (r.now === want) continue; r.now = want; } else { r.now += gap * 0.2; moving = true; }
      if (r.how === "slow") r.el.style.setProperty("--y", r.now.toFixed(1) + "px"); else r.el.style.setProperty("--p", r.now.toFixed(4));
    }
    for (const p of pins) if (p.kids.length) {
      const i = Math.min(p.kids.length - 1, Math.floor(clamp((y - p.y) / Math.max(1, p.h - height)) * p.kids.length));
      if (i !== p.at) { p.at = i; p.kids.forEach((kid, n) => { kid.dataset.scene = n < i ? "past" : n > i ? "next" : "now"; kid.inert = n !== i; }); }
    }
    running = moving;
    if (moving) requestAnimationFrame(step);
  }
  function wake() { if (!running) { running = true; requestAnimationFrame(step); } }

  // ---- the pointer
  if (mouse && !calm) {
    let over = null;
    addEventListener("pointermove", (e) => {
      const el = e.target.closest ? e.target.closest("[data-tilt]") : null;
      if (over && over !== el) { over.style.setProperty("--tx", "0deg"); over.style.setProperty("--ty", "0deg"); }
      over = el;
      if (el) {
        const r = el.getBoundingClientRect(), k = Number(el.dataset.tilt);
        el.style.setProperty("--ty", ((e.clientX - r.left) / r.width - 0.5) * k + "deg"); el.style.setProperty("--tx", (0.5 - (e.clientY - r.top) / r.height) * k + "deg");
      }
      for (const g of document.querySelectorAll("[data-glow]")) { const r = g.getBoundingClientRect(); if (r.bottom > 0 && r.top < height) { g.style.setProperty("--mx", e.clientX - r.left + "px"); g.style.setProperty("--my", e.clientY - r.top + "px"); } }
    }, { passive: true });
  }

  // ---- a button that comes a little towards the mouse
  function magnet(el) {
    if (!mouse || calm) return;
    const k = Number(el.dataset.magnet); let r = null;
    el.addEventListener("pointerenter", () => { r = el.getBoundingClientRect(); });
    el.addEventListener("pointermove", (e) => { if (r) el.style.translate = ((e.clientX - r.left - r.width / 2) * k).toFixed(1) + "px " + ((e.clientY - r.top - r.height / 2) * k).toFixed(1) + "px"; }, { passive: true });
    el.addEventListener("pointerleave", () => { r = null; el.style.translate = ""; });
  }

  // ---- a row that is turned by hand
  function carousel(box) {
    const row = box.querySelector(".turn"), names = box.dataset.turn.split("|"), bar = document.createElement("div");
    if (!row) return;
    bar.className = "turns";
    const go = (way) => { const one = row.firstElementChild, end = row.scrollWidth - row.clientWidth - 4; row.scrollTo({ left: way > 0 && row.scrollLeft >= end ? 0 : way < 0 && row.scrollLeft < 4 ? end : row.scrollLeft + way * (one.offsetWidth + parseFloat(getComputedStyle(row).columnGap || 0)), behavior: calm ? "auto" : "smooth" }); };
    [["‹", -1, names[0]], ["›", 1, names[1]]].forEach(([sign, way, name]) => { const b = document.createElement("button"); b.type = "button"; b.textContent = sign; b.setAttribute("aria-label", name); b.addEventListener("click", () => go(way)); bar.append(b); });
    box.append(bar);
    const seconds = Number(box.dataset.seconds);
    if (seconds && !calm) setInterval(() => { if (!document.hidden && !box.matches(":hover,:focus-within")) go(1); }, seconds * 1000);
  }

  // a program inside of the page is heavy: it is asked for when the page is ready and the reader is near
  const near = window.IntersectionObserver && new IntersectionObserver((list) => list.forEach((x) => { if (x.isIntersecting) { near.unobserve(x.target); x.target.src = x.target.dataset.later; } }), { rootMargin: "400px 0px" });
  const ready = new Promise((done) => { const soon = () => setTimeout(done, 200); if (document.readyState === "complete") soon(); else addEventListener("load", soon); });

  function begin(el) {
    if (el.nodeType !== 1) return;
    const once = (what, act) => each(el, what, (one) => { if (!known.has(one)) { known.add(one); act(one); } });
    once("[data-pin]", (one) => pins.add({ el: one, at: -1, kids: "scenes" in one.dataset ? [...one.firstElementChild.children] : [] }));
    once("[data-roll]", (one) => rolls.add({ el: one, how: one.dataset.roll, speed: Number(one.dataset.speed || 0), now: null }));
    once("[data-turn]", carousel); once("[data-magnet]", magnet);
    once("[data-later]", (one) => ready.then(() => { if (near) near.observe(one); else one.src = one.dataset.later; }));
    once(".mv:not([data-roll]),[data-count],video[data-quiet]", (one) => { if (calm && one.tagName === "VIDEO") { one.pause(); one.controls = true; } later(one); });
  }

  function open() {
    if (!calm) root.classList.add("moves");
    begin(document.body);
    if (calm) return;
    places();
    addEventListener("scroll", () => { wake(); if (scrollY >= lowest - 4) document.querySelectorAll("[data-wait]").forEach(free); }, { passive: true });
    addEventListener("resize", places); addEventListener("load", places);
    if (window.ResizeObserver) new ResizeObserver(places).observe(document.body);
    addEventListener("beforeprint", () => document.querySelectorAll("[data-wait]").forEach(free));
  }
  const watch = () => { open(); new MutationObserver((list) => { let some = false; for (const m of list) for (const el of m.addedNodes) if (el.nodeType === 1) { begin(el); some = true; } if (some && !calm) places(); }).observe(document.body, { childList: true, subtree: true }); };
  if (document.body && document.readyState !== "loading") watch(); else addEventListener("DOMContentLoaded", watch);
})();
