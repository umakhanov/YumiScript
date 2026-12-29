// ui.editor: a text as it will look.  What is written and sent is Markdown, in the field that the page has without this script; here it is drawn from it, and written back after every
// change.  Everything is made with createElement and textContent, so no text becomes HTML.  What this editor cannot draw (a table, code, a picture) stands as its signs and goes back unchanged
(() => {
  const M = YumiScriptMore, make = (name, kids = []) => { const el = document.createElement(name); el.append(...kids); return el; };
  const raw = (name, text) => { const el = make(name, [text]); el.dataset.raw = ""; return el; };
  const good = (a) => /^(https?:\/\/|mailto:|tel:|#|\/(?![\/\\]))/i.test(a);
  // ---- Markdown to the page
  const SIGNS = [
    [/\\([!-\/:-@\[-`{-~])/y, (m) => m[1]], [/\\\n/y, () => make("br")], [/`([^`\n]+)`/y, (m) => make("code", [m[1]])],
    [/!\[[^\]]*\]\([^)\s]*\)|<https?:[^>\s]*>/y, (m) => raw("span", m[0])],
    [/\[([^\]]+)\]\(([^()\s]+)\)/y, (m) => { if (!good(m[2])) return raw("span", m[0]); const a = make("a", inline(m[1])); a.setAttribute("href", m[2]); return a; }],
    [/\*\*(?=[^\s*])([^]*?[^\s])\*\*(?!\*)/y, (m) => make("strong", inline(m[1]))], [/\*(?=[^\s*])([^]*?[^\s*])\*(?!\*)/y, (m) => make("em", inline(m[1]))], [/~~(?=\S)([^]*?\S)~~/y, (m) => make("s", inline(m[1]))],
  ];
  function inline(text) {
    const out = []; let plain = "";
    for (let i = 0; i < text.length;) {
      const c = text[i]; let hit = null;
      if ("\\`!<[*~".includes(c)) for (const [sign, f] of SIGNS) { sign.lastIndex = i; const m = sign.exec(text); if (m) { hit = f(m); i += m[0].length; break; } }
      if (hit === null) { plain += c === "\n" ? " " : c; i++; } else if (typeof hit === "string") plain += hit; else { if (plain) out.push(plain); plain = ""; out.push(hit); }
    }
    if (plain) out.push(plain);
    return out;
  }
  const kind = (l) => !l.trim() ? "" : /^#{1,5} +\S/.test(l) ? "h" : /^[-*+] +\S/.test(l) && !/^([-*+] *){3,}$/.test(l) ? "ul" : /^\d{1,9}[.)] +\S/.test(l) ? "ol" : /^>/.test(l) ? "q" : /^ {0,3}(```|~~~)/.test(l) ? "f" : /^#{1,6}( |$)|^ *([-*_] *){3,}$|\||^ +|^[-*+]$/.test(l) ? "raw" : "p";
  function blocks(text) {
    const lines = text.replace(/\r\n?/g, "\n").split("\n"), out = [];
    for (let i = 0; i < lines.length;) {
      const k = kind(lines[i]), from = i++;
      if (!k) continue;
      if (k === "f") { const end = lines[from].trim().slice(0, 3); while (i < lines.length && !lines[i].trim().startsWith(end)) i++; i++; out.push(raw("pre", lines.slice(from, i).join("\n"))); continue; }
      if (k !== "h") while (i < lines.length && lines[i].trim() && (kind(lines[i]) === k || (k !== "p" && /^(raw|p)$/.test(kind(lines[i]))) || (k === "p" && /^ /.test(lines[i])))) i++;
      const all = lines.slice(from, i), whole = all.join("\n"), same = all.every((l) => kind(l) === k);
      if (k === "raw" || !same && k !== "p" || whole.length > 5000) out.push(raw("pre", whole));
      else if (k === "h") { const n = whole.indexOf(" "); out.push(make("h" + (n + 1), inline(whole.slice(n).trim()))); }
      else if (k === "q") out.push(make("blockquote", blocks(all.map((l) => l.replace(/^> ?/, "")).join("\n"))));
      else if (k === "p") out.push(make("p", inline(all.map((l) => l.trimStart().replace(/ {2,}$/, "\\").trimEnd()).join("\n"))));
      else if (k === "ol" && !/^1\./.test(whole)) out.push(raw("pre", whole));
      else out.push(make(k, all.map((l) => make("li", inline(l.replace(/^(\S+) +/, "").trimEnd())))));
    }
    return out;
  }
  // ---- the page to Markdown
  const BLOCK = /^(P|DIV|H[1-6]|UL|OL|BLOCKQUOTE|PRE|HR|LI)$/, line = (s) => s.replace(/^([#>+-]|\d+(?=[.)]))/, (m) => /^\d/.test(m) ? m + "\u0001" : "\\" + m).replace(/\u0001(.)/, "\\$1");
  const wrap = (sign, s) => { const m = /^(\s*)([^]*?)(\s*)$/.exec(s); return m[2] ? m[1] + sign + m[2] + sign + m[3] : s; };
  function words(node) {
    if (node.nodeType === 3) return node.data.replace(/[\s\u00a0]+/g, " ").replace(/[\\*`\[\]<]|~~/g, (m) => "\\" + m).replace(/(^|\s)_|_(?=\s|$)/g, (m) => m.replace("_", "\\_"));
    if (node.nodeType !== 1) return "";
    if ("raw" in node.dataset) return node.textContent;
    const n = node.nodeName;
    if (n === "BR") return "\\\n";
    if (n === "CODE") return node.textContent.trim() ? "`" + node.textContent.replace(/`/g, "'") + "`" : "";
    let s = [...node.childNodes].map(words).join("").replace(/(\S)\*{4}(\S)/g, "$1$2");
    if (n === "A") { const a = node.getAttribute("href") || ""; return s.trim() && good(a) ? "[" + s + "](" + a.replace(/[\s()]/g, encodeURIComponent).replace(/\(/g, "%28").replace(/\)/g, "%29") + ")" : s; }
    const st = node.style;
    if (/^(S|STRIKE|DEL)$/.test(n)) s = wrap("~~", s);
    if (/^(I|EM)$/.test(n) || st.fontStyle === "italic") s = wrap("*", s);
    if (/^(B|STRONG)$/.test(n) || /^(bold|[6-9]00)$/.test(st.fontWeight)) s = wrap("**", s);
    return s;
  }
  const tidy = (s) => s.replace(/(\\\n)+$/, "").trim();
  function items(list) {
    let n = 0; const out = [];
    for (const li of list.children) {
      if (/^(UL|OL)$/.test(li.nodeName)) { out.push(items(li).replace(/^/gm, "   ")); continue; }                 // a list right inside a list: some browsers write it so
      const sign = list.nodeName === "OL" ? ++n + ". " : "- ", text = write(li).join("\n");
      out.push(sign + text.replace(/\n(?=.)/g, "\n" + " ".repeat(sign.length)));
    }
    return out.join("\n");
  }
  function write(box) {
    const out = []; let run = "";
    const end = () => { const s = tidy(run); if (s) out.push(line(s)); run = ""; };
    for (const node of box.childNodes) {
      const n = node.nodeName;
      if (!BLOCK.test(n)) { run += words(node); continue; }
      end();
      if (n === "HR") out.push("---");
      else if (n === "PRE") out.push("raw" in node.dataset ? node.innerText.replace(/\n+$/, "") : "```\n" + node.innerText.replace(/\n+$/, "") + "\n```");
      else if (n === "UL" || n === "OL") out.push(items(node));
      else if (n === "BLOCKQUOTE") { const s = write(node).join("\n\n"); if (s) out.push(s.replace(/^(?=(.?))/gm, (m, c) => c ? "> " : ">")); }
      else if (/^H/.test(n)) { const s = tidy([...node.childNodes].map(words).join("")).replace(/\\?\n/g, " "); if (s) out.push("#".repeat(Math.max(1, Number(n[1]) - 1)) + " " + s); }
      else out.push(...write(node));
    }
    end();
    return out;
  }
  M.up(".rich", (box) => {
    const field = box.querySelector("textarea"), page = make("div"), bar = box.querySelector(".editor-tools"), own = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value");
    const at = make("input"), row = make("div", [at]);
    let last = null, kept = null, held = null;
    const draw = () => { last = own.get.call(field); page.replaceChildren(...blocks(last)); if (!page.firstChild) page.append(make("p", [make("br")])); };
    // the program gives the field another text: it is drawn anew
    Object.defineProperty(field, "value", { configurable: true, get() { return own.get.call(field); }, set(v) { own.set.call(field, v); if (own.get.call(field) !== last) draw(); } });
    page.className = "rich-text"; page.contentEditable = "true"; page.setAttribute("role", "textbox"); page.setAttribute("aria-multiline", "true"); page.setAttribute("aria-label", bar.getAttribute("aria-label"));
    for (const n of ["aria-describedby", "aria-invalid", "aria-required"]) if (field.hasAttribute(n)) page.setAttribute(n, field.getAttribute(n));
    page.style.minHeight = (Number(field.rows) || 4) * 1.5 + "em";
    row.className = "rich-link"; row.hidden = true; at.type = "text"; at.inputMode = "url"; at.placeholder = "https://"; at.setAttribute("aria-label", "https://");
    field.tabIndex = -1; field.setAttribute("aria-hidden", "true"); field.addEventListener("focus", () => page.focus());
    box.append(page); bar.after(row); box.classList.add("ready"); draw();
    if (field.form) field.form.addEventListener("reset", () => setTimeout(draw));
    const changed = () => { const text = write(page).join("\n\n"); if (text === last) return; last = text; own.set.call(field, text); field.dispatchEvent(new Event("input", { bubbles: true })); };
    page.addEventListener("input", changed);
    const chosen = () => { const s = getSelection(); return s.rangeCount && page.contains(s.anchorNode) ? s : null; };
    const inside = (names) => { const s = chosen(); let n = s && s.anchorNode; for (; n && n !== page; n = n.parentNode) if (names.test(n.nodeName)) return n; return null; };
    const select = (r) => { const s = getSelection(); s.removeAllRanges(); s.addRange(r); };
    const back = (r) => { const s = chosen(), k = r || (s ? s.getRangeAt(0).cloneRange() : kept); page.focus(); if (k) select(k); };
    const run = (what, value) => { document.execCommand("styleWithCSS", false, false); document.execCommand("defaultParagraphSeparator", false, "p"); document.execCommand(what, false, value); };
    const DO = {
      bold: () => run("bold"), italic: () => run("italic"),
      head: () => run("formatBlock", inside(/^H[1-6]$/) ? "<p>" : "<h3>"),
      list: () => run("insertUnorderedList"),
      quote: () => { if (inside(/^BLOCKQUOTE$/)) run("outdent"); else { run("formatBlock", "<blockquote>"); if (!inside(/^BLOCKQUOTE$/)) run("indent"); } },
      link: () => { const a = inside(/^A$/); if (a) { const r = document.createRange(); r.selectNodeContents(a); select(r); kept = r; } held = kept; at.value = a ? a.getAttribute("href") : ""; row.hidden = false; at.focus(); },
    };
    const act = (name) => { back(); kept = chosen() ? getSelection().getRangeAt(0).cloneRange() : kept; DO[name](); changed(); show(); };
    const show = () => { for (const b of bar.querySelectorAll("[data-do]")) { const n = b.dataset.do, on = n === "bold" || n === "italic" ? Boolean(chosen()) && document.queryCommandState(n) : Boolean(inside({ head: /^H[1-6]$/, list: /^[UO]L$/, quote: /^BLOCKQUOTE$/, link: /^A$/ }[n])); b.setAttribute("aria-pressed", String(on)); } };
    bar.addEventListener("mousedown", (e) => e.preventDefault());                                                 // what is chosen in the text stays chosen
    bar.addEventListener("click", (e) => { const b = e.target.closest("[data-do]"); if (b) act(b.dataset.do); });
    const linked = () => {
      let a = at.value.trim(); if (/^[^\s\/:#]+\.[^\s]+$/.test(a) && !/^[a-z]+:/i.test(a)) a = "https://" + a;
      row.hidden = true; back(held);
      if (!a) run("unlink");
      else if (good(a)) { const s = getSelection(); if (s.isCollapsed) { run("insertText", a); const n = s.anchorNode, k = s.anchorOffset; if (n.nodeType === 3 && k >= a.length) { const r = document.createRange(); r.setStart(n, k - a.length); r.setEnd(n, k); select(r); } } run("createLink", a); getSelection().collapseToEnd(); }
      changed();
    };
    at.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); linked(); } else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); row.hidden = true; back(held); } });
    at.addEventListener("input", (e) => e.stopPropagation());
    page.addEventListener("keydown", (e) => { const n = (e.ctrlKey || e.metaKey) && !e.altKey && { b: "bold", i: "italic", k: "link" }[e.key.toLowerCase()]; if (n) { e.preventDefault(); e.stopPropagation(); act(n); } });
    // only the words come from elsewhere, never the look or the HTML of another page
    const put = (text) => text.replace(/\r\n?/g, "\n").split("\n").forEach((l, i) => { if (i) run("insertParagraph"); if (l) run("insertText", l); });
    page.addEventListener("paste", (e) => { e.preventDefault(); put(e.clipboardData.getData("text/plain")); });
    page.addEventListener("drop", (e) => { e.preventDefault(); const t = e.dataTransfer.getData("text/plain"); if (t && !e.dataTransfer.files.length) { page.focus(); put(t); } });
    page.addEventListener("click", (e) => { if (e.target.closest("a")) e.preventDefault(); });
    const watch = () => { if (!page.isConnected) { document.removeEventListener("selectionchange", watch); return; } const s = chosen(); if (s) { kept = s.getRangeAt(0).cloneRange(); show(); } };
    document.addEventListener("selectionchange", watch);
  });
})();
