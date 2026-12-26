/* Orbit 轨道 · 官网交互：深浅色切换（跟随系统 + 手动覆盖）· 中英双语切换 · 滚动渐现 */
(function () {
  var doc = document.documentElement;
  var THEME_KEY = "orbit-theme";
  var LANG_KEY = "orbit-lang";
  var mq = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function stored(key) {
    try { return localStorage.getItem(key); } catch (e) { return null; }
  }
  function store(key, val) {
    try { localStorage.setItem(key, val); } catch (e) { /* 忽略隐私模式限制 */ }
  }

  // ── 主题 ──
  function systemTheme() { return mq && mq.matches ? "dark" : "light"; }
  function currentTheme() { return stored(THEME_KEY) || systemTheme(); }
  function applyTheme(t) {
    doc.setAttribute("data-theme", t);
    var btns = document.querySelectorAll("[data-toggle-theme]");
    for (var i = 0; i < btns.length; i++) {
      btns[i].setAttribute("aria-label", t === "dark" ? "Switch to light" : "Switch to dark");
      btns[i].innerHTML = t === "dark"
        ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 3v2.4M12 18.6V21M3 12h2.4M18.6 12H21M5.6 5.6l1.7 1.7M16.7 16.7l1.7 1.7M18.4 5.6l-1.7 1.7M7.3 16.7l-1.7 1.7"/></svg>'
        : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M19.4 14.6A7.8 7.8 0 1 1 9.4 4.6a6.4 6.4 0 0 0 10 10z"/></svg>';
    }
  }
  function toggleTheme() {
    var next = currentTheme() === "dark" ? "light" : "dark";
    store(THEME_KEY, next);
    applyTheme(next);
  }
  applyTheme(currentTheme());
  if (mq) {
    var onSys = function () { if (!stored(THEME_KEY)) applyTheme(systemTheme()); };
    if (mq.addEventListener) mq.addEventListener("change", onSys); else if (mq.addListener) mq.addListener(onSys);
  }

  // ── 语言 ──
  function applyLang(l) {
    doc.setAttribute("data-lang", l);
    doc.setAttribute("lang", l === "en" ? "en" : "zh-CN");
    var btns = document.querySelectorAll("[data-toggle-lang]");
    for (var i = 0; i < btns.length; i++) btns[i].textContent = l === "en" ? "中文" : "EN";
  }
  function toggleLang() {
    var next = (doc.getAttribute("data-lang") || "zh") === "zh" ? "en" : "zh";
    store(LANG_KEY, next);
    applyLang(next);
  }
  applyLang(stored(LANG_KEY) || doc.getAttribute("data-lang") || "zh");

  function bind() {
    var i;
    // 脚本在 <head> 中执行时按钮尚未解析，因此首次应用必须放在 DOM 就绪之后
    applyTheme(currentTheme());
    applyLang(stored(LANG_KEY) || doc.getAttribute("data-lang") || "zh");
    var tb = document.querySelectorAll("[data-toggle-theme]");
    for (i = 0; i < tb.length; i++) tb[i].addEventListener("click", toggleTheme);
    var lb = document.querySelectorAll("[data-toggle-lang]");
    for (i = 0; i < lb.length; i++) lb[i].addEventListener("click", toggleLang);
    var yr = document.querySelectorAll("[data-year]");
    for (i = 0; i < yr.length; i++) yr[i].textContent = String(new Date().getFullYear());
    // 当前页高亮
    var path = location.pathname.split("/").pop() || "index.html";
    var links = document.querySelectorAll(".nav-links a");
    for (i = 0; i < links.length; i++) {
      var href = links[i].getAttribute("href") || "";
      if (href === path || (path === "" && href === "index.html")) links[i].classList.add("active");
    }
    // 渐现
    var els = document.querySelectorAll(".reveal");
    if ("IntersectionObserver" in window) {
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) {
          if (en.isIntersecting) { en.target.classList.add("in"); io.unobserve(en.target); }
        });
      }, { rootMargin: "0px 0px -8% 0px", threshold: 0.06 });
      for (i = 0; i < els.length; i++) io.observe(els[i]);
    } else {
      for (i = 0; i < els.length; i++) els[i].classList.add("in");
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bind);
  else bind();
})();