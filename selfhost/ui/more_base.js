// What the pieces more_* of this directory share.  A page (or a program) gets it together with the pieces it uses, and nothing of it otherwise (selfhost/std/_ui_extras.yus).
// up(selector, f): f(element) for every such element, also for those that come later.  tell: an event for the program (its part has "on": {name: ...}).
// ops: what a program can ask for, name -> f(a, b, push).  answer(id, value): the answer to such a question
"use strict";
const YumiScriptMore = window.YumiScriptMore || (window.YumiScriptMore = (() => {
  const ups = [], done = new WeakMap(), ops = {};
  const one = (el, u) => { let s = done.get(el); if (!s) done.set(el, s = new Set()); if (!s.has(u)) { s.add(u); u[1](el); } };
  const scan = (root) => { if (root.nodeType === 1 || root === document) for (const u of ups) { if (root !== document && root.matches(u[0])) one(root, u); for (const el of root.querySelectorAll(u[0])) one(el, u); } };
  new MutationObserver((all) => { for (const m of all) for (const n of m.addedNodes) scan(n); }).observe(document, { childList: true, subtree: true });
  const loaded = (f) => (document.readyState === "loading" ? addEventListener("DOMContentLoaded", f) : f());
  let push = () => {};
  document.documentElement.classList.add("js");
  return {
    ops, up: (selector, f) => { const u = [selector, f]; ups.push(u); loaded(() => { for (const el of document.querySelectorAll(selector)) one(el, u); }); },
    tell: (el, name, value) => el.dispatchEvent(new CustomEvent("yumiscript-" + name, { detail: value })),
    host: (f) => { push = f; }, push: (e) => push(e), answer: (id, v) => push({ on: "answer", id, v }), again: (id) => push({ on: "timer", id }),
    // the browser asks its user for a device only when he has done something here, or has said yes before
    pressed: async (name) => {
      try { if ((await navigator.permissions.query({ name })).state === "granted") return; } catch (e) { /* not every browser tells it */ }
      if (navigator.userActivation && navigator.userActivation.hasBeenActive) return;
      await new Promise((go) => { for (const n of ["pointerup", "keyup"]) addEventListener(n, go, { once: true }); });
    },
    // a file or a recording as the program takes it
    file: async (blob, name) => { const b = new Uint8Array(await blob.arrayBuffer()); let s = ""; for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode(...b.subarray(i, i + 32768)); return { name, data: btoa(s), kind: blob.type }; },
  };
})());
