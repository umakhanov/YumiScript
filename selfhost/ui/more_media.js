// a photo, a voice, a drawing, a piece of a picture, pictures of the camera for a reader.  Each comes as a file to the program, or into the form of a page
(() => {
  const M = YumiScriptMore;
  async function give(el, blob, name) {
    const field = el.querySelector("input[type=file]:not([capture])");
    if (field) { const d = new DataTransfer(); d.items.add(new File([blob], name, { type: blob.type })); field.files = d.files; field.dispatchEvent(new Event("change", { bubbles: true })); }
    M.tell(el, "file", await M.file(blob, name));
  }
  M.up(".shot", (box) => { const input = box.querySelector("input"); input.addEventListener("change", async () => { const f = input.files[0]; if (!f) return; M.tell(box, "file", await M.file(f, f.name)); if (!input.name) input.value = ""; }); });
  M.up(".record", (b) => {
    let rec = null, timer = 0, label = "";
    const stop = () => { if (rec && rec.state !== "inactive") rec.stop(); };
    b.addEventListener("click", async () => {
      if (rec) { stop(); return; }
      if (!window.MediaRecorder || !navigator.mediaDevices) { M.tell(b, "failed", "no microphone"); return; }
      let sound;
      try { sound = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (e) { M.tell(b, "failed", e.name === "NotAllowedError" ? "refused" : "no microphone"); return; }
      const parts = [], began = Date.now(), most = Number(b.dataset.most);
      const text = b.querySelector("span");
      rec = new MediaRecorder(sound); label = text.textContent; b.dataset.on = "1"; b.setAttribute("aria-pressed", "true");
      const show = () => { const s = Math.floor((Date.now() - began) / 1000); text.textContent = "\u25a0 " + Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); if (s >= most || !b.isConnected) stop(); };
      show(); timer = setInterval(show, 250);
      rec.ondataavailable = (e) => { if (e.data.size) parts.push(e.data); };
      rec.onstop = () => {
        clearInterval(timer); sound.getTracks().forEach((t) => t.stop()); const kind = (rec.mimeType || "audio/webm").split(";")[0]; rec = null; delete b.dataset.on; b.setAttribute("aria-pressed", "false"); text.textContent = label;
        give(b, new Blob(parts, { type: kind }), "voice." + ({ "audio/mp4": "m4a", "audio/ogg": "ogg" }[kind] || "webm"));
      };
      rec.start();
    });
  });
  M.up(".sketch", (box) => {
    const c = box.querySelector("canvas"), g = c.getContext("2d"), clear = box.querySelector("button"); let last = null;
    const wipe = () => { g.clearRect(0, 0, c.width, c.height); };
    const at = (e) => { const r = c.getBoundingClientRect(); return [(e.clientX - r.left) * c.width / r.width, (e.clientY - r.top) * c.height / r.height]; };
    const line = (e) => { const p = at(e), m = [(last[0] + p[0]) / 2, (last[1] + p[1]) / 2]; g.beginPath(); g.moveTo(...(last[2] || last)); g.quadraticCurveTo(last[0], last[1], ...m); g.stroke(); last = [p[0], p[1], m]; };
    c.addEventListener("pointerdown", (e) => { c.setPointerCapture(e.pointerId); last = at(e); g.lineCap = g.lineJoin = "round"; g.strokeStyle = g.fillStyle = box.dataset.color; g.lineWidth = Number(box.dataset.thick); g.beginPath(); g.arc(last[0], last[1], g.lineWidth / 2, 0, 7); g.fill(); });
    c.addEventListener("pointermove", (e) => { if (last) for (const x of e.getCoalescedEvents ? e.getCoalescedEvents() : [e]) line(x); });
    const end = () => { if (!last) return; last = null; c.toBlob((b) => give(box, b, "drawing.png")); };
    c.addEventListener("pointerup", end); c.addEventListener("pointercancel", end);
    clear.addEventListener("click", () => { wipe(); const f = box.querySelector("input"); if (f) f.value = ""; M.tell(box, "file", null); });
  });
  // the picture is moved and made larger behind a frame that stays; what the frame shows is the result
  M.up(".crop", (box) => {
    const view = box.querySelector(".crop-in"), img = view.querySelector("img"), zoom = box.querySelector("input"), ok = box.querySelector("button"), ratio = Number(box.dataset.ratio), most = Number(box.dataset.most);
    let x = 0, y = 0, s = 1, base = 1, from = null;
    view.style.aspectRatio = String(ratio); view.tabIndex = 0;
    const put = () => { const w = view.clientWidth, h = view.clientHeight; x = Math.min(0, Math.max(w - img.naturalWidth * s, x)); y = Math.min(0, Math.max(h - img.naturalHeight * s, y)); img.style.transform = `translate(${x}px,${y}px) scale(${s})`; };
    const size = (n) => { const w = view.clientWidth / 2, h = view.clientHeight / 2, k = n / s; x = w - (w - x) * k; y = h - (h - y) * k; s = n; put(); };
    const begin = () => { base = Math.max(view.clientWidth / img.naturalWidth, view.clientHeight / img.naturalHeight); s = base; x = (view.clientWidth - img.naturalWidth * s) / 2; y = (view.clientHeight - img.naturalHeight * s) / 2; zoom.value = 1; put(); };
    img.draggable = false; img.addEventListener("load", begin); if (img.complete && img.naturalWidth) begin();
    zoom.addEventListener("input", () => size(base * Number(zoom.value)));
    view.addEventListener("wheel", (e) => { e.preventDefault(); zoom.value = Number(zoom.value) * (e.deltaY < 0 ? 1.1 : 0.9); size(base * Number(zoom.value)); }, { passive: false });
    view.addEventListener("pointerdown", (e) => { view.setPointerCapture(e.pointerId); from = [e.clientX - x, e.clientY - y]; });
    view.addEventListener("pointermove", (e) => { if (from) { x = e.clientX - from[0]; y = e.clientY - from[1]; put(); } });
    for (const n of ["pointerup", "pointercancel"]) view.addEventListener(n, () => { from = null; });
    view.addEventListener("keydown", (e) => { const d = { ArrowLeft: [10, 0], ArrowRight: [-10, 0], ArrowUp: [0, 10], ArrowDown: [0, -10] }[e.key]; if (d) { e.preventDefault(); x += d[0]; y += d[1]; put(); } });
    ok.addEventListener("click", () => {
      const w = view.clientWidth / s, h = view.clientHeight / s, k = Math.min(1, most / Math.max(w, h)), c = document.createElement("canvas"); c.width = Math.round(w * k); c.height = Math.round(h * k);
      c.getContext("2d").drawImage(img, -x / s, -y / s, w, h, 0, 0, c.width, c.height);
      const kind = box.dataset.kind; c.toBlob((b) => give(box, b, "picture." + (kind === "image/png" ? "png" : "jpg")), kind, 0.9);
    });
  });
  // a picture that is not larger than it has to be: a phone makes twelve million pixels
  M.ops.shrink = async (id, v) => {
    try {
      const bytes = Uint8Array.from(atob(v.data), (c) => c.charCodeAt(0)), p = await createImageBitmap(new Blob([bytes])), k = Math.min(1, v.most / Math.max(p.width, p.height)), c = document.createElement("canvas");
      c.width = Math.max(1, Math.round(p.width * k)); c.height = Math.max(1, Math.round(p.height * k)); const g = c.getContext("2d"); g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height); g.drawImage(p, 0, 0, c.width, c.height);
      c.toBlob(async (b) => M.answer(id, { ...(await M.file(b, "picture.jpg")), error: "" }), "image/jpeg", 0.88);
    } catch (e) { M.answer(id, { name: "", data: "", error: "not a picture" }); }
  };
  M.ops.paste = (id) => addEventListener("paste", async (e) => { const all = [...e.clipboardData.files]; if (all.length) e.preventDefault(); for (const f of all) M.push({ on: "told", id, v: await M.file(f, f.name) }); });
  // the live picture of the camera; several times a second its light, one byte for each point, for a reader of codes in the program
  M.up(".viewfinder", async (v) => {
    v.muted = true; v.playsInline = true;
    let camera;
    await M.pressed("camera");
    try { camera = await navigator.mediaDevices.getUserMedia({ video: { facingMode: v.dataset.side } }); } catch (e) { M.tell(v, "light", { width: 0, height: 0, data: "", error: e.name === "NotAllowedError" ? "refused" : "no camera" }); return; }
    v.srcObject = camera; v.play().catch(() => {});
    const c = document.createElement("canvas"), g = c.getContext("2d", { willReadFrequently: true }), wide = Number(v.dataset.wide);
    const look = async () => {
      if (!v.isConnected) { camera.getTracks().forEach((t) => t.stop()); return; }
      if (v.videoWidth && !document.hidden) {
        const k = Math.min(1, wide / v.videoWidth); c.width = Math.round(v.videoWidth * k); c.height = Math.round(v.videoHeight * k); g.drawImage(v, 0, 0, c.width, c.height);
        const d = g.getImageData(0, 0, c.width, c.height).data, light = new Uint8Array(c.width * c.height); for (let i = 0; i < light.length; i++) light[i] = (d[4 * i] * 77 + d[4 * i + 1] * 150 + d[4 * i + 2] * 29) >> 8;
        M.tell(v, "light", { width: c.width, height: c.height, data: (await M.file(new Blob([light]), "")).data, error: "" });
      }
      setTimeout(look, Number(v.dataset.wait));
    };
    look();
  });
})();
