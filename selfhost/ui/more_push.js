// ui.notices_button: messages of the site also when it is closed (web.notices).  The browser is asked after the press only; on an iPhone Apple lets only a site on the home screen do it, and
// the button says so
YumiScriptMore.up(".notices", (box) => {
  const b = box.querySelector("button"), out = box.querySelector("[role=status]"), ru = /^ru/i.test(document.documentElement.lang || navigator.language);
  const able = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window, apple = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const T = ru ? { home: "На iPhone: кнопка «Поделиться», затем «На экран „Домой“». Откройте сайт оттуда и нажмите ещё раз.", none: "Этот браузер не умеет показывать уведомления сайтов.", no: "Уведомления запрещены в настройках браузера для этого сайта.", bad: "Не получилось. Попробуйте позже." }
    : { home: "On an iPhone: press Share, then Add to Home Screen. Open the site from there and press again.", none: "This browser cannot show notices of a site.", no: "Notices are forbidden for this site in the settings of the browser.", bad: "It did not work. Please try later." };
  let sub = null, busy = false;
  const post = async (address, s) => { const r = await fetch(address, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(s) }); if (!r.ok) throw new Error(String(r.status)); };
  const show = (s) => { sub = s; b.textContent = s ? box.dataset.off : box.dataset.label; b.setAttribute("aria-pressed", String(Boolean(s))); };
  const start = async () => {
    if ((await Notification.requestPermission()) !== "granted") { out.textContent = T.no; return; }
    const { key } = await (await fetch("/_notices", { cache: "no-store" })).json();
    const bytes = Uint8Array.from(atob(key.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
    await navigator.serviceWorker.register("/service-worker.js");
    const { pushManager } = await navigator.serviceWorker.ready, ask = () => pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes });
    // an agreement for an older key of this site stands in the way
    const s = await ask().catch(async (e) => { const old = await pushManager.getSubscription(); if (!old) throw e; await old.unsubscribe(); return ask(); });
    await post("/_notices", s); show(s);
  };
  b.addEventListener("click", async () => {
    if (busy) return;
    out.textContent = "";
    if (!able) { out.textContent = apple ? T.home : T.none; return; }
    busy = true;
    try { if (sub) { const s = sub; await post("/_notices/off", s); await s.unsubscribe(); show(null); } else await start(); } catch (e) { out.textContent = T.bad; console.warn("notices: " + e); }
    busy = false;
  });
  // agreed before: the server hears once in a visit whose browser this is now
  if (able && Notification.permission === "granted") navigator.serviceWorker.getRegistration().then((r) => r && r.pushManager.getSubscription()).then(async (s) => {
    if (!s) return;
    show(s);
    try { if (sessionStorage.getItem("yumiscript:notices")) return; sessionStorage.setItem("yumiscript:notices", "1"); } catch (e) { /* no storage: told every time */ }
    await post("/_notices", s);
  }).catch(() => {});
});
