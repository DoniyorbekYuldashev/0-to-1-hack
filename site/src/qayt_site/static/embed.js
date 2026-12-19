// Added by the public gateway to proxied pages (dashboard, "why guests left", voice demo):
// a public-demo bar when opened on its own, and a working input mode in the voice demo.
(() => {
  let lang = "uz";
  try { lang = localStorage.getItem("qayt-lang") || (document.cookie.match(/(?:^|; )qlang=(\w+)/) || [])[1] || "uz"; } catch (e) { /* ignore */ }
  const T = {
    uz: ["Qayt ommaviy demo · simulyator ma'lumotlari · hech narsa yuborilmaydi, hech kimga qo'ng'iroq qilinmaydi", "← Yo'riqnoma"],
    ru: ["Публичное демо Qayt · данные симулятора · ничего не отправляется, никому не звоним", "← Обзор"],
    en: ["Qayt public demo · simulator data · nothing is sent, nobody is dialed", "← Walkthrough"],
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
  // Voice demo: without a server speech recognizer, start in browser speech recognition (or keyboard).
  if (location.pathname.startsWith("/demo")) {
    const want = new URLSearchParams(location.search).get("mode");
    fetch("/demo/config").then((r) => r.json()).then((cfg) => {
      const sel = document.getElementById("mode");
      if (!sel) return;
      const browserOk = "webkitSpeechRecognition" in window || "SpeechRecognition" in window;
      let mode = want;
      if (!mode && !(cfg.stt || []).length) mode = browserOk ? "browser" : "typed";
      if (mode && sel.querySelector(`option[value="${mode}"]:not([disabled])`)) sel.value = mode;
      const reuse = document.getElementById("reuseGuest");
      if (reuse) reuse.checked = false;
    }).catch(() => {});
  }
})();
