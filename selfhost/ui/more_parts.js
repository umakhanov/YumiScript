// tabs, a table that sorts itself, a copy button, a countdown, a line about cookies, "this came into sight"
(() => {
  const M = YumiScriptMore;
  // a link to a place of the same page closes the window it stands in
  M.up(".popup", (box) => box.addEventListener("click", (e) => { const a = e.target.closest("a[href^='#']"); if (a && box.matches(":popover-open")) box.hidePopover(); }));
  let numbers = 0;
  M.up(".tabs", (box) => {
    const list = document.createElement("div"); list.className = "tab-list"; list.setAttribute("role", "tablist");
    let at = 0;
    const pages = () => [...box.children].filter((x) => x.classList.contains("tab"));
    const show = (i, focus) => { at = i; pages().forEach((p, k) => { p.hidden = k !== i; const b = list.children[k]; b.setAttribute("aria-selected", String(k === i)); b.tabIndex = k === i ? 0 : -1; if (focus && k === i) b.focus(); }); };
    const fill = () => {
      const all = pages();
      while (list.children.length > all.length) list.lastChild.remove();
      all.forEach((p, k) => {
        let b = list.children[k];
        if (!b) { b = document.createElement("button"); b.type = "button"; b.setAttribute("role", "tab"); list.append(b); b.addEventListener("click", () => { const i = [...list.children].indexOf(b); show(i); M.tell(box, "change", i); }); }
        if (b.textContent !== p.dataset.name) b.textContent = p.dataset.name;
        if (!p.id) p.id = "tab-" + ++numbers;
        p.setAttribute("role", "tabpanel"); b.setAttribute("aria-controls", p.id); p.setAttribute("aria-label", p.dataset.name);
      });
      show(Math.min(at, all.length - 1));
    };
    list.addEventListener("keydown", (e) => { const n = list.children.length, step = { ArrowRight: 1, ArrowLeft: n - 1 }[e.key]; if (step) { e.preventDefault(); const i = (at + step) % n; show(i, true); M.tell(box, "change", i); } });
    box.before(list); fill();
    new MutationObserver(fill).observe(box, { childList: true, subtree: true, attributeFilter: ["data-name"] });
    new MutationObserver(() => { if (!box.isConnected) list.remove(); }).observe(list.parentNode, { childList: true });
  });
  // the rows are moved in the page only: numbers by their size, everything else as words
  M.up("table[data-sort]", (table) => {
    const body = table.tBodies[0], heads = [...table.tHead.rows[0].cells];
    let column = -1, down = false;
    const number = (t) => { const s = t.replace(/[\s\u00a0%$€₽£¥]/g, "").replace(/,(\d{1,2})$/, ".$1").replace(/,/g, ""); return s !== "" && !Number.isNaN(Number(s)) ? Number(s) : null; };
    const sort = () => {
      if (column < 0) return;
      const rows = [...body.rows], text = (r) => (r.cells[column] ? r.cells[column].textContent.trim() : ""), sizes = rows.map((r) => number(text(r)));
      const whole = sizes.every((x, i) => x !== null || text(rows[i]) === ""), turn = down ? -1 : 1;
      const now = rows.map((r, i) => [r, sizes[i], text(r)]).sort((a, b) => (a[2] === "" || b[2] === "" ? (a[2] === "") - (b[2] === "") : turn * (whole ? a[1] - b[1] : a[2].localeCompare(b[2], undefined, { numeric: true })))).map((x) => x[0]);
      if (now.some((r, i) => r !== rows[i])) body.append(...now);
    };
    heads.forEach((th, i) => {
      const b = document.createElement("button"); b.type = "button"; b.className = "sort"; b.append(...th.childNodes); th.append(b);
      b.addEventListener("click", () => { down = column === i && !down; column = i; heads.forEach((h) => h.removeAttribute("aria-sort")); th.setAttribute("aria-sort", down ? "descending" : "ascending"); sort(); });
    });
    new MutationObserver(sort).observe(body, { childList: true, subtree: true, characterData: true });
  });
  M.up("[data-copy]", (b) => b.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); } catch (e) { const t = document.createElement("textarea"); t.value = b.dataset.copy; b.after(t); t.select(); document.execCommand("copy"); t.remove(); b.focus(); }
    const was = b.dataset.was || (b.dataset.was = b.textContent); b.textContent = "\u2713 " + was; clearTimeout(b.wait); b.wait = setTimeout(() => { b.textContent = was; }, 1500);
  }));
  M.up("[data-until]", (el) => {
    const two = (n) => String(n).padStart(2, "0");
    let over = false;
    const tick = () => {
      if (!el.isConnected) { clearInterval(timer); return; }
      const left = Math.max(0, Math.ceil(Number(el.dataset.until) - Date.now() / 1000)), days = Math.floor(left / 86400);
      if (left > 0) over = false; else if (!over) { over = true; M.tell(el, "over", null); }
      const text = left === 0 && el.dataset.over ? el.dataset.over : (days ? days + " " + el.dataset.days + " " : "") + two(Math.floor(left / 3600) % 24) + ":" + two(Math.floor(left / 60) % 60) + ":" + two(left % 60);
      if (el.textContent !== text) el.textContent = text;
    };
    const timer = setInterval(tick, 250); tick();
  });
  M.up(".consent", (box) => {
    const name = "yumiscript-" + box.dataset.consent;
    try { if (localStorage.getItem(name)) return; } catch (e) { /* asked every time */ }
    box.classList.add("ask");
    box.addEventListener("click", (e) => {
      const b = e.target.closest("[data-answer]"); if (!b) return;
      try { localStorage.setItem(name, b.dataset.answer); } catch (x) { /* for this page only */ }
      document.cookie = name + "=" + b.dataset.answer + ";path=/;max-age=31536000;samesite=lax" + (location.protocol === "https:" ? ";secure" : "");
      box.classList.remove("ask"); M.tell(box, "answer", b.dataset.answer === "yes");
    });
  });
  // told again when it is still in sight after the program has answered: a list grows until the screen is full
  M.up("[data-seen]", (el) => {
    const eye = new IntersectionObserver((all) => { if (!all.some((x) => x.isIntersecting)) return; eye.disconnect(); M.tell(el, "seen", null); setTimeout(() => { if (el.isConnected) eye.observe(el); }, 50); }, { rootMargin: "200px" });
    eye.observe(el);
  });
  // the buttons over a text put Markdown around what is chosen
  M.up(".editor", (box) => {
    const t = box.querySelector("textarea");
    box.addEventListener("click", (e) => {
      const b = e.target.closest("[data-around]"); if (!b) return;
      const [before, after] = JSON.parse(b.dataset.around), from = t.selectionStart, to = t.selectionEnd, chosen = t.value.slice(from, to), line = after === null;
      const start = line ? t.value.lastIndexOf("\n", from - 1) + 1 : from, text = line ? t.value.slice(start, to).split("\n").map((x) => before + x).join("\n") : before + chosen + after;
      t.focus(); t.setRangeText(text, start, to, "end"); if (!line) t.setSelectionRange(from + before.length, from + before.length + chosen.length);
      t.dispatchEvent(new Event("input", { bubbles: true }));
    });
    t.addEventListener("keydown", (e) => { const n = (e.ctrlKey || e.metaKey) && { b: 0, i: 1 }[e.key.toLowerCase()]; if (n === 0 || n === 1) { const all = box.querySelectorAll("[data-around]"); if (all[n]) { e.preventDefault(); all[n].click(); } } });
  });
})();
