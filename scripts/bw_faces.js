export function attachFaces(main, cards, tr) {
  const byKey = new Map(cards.map(c => [String(c.key), c]));
  const label = tr("参考卡样", "Reference");
  const dialog = document.createElement("dialog");
  dialog.className = "card-zoom";
  dialog.setAttribute("aria-labelledby", "card-caption");
  dialog.innerHTML = '<form method="dialog"><button class="button" autofocus></button></form><p id="card-caption"></p><small></small>';
  dialog.querySelector("button").textContent = tr("关闭", "Close");
  document.body.append(dialog);
  dialog.addEventListener("close", () => dialog.querySelector("img")?.remove());
  for (const frame of main.querySelectorAll(".card-placeholder[data-key]")) {
    const card = byKey.get(frame.dataset.key);
    if (!card?.face) continue;
    const {src, artist, page, width, height} = card.face;
    const button = document.createElement("button");
    button.className = "card-reference";
    button.type = "button";
    button.setAttribute("aria-haspopup", "dialog");
    const face = new Image();
    face.alt = [label, card.name, card.language.toUpperCase(), card.number].join(" · ");
    face.referrerPolicy = "no-referrer";
    face.loading = "lazy";
    let timer;
    const visible = new IntersectionObserver(entries => {
      if (!entries.some(e => e.isIntersecting)) return;
      visible.disconnect();
      if (!face.complete) timer = setTimeout(fallback, 15000);
    });
    const fallback = () => {
      clearTimeout(timer);
      visible.disconnect();
      face.removeAttribute("src");
      button.remove();
      frame.classList.remove("with-face");
      frame.title = tr("卡图加载失败，请查看来源", "Image unavailable. Open the source instead.");
    };
    face.onerror = fallback;
    face.onload = () => {
      clearTimeout(timer);
      visible.disconnect();
      if (face.naturalWidth !== width || face.naturalHeight !== height) fallback();
    };
    button.append(face, label);
    button.onclick = () => {
      if (!face.naturalWidth) return;
      const large = face.cloneNode();
      large.loading = "eager";
      large.onerror = () => dialog.close();
      dialog.querySelector("p").textContent = [face.alt, card.series].join(" · ");
      dialog.querySelector("p").after(large);
      const credit = document.createElement("a");
      credit.href = page;
      credit.target = "_blank";
      credit.rel = "noopener noreferrer";
      credit.textContent = [new URL(page).hostname, artist].filter(Boolean).join(" · ") + " ↗";
      dialog.querySelector("small").replaceChildren(credit, tr(" · 目录参考图，实物印次和封装未核", " · Catalogue image, physical printing and slab unverified"));
      dialog.showModal();
    };
    frame.classList.add("with-face");
    frame.prepend(button);
    face.src = src;
    visible.observe(face);
  }
}
