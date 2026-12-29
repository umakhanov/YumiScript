// The small script of a page that a server sends (selfhost/std/ui.yus, html).  Supplied by the toolchain.  Without it the page is complete: the menu stands open, everything
// is visible, a form is sent without a question.
"use strict";
(() => {
  const root = document.documentElement, sockets = new Map(), telegram = window.Telegram && window.Telegram.WebApp;
  let rules = null;
  if (telegram) { telegram.ready(); telegram.expand(); }

  // a piece of the page: parts that the server wrote, with their rules (through the CSSOM: a strict policy does not know them)
  function put(slot, piece) {
    if (piece.css) { if (!rules) { rules = new CSSStyleSheet(); document.adoptedStyleSheets = [...document.adoptedStyleSheets, rules]; } const s = new CSSStyleSheet(); s.replaceSync(piece.css); for (const r of s.cssRules) rules.insertRule(r.cssText, rules.cssRules.length); }
    const box = document.createElement("template"); box.innerHTML = piece.piece;
    const fresh = [...box.content.children];
    if (piece.mode === "replace") slot.replaceChildren(box.content); else if (piece.mode === "start") slot.prepend(box.content); else { slot.append(box.content); fall(slot); }
    fresh.forEach(wake);
  }
  function line(slot, text) {
    let piece = null;
    if (text.startsWith('{"piece":')) try { piece = JSON.parse(text); } catch (e) { /* a text that looks like one */ }
    if (piece) { put(slot, piece); return; }
    const p = document.createElement("p"); p.textContent = text; slot.append(p); fall(slot);
  }
  function fall(slot) { while (slot.children.length > 500) slot.firstElementChild.remove(); slot.scrollTop = slot.scrollHeight; }
  const lost = (slot) => { const p = document.createElement("p"); p.textContent = slot.dataset.lost || "No connection"; slot.replaceChildren(p); };
  async function ask(address, options, slot, form) {
    const headers = { "YumiScript-Piece": "1", ...options.headers };
    if (slot && slot.dataset.ticket === "telegram") headers.Authorization = "tma " + (telegram ? telegram.initData : "");
    const answer = await (form && window.YumiScriptMore && YumiScriptMore.send ? YumiScriptMore.send(address, { ...options, headers }, form) : fetch(address, { ...options, headers }));
    const text = await answer.text();
    try { const piece = JSON.parse(text); if (typeof piece.piece === "string") return piece; } catch (e) { /* below */ }
    if (answer.ok && answer.redirected) { location.href = answer.url; return null; }
    throw new Error(text.slice(0, 300) || String(answer.status));
  }
  // begin what the slots inside an element have to do
  function wake(el) {
    for (const slot of [...(el.matches(".slot") ? [el] : []), ...el.querySelectorAll(".slot")]) {
      const d = slot.dataset;
      const seen = (f) => { const eye = new IntersectionObserver((x) => { if (x.some((y) => y.isIntersecting)) { eye.disconnect(); f(); } }, { rootMargin: "200px" }); eye.observe(slot); };
      if (d.seen) seen(() => ask(d.seen, {}, slot).then((piece) => piece && put(slot, piece)).catch(() => lost(slot)));
      if (d.load) {
        let timer = 0, over = false;
        const load = () => ask(d.load, {}, slot).then((piece) => { if (piece) { put(slot, piece); if (piece.last) { over = true; clearInterval(timer); } } }).catch(() => lost(slot));
        load();
        if (d.again) { timer = setInterval(() => { if (!slot.isConnected || over) clearInterval(timer); else if (!document.hidden) load(); }, Number(d.again) * 1000); }
      }
      if (d.feed || d.stream) { const feed = new EventSource(d.feed || d.stream); if (d.stream) feed.onerror = () => feed.close(); feed.addEventListener(d.event || "message", (e) => { if (slot.isConnected) line(slot, e.data); else feed.close(); }); }
      if (d.socket) {
        const socket = new WebSocket(location.origin.replace(/^http/, "ws") + d.socket);
        sockets.set(slot.id, socket);
        socket.onmessage = (e) => { if (typeof e.data === "string") line(slot, e.data); };
        socket.onopen = () => { if (d.hello) socket.send(d.hello); };
        socket.onclose = () => { sockets.delete(slot.id); if (slot.isConnected) line(slot, d.lost || "No connection"); };
      }
    }
  }
  // what was typed goes, what was chosen stays: the next message goes to the same model
  const empty = (form) => { const kept = [...form.querySelectorAll("select,input[type=radio],input[type=checkbox],input[type=range]")].map((x) => [x, x.value, x.checked]); form.reset(); for (const [x, value, checked] of kept) { x.value = value; x.checked = checked; } };
  const fresh_marks = (form) => form.querySelectorAll("[data-once]").forEach((x) => { x.value = [...crypto.getRandomValues(new Uint8Array(12))].map((b) => b.toString(16).padStart(2, "0")).join(""); });
  function send(form, button) {
    const slot = document.getElementById(form.dataset.into), socket = sockets.get(form.dataset.into);
    if (!slot) return false;
    if (socket) {
      const field = form.querySelector("input:not([type=hidden]),textarea");
      if (field && field.value && socket.readyState === 1) { socket.send(field.value); field.value = ""; }
      return true;
    }
    const data = new FormData(form, button), get = form.getAttribute("method") === "get", to = form.getAttribute("action");
    const files = form.enctype === "multipart/form-data", body = files ? data : new URLSearchParams(data), said = form.querySelector(".said");
    form.querySelectorAll(".refused").forEach((x) => x.remove());
    ask(get ? to + "?" + body : to, get ? {} : { method: "POST", body }, null, files ? form : null).then((piece) => { if (piece) { put(slot, piece); if (piece.clear && !get) empty(form); fresh_marks(form); if (said) said.textContent = piece.say || ""; } })
      .catch((e) => { if (said) { said.textContent = e instanceof TypeError ? said.dataset.lost : e.message; return; } const p = document.createElement("p"); p.className = "alert refused"; p.setAttribute("role", "alert"); p.textContent = e instanceof TypeError ? slot.dataset.lost || "No connection" : e.message; form.append(p); });
    return true;
  }
  root.classList.add("js");
  const system_dark = matchMedia("(prefers-color-scheme:dark)");
  const choice = () => { try { return localStorage.getItem("yumiscript-theme"); } catch (e) { return null; } };
  const theme = () => { root.dataset.theme = choice() || (system_dark.matches ? "dark" : "light"); };
  if (document.querySelector(".theme-button")) {
    theme(); system_dark.addEventListener("change", theme);
    addEventListener("click", (e) => { if (!e.target.closest(".theme-button")) return; const next = root.dataset.theme === "dark" ? "light" : "dark"; root.dataset.theme = next; try { localStorage.setItem("yumiscript-theme", next); } catch (x) { /* for this page only */ } });
  }
  addEventListener("submit", (e) => { const q = e.target.dataset.ask; if (q && !confirm(q)) { e.preventDefault(); return; } if (e.target.dataset.into && send(e.target, e.submitter)) e.preventDefault(); });
  addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.target.dataset && e.target.dataset.send === "enter" && matchMedia("(hover:hover)").matches) { e.preventDefault(); if (e.target.value.trim()) e.target.form.requestSubmit(e.target.form.querySelector("[type=submit]")); } });
  let typing = 0;
  addEventListener("input", (e) => {
    const form = e.target.form;
    if (form && form.dataset.live && form.dataset.into) { clearTimeout(typing); typing = setTimeout(() => send(form, null), 200); }
    const n = Number(e.target.dataset.groups);
    if (n) e.target.value = e.target.value.replace(/[^0-9]/g, "").slice(0, 19).replace(new RegExp(`(.{${n}})`, "g"), "$1 ").trim();
  });
  addEventListener("DOMContentLoaded", () => {
    wake(document.body);
    const button = document.querySelector(".nav-toggle");
    const open = (on) => { root.classList.toggle("nav-open", on); button.setAttribute("aria-expanded", String(on)); };
    if (button) {
      button.addEventListener("click", () => open(!root.classList.contains("nav-open")));
      addEventListener("keydown", (e) => { if (e.key === "Escape" && root.classList.contains("nav-open")) { open(false); button.focus(); } });
    }
    const all = document.querySelectorAll(".appear");
    if (!window.IntersectionObserver) { all.forEach((el) => el.classList.add("in")); return; }
    const seen = new IntersectionObserver((list) => list.forEach((x) => { if (x.isIntersecting) { x.target.classList.add("in"); seen.unobserve(x.target); } }));
    all.forEach((el) => seen.observe(el));
  });
})();
