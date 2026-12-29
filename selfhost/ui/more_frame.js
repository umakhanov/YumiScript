// a film of another site: nothing is asked of that site before the press
YumiScriptMore.up("[data-film]", (box) => {
  const link = box.querySelector("a"), b = document.createElement("button"); b.type = "button"; b.textContent = link.textContent; link.replaceWith(b);
  b.addEventListener("click", () => { const f = document.createElement("iframe"); f.src = box.dataset.film; f.title = b.textContent; f.allow = "autoplay; encrypted-media; fullscreen; picture-in-picture"; f.referrerPolicy = "strict-origin-when-cross-origin"; b.replaceWith(f); f.focus(); });
});
