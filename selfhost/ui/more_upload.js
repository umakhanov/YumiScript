// a chosen file is shown before it is sent, and the page tells how far the sending is
(() => {
  const M = YumiScriptMore;
  M.up(".file", (box) => {
    const input = box.querySelector("input"), out = box.querySelector(".previews");
    // a phone gives photographs of 12 million points: made smaller here, so that they are sent in a second
    const small = async (f, most) => {
      try {
        const p = await createImageBitmap(f), share = most / Math.max(p.width, p.height); if (share >= 1 && !/hei[cf]/.test(f.type)) return f;
        const c = document.createElement("canvas"); c.width = Math.round(p.width * Math.min(1, share)); c.height = Math.round(p.height * Math.min(1, share)); c.getContext("2d").drawImage(p, 0, 0, c.width, c.height);
        const b = await new Promise((go) => c.toBlob(go, "image/jpeg", 0.88)); return b && b.size < f.size ? new File([b], f.name.replace(/\.[^.]*$/, "") + ".jpg", { type: "image/jpeg" }) : f;
      } catch (e) { return f; }
    };
    const show = async () => {
      const side = Number(input.dataset.shrink), given = [...input.files];
      if (side && given.some((f) => f.type.startsWith("image/"))) {
        const button = input.form && input.form.querySelector("[type=submit]"); if (button) button.disabled = true;
        const list = new DataTransfer(); for (const f of given) list.items.add(f.type.startsWith("image/") ? await small(f, side) : f);
        input.files = list.files; if (button) button.disabled = false;
      }
      out.querySelectorAll("img").forEach((x) => URL.revokeObjectURL(x.src)); out.replaceChildren();
      const most = Number(input.dataset.most);
      for (const f of input.files) {
        if (most && f.size > most) { input.value = ""; out.textContent = input.dataset.large; return; }
        if (/^image\/(png|jpeg|gif|webp|avif)$/.test(f.type)) { const i = new Image(); i.alt = f.name; i.src = URL.createObjectURL(f); out.append(i); } else { const s = document.createElement("span"); s.textContent = f.name; out.append(s); }
      }
    };
    input.addEventListener("change", show);
    if (input.form) input.form.addEventListener("reset", () => setTimeout(show));
  });
  const post = (address, body, headers, far) => new Promise((done, fail) => {
    const r = new XMLHttpRequest(); r.open("POST", address); for (const [k, v] of Object.entries(headers || {})) r.setRequestHeader(k, v);
    r.upload.onprogress = (e) => { if (e.lengthComputable) far(e.loaded / e.total); };
    r.onload = () => done(r); r.onerror = () => fail(new TypeError("offline")); r.send(body);
  });
  // for the script of the page: like fetch
  M.send = async (address, options, form) => {
    let bar = form.querySelector(".sending"); if (!bar) { bar = document.createElement("progress"); bar.className = "sending"; bar.max = 1; form.append(bar); }
    bar.value = 0; const button = form.querySelector("[type=submit]"); if (button) button.disabled = true;
    try { const r = await post(address, options.body, options.headers, (x) => { bar.value = x; }); return { ok: r.status >= 200 && r.status < 300, status: r.status, redirected: r.responseURL !== new URL(address, location.href).href, url: r.responseURL, text: async () => r.responseText }; } finally { bar.remove(); if (button) button.disabled = false; }
  };
  M.ops.upload = async (id, v) => {
    const form = new FormData(); for (const [k, x] of Object.entries(v.fields)) form.append(k, x);
    form.append(v.name, new Blob([Uint8Array.from(atob(v.data), (c) => c.charCodeAt(0))], { type: v.kind }), v.file);
    try { const r = await post(v.address, form, v.headers, (x) => v.far && M.push({ on: "told", id: v.far, v: x })); M.answer(id, { status: r.status, body: r.responseText, headers: {}, error: "" }); } catch (e) { M.answer(id, { status: 0, body: "", headers: {}, error: "offline" }); }
  };
})();
