/* Study Hub polish layer: theme, sliding rail pill, directional page transitions, spotlight, stagger */
(function () {
  const root = document.documentElement;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const ORDER = ["/", "/lectures", "/notes", "/calendar", "/pomodoro", "/flashcards", "/reminders"];

  /* ---- 1. Theme (applied before first paint, so no white flash) ---- */
  const KEYS = ["studyhub-theme"];
  function stored() { for (const k of KEYS) { const v = localStorage.getItem(k); if (v === "dark" || v === "light") return v; } return null; }
  function setTheme(t) {
    root.dataset.theme = t;
    root.classList.toggle("dark", t === "dark");
    if (document.body) { document.body.classList.toggle("dark", t === "dark"); document.body.dataset.theme = t; }
    try { localStorage.setItem("studyhub-theme", t); } catch (e) {}
    const b = document.getElementById("themeToggleBtn"); if (b) b.textContent = t === "dark" ? "☀️" : "🌙";
  }
  setTheme(stored() || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));

  window.toggleTheme = function (ev) {
    const next = root.dataset.theme === "dark" ? "light" : "dark";
    if (!document.startViewTransition || reduce) return setTheme(next);
    const x = (ev && ev.clientX) || innerWidth - 40, y = (ev && ev.clientY) || 40;
    const r = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
    root.classList.add("vt-theme");
    const t = document.startViewTransition(() => setTheme(next));
    t.ready.then(() => root.animate(
      { clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${r}px at ${x}px ${y}px)`] },
      { duration: 650, easing: "cubic-bezier(.22,1,.36,1)", pseudoElement: "::view-transition-new(root)" }));
    t.finished.finally(() => root.classList.remove("vt-theme"));
  };

  /* same-page tab switches (e.g. Flashcard <-> Quiz) can use: vt(() => { ...change DOM... }) */
  window.vt = function (fn) { return document.startViewTransition && !reduce ? document.startViewTransition(fn) : fn(); };

  /* ---- 2. Directional slide between tabs: forward = new page enters from the right ---- */
  const idx = (p) => { const i = ORDER.indexOf(p.replace(/\/$/, "") || "/"); return i < 0 ? 99 : i; };
  function addType(vtObj, fromPath, toPath) {
    if (!vtObj || !vtObj.types) return;
    const a = idx(fromPath), b = idx(toPath);
    if (a !== b) vtObj.types.add(b > a ? "forward" : "backward");
  }
  window.addEventListener("pageswap", (e) => {
    if (e.viewTransition && e.activation) addType(e.viewTransition, location.pathname, new URL(e.activation.entry.url).pathname);
  });
  window.addEventListener("pagereveal", (e) => {
    if (e.viewTransition && window.navigation && navigation.activation && navigation.activation.from)
      addType(e.viewTransition, new URL(navigation.activation.from.url).pathname, location.pathname);
  });

  document.addEventListener("DOMContentLoaded", () => {
    setTheme(root.dataset.theme);

    /* ---- 3. Cursor spotlight on cards ---- */
    document.addEventListener("pointermove", (e) => {
      const c = e.target.closest && e.target.closest(".bento-card,.mini-fc,.quiz-item-card,.quick-tile,.lec-card-item");
      if (!c) return;
      const r = c.getBoundingClientRect();
      c.style.setProperty("--mx", e.clientX - r.left + "px");
      c.style.setProperty("--my", e.clientY - r.top + "px");
    }, { passive: true });
  });
})();
