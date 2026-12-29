"use strict";
const list = document.getElementById("notes");
const empty = document.getElementById("empty");
const search = document.getElementById("search");

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;   // textContent only: note text is never parsed as HTML
  if (cls) e.className = cls;
  return e;
}

async function load() {
  const q = search.value.trim();
  const r = await fetch("/api/notes" + (q ? "?q=" + encodeURIComponent(q) : ""));
  const data = await r.json();
  list.replaceChildren();
  for (const n of data.notes) {
    const li = el("li");
    li.append(el("h3", n.title), el("p", n.body));
    const foot = el("footer");
    foot.append(el("span", new Date(n.created_at * 1000).toLocaleString()));
    const del = el("button", "Delete", "link");
    del.addEventListener("click", async () => { await fetch("/api/notes/" + n.id, { method: "DELETE" }); load(); });
    foot.append(del);
    li.append(foot);
    list.append(li);
  }
  empty.hidden = data.notes.length > 0;
}

document.getElementById("new").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const title = document.getElementById("title");
  const body = document.getElementById("body");
  const r = await fetch("/api/notes", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title: title.value, body: body.value }) });
  if (r.ok) { title.value = ""; body.value = ""; load(); }
});
search.addEventListener("input", load);
load();
