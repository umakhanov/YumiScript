// lists whose entries are moved, things that are dragged into another place, files that are dropped.  A mouse, a finger (hold it for a moment) and the keyboard (Alt + arrows)
(() => {
  const M = YumiScriptMore, controls = "button,a,input,textarea,select,label,summary,video,audio";
  let now = null;
  const clean = () => { document.querySelectorAll(".drop-before,.drop-after,.drop-here,.dragged").forEach((x) => x.classList.remove("drop-before", "drop-after", "drop-here", "dragged")); };
  const over = (e) => {
    clean(); now.el.classList.add("dragged"); now.to = null;
    const at = document.elementFromPoint(e.clientX, e.clientY); if (!at) return;
    if (now.list) {
      const row = [...now.list.children].find((x) => x.contains(at)); if (!row || row === now.el) return;
      const r = row.getBoundingClientRect(), after = e.clientY > r.top + r.height / 2;
      row.classList.add(after ? "drop-after" : "drop-before");
      const kids = [...now.list.children].filter((x) => x !== now.el); now.to = kids.indexOf(row) + (after ? 1 : 0);
    } else { const place = at.closest("[data-drop]"); if (place) { place.classList.add("drop-here"); now.to = place; } }
  };
  const begin = () => { now.on = true; now.el.classList.add("dragged"); if (now.touch && navigator.vibrate) navigator.vibrate(10); };
  addEventListener("pointerdown", (e) => {
    if (e.button || e.target.closest(controls)) return;
    const thing = e.target.closest("[data-drag]"), list = thing ? null : e.target.closest("[data-moved]"), el = thing || (list && [...list.children].find((x) => x.contains(e.target)));
    if (!el) return;
    now = { el, list, x: e.clientX, y: e.clientY, on: false, to: null, touch: e.pointerType === "touch" };
    if (now.touch) now.hold = setTimeout(begin, 250);
  });
  addEventListener("pointermove", (e) => {
    if (!now) return;
    if (!now.on) { if (Math.hypot(e.clientX - now.x, e.clientY - now.y) < 5) return; if (now.touch) { clearTimeout(now.hold); now = null; return; } begin(); }
    over(e);
    if (e.clientY < 50) scrollBy(0, -12); else if (e.clientY > innerHeight - 50) scrollBy(0, 12);
  });
  // while something is dragged with a finger the page must stand still
  addEventListener("touchmove", (e) => { if (now && now.on) e.preventDefault(); }, { passive: false });
  addEventListener("contextmenu", (e) => { if (now && now.touch) e.preventDefault(); });
  const end = (e) => {
    if (!now) return;
    clearTimeout(now.hold); const was = now; now = null; clean();
    if (!was.on || e.type === "pointercancel" || was.to === null) return;
    if (was.list) { const from = [...was.list.children].indexOf(was.el); if (from !== was.to) moved(was.list, from, was.to); } else M.tell(was.to, "dropped", was.el.dataset.drag);
  };
  addEventListener("pointerup", end); addEventListener("pointercancel", end);
  addEventListener("keydown", (e) => { if (e.key === "Escape" && now) { clearTimeout(now.hold); now = null; clean(); } });
  // a list of a program is put in order by the program; in the page of a server its entries carry the values of a form, and they are moved here
  function moved(list, from, to) {
    if (list.dataset.moved !== "form") { M.tell(list, "moved", [from, to]); return; }
    const el = list.children[from]; el.remove(); list.insertBefore(el, list.children[to] || null);
    if (list.closest("form") && list.dataset.send) list.closest("form").requestSubmit();
  }
  M.up("[data-moved]", (list) => {
    const reach = () => { for (const x of list.children) if (!x.hasAttribute("tabindex")) x.tabIndex = 0; };
    reach(); new MutationObserver(reach).observe(list, { childList: true });
    list.addEventListener("keydown", (e) => {
      const step = e.altKey ? { ArrowUp: -1, ArrowDown: 1 }[e.key] : 0, el = [...list.children].find((x) => x === e.target); if (!step || !el) return;
      e.preventDefault(); const from = [...list.children].indexOf(el), to = from + step; if (to < 0 || to >= list.children.length) return;
      moved(list, from, to); const next = list.children[to]; if (next) next.focus();
    });
  });
  M.up("[data-files]", (place) => {
    const light = (on) => (e) => { if (![...(e.dataTransfer || { types: [] }).types].includes("Files")) return; e.preventDefault(); place.classList.toggle("drop-here", on); };
    place.addEventListener("dragover", light(true)); place.addEventListener("dragleave", light(false));
    place.addEventListener("drop", async (e) => {
      e.preventDefault(); place.classList.remove("drop-here"); const files = [...e.dataTransfer.files];
      const field = place.querySelector("input[type=file]"); if (field && files.length) { field.files = e.dataTransfer.files; field.dispatchEvent(new Event("change", { bubbles: true })); }
      for (const f of files) M.tell(place, "file", await M.file(f, f.name));
    });
  });
})();
