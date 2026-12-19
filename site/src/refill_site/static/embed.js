// Added by the public gateway to proxied pages (dashboard, quiet hours, win-back, proof):
// a public-demo bar when opened on its own.
(() => {
  let lang = "uz";
  try { lang = localStorage.getItem("refill-lang") || (document.cookie.match(/(?:^|; )qlang=(\w+)/) || [])[1] || "uz"; } catch (e) { /* ignore */ }
  const T = {
    uz: ["Refill ommaviy demo · simulyator ma'lumotlari · takliflar va SMS dry-run, hech narsa yuborilmaydi", "← Yo'riqnoma"],
    ru: ["Публичное демо Refill · данные симулятора · предложения и SMS в dry-run, ничего не отправляется", "← Обзор"],
    en: ["Refill public demo · simulator data · offers and SMS are dry-run, nothing is sent", "← Walkthrough"],
  }[lang] || null;
  const top = window.top === window.self;
  if (top && T) {
    const bar = document.createElement("div");
    bar.setAttribute("role", "note");
    bar.style.cssText = "position:fixed;left:0;right:0;bottom:0;z-index:99999;display:flex;gap:12px;align-items:center;" +
      "justify-content:space-between;flex-wrap:wrap;padding:8px 16px;background:#111;color:#fff;" +
      "font:600 13px/1.4 Archivo,'Helvetica Neue',Arial,sans-serif;border-top:4px solid #e4002b";
    const msg = document.createElement("span");
    msg.textContent = T[0];
    const back = document.createElement("a");
    back.href = "/";
    back.textContent = T[1];
    back.style.cssText = "color:#fff;font-weight:800;text-decoration:underline;min-height:32px;display:inline-flex;align-items:center";
    bar.append(msg, back);
    document.body.appendChild(bar);
    document.body.style.paddingBottom = "64px";
  }
})();
