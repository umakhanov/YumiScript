// what a program asks the device for.  The browser asks its user first, and only after a press
(() => {
  const M = YumiScriptMore, failed = (e) => ({ error: e && e.code === 1 ? "refused" : String(e && e.message || e) });
  const tg = window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData ? window.Telegram.WebApp : null;
  M.ops.share = async (id, v) => {
    const given = {}; for (const k of ["title", "text", "url"]) if (v[k]) given[k] = v[k];
    try {
      if (tg && v.url && tg.openTelegramLink) { tg.openTelegramLink("https://t.me/share/url?url=" + encodeURIComponent(v.url) + "&text=" + encodeURIComponent(v.text)); return M.answer(id, "shared"); }
      if (navigator.share) { await navigator.share(given); return M.answer(id, "shared"); }
      await navigator.clipboard.writeText([v.text, v.url].filter(Boolean).join("\n")); M.answer(id, "copied");
    } catch (e) { M.answer(id, e.name === "AbortError" ? "closed" : "failed"); }
  };
  M.ops.position = async (id) => {
    if (!navigator.geolocation) return M.answer(id, { error: "not here" });
    await M.pressed("geolocation");
    navigator.geolocation.getCurrentPosition((p) => M.answer(id, { latitude: p.coords.latitude, longitude: p.coords.longitude, accuracy: p.coords.accuracy, error: "" }), (e) => M.answer(id, { latitude: 0, longitude: 0, accuracy: 0, ...failed(e) }), { enableHighAccuracy: true, timeout: 20000, maximumAge: 10000 });
  };
  M.ops.print = () => window.print();
  const keys = new Map();
  M.ops.shortcut = (id, wanted) => {
    const parts = wanted.toLowerCase().split("+"), key = parts.pop();
    keys.set(id, { ctrl: parts.includes("ctrl"), shift: parts.includes("shift"), alt: parts.includes("alt"), key });
  };
  addEventListener("keydown", (e) => {
    if (e.isComposing) return;
    const code = e.code.replace(/^(Key|Digit|Arrow)/, "").toLowerCase(), typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable;
    for (const [id, k] of keys) {
      // Ctrl is the command key of a Mac.  A bare letter is not taken from somebody who types
      if (k.ctrl !== (e.ctrlKey || e.metaKey) || k.alt !== e.altKey || (k.shift !== e.shiftKey && k.key.length > 0 && /^[a-z0-9]|^.{2,}/.test(k.key)) || (k.key !== code && k.key !== e.key.toLowerCase()) || (typing && !k.ctrl && !k.alt && k.key !== "escape")) continue;
      e.preventDefault(); M.again(id);
    }
  });
  let unsaved = false;
  M.ops.unsaved = (on) => { unsaved = on; };
  addEventListener("beforeunload", (e) => { if (unsaved) e.preventDefault(); });
  let told = 0;
  M.ops.screen = () => addEventListener("resize", () => { clearTimeout(told); told = setTimeout(() => M.push({ on: "screen", v: [innerWidth, innerHeight] }), 100); });
  M.ops.scroll = (name) => queueMicrotask(() => { const el = document.getElementById(name); if (el) el.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion:reduce)").matches ? "auto" : "smooth" }); });
})();
