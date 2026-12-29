// ui.widget: the script of another service in this page, or alone in a frame (web.alone).  What it is asked to do comes from the server as names and values, never as a text of a program
YumiScriptMore.up("[data-widget]", (box) => {
  const s = document.createElement("script"), d = box.dataset;
  const find = (name) => { let on = null, v = window; for (const n of name.split(".")) { on = v; v = v[n]; if (v === undefined || v === null) throw new Error("the script has no " + name); } return [v, on]; };
  s.src = d.widget; s.async = true; for (const [k, v] of Object.entries(JSON.parse(d.more))) s.setAttribute("data-" + k, v);
  const bad = (e) => { const p = document.createElement("p"); p.className = "note"; p.textContent = d.failed; box.append(p); console.error("widget: " + e); };
  s.onerror = () => bad("the script was not loaded");
  s.onload = async () => {
    try {
      let last = null;
      for (const [name, ...args] of JSON.parse(d.start)) {
        if (name.startsWith("new ")) last = Reflect.construct(find(name.slice(4))[0], args);
        else if (name.startsWith(".")) { if (last === null || typeof last[name.slice(1)] !== "function") throw new Error("there is no " + name); last = await last[name.slice(1)](...args); } else { const [f, on] = find(name); last = await f.apply(on, args); }
      }
    } catch (e) { bad(e); }
  };
  box.append(s);
});
