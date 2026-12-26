(() => {
  const KEY = "listenmiao-site:scheme";
  const root = document.documentElement;
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  let choice = null;

  const system = () => (dark.matches ? "dark" : "light");
  const buttons = () => document.querySelectorAll("[data-scheme-toggle]");

  const read = () => {
    try {
      const saved = localStorage.getItem(KEY);
      choice = saved === "dark" || saved === "light" ? saved : null;
    } catch {}
  };

  const save = () => {
    try {
      if (choice) localStorage.setItem(KEY, choice);
      else localStorage.removeItem(KEY);
    } catch {}
  };

  const reflect = () => {
    for (const button of buttons()) button.setAttribute("aria-checked", String((choice ?? system()) === "dark"));
  };

  const paint = () => {
    if (choice) root.dataset.scheme = choice;
    else delete root.dataset.scheme;
    for (const item of document.querySelectorAll('[media*="prefers-color-scheme"], [data-media]')) {
      item.dataset.media ??= item.getAttribute("media");
      const media = !choice ? item.dataset.media : item.dataset.media.includes(choice) ? "all" : "not all";
      if (item.getAttribute("media") !== media) item.setAttribute("media", media);
    }
  };

  const flip = () => {
    root.classList.add("is-flipping");
    paint();
    void root.offsetWidth;
    root.classList.remove("is-flipping");
  };

  const sync = () => {
    read();
    paint();
    reflect();
  };

  sync();
  const parsing = new MutationObserver(paint);
  if (choice) parsing.observe(root, { childList: true, subtree: true });
  document.addEventListener("DOMContentLoaded", () => {
    parsing.disconnect();
    sync();
  });
  dark.addEventListener("change", reflect);
  addEventListener("storage", sync);
  addEventListener("pageshow", ({ persisted }) => persisted && sync());

  document.addEventListener("click", ({ target }) => {
    const button = target.closest("[data-scheme-toggle]");
    if (!button) return;
    const next = (choice ?? system()) === "dark" ? "light" : "dark";
    choice = next === system() ? null : next;
    save();
    reflect();
    const moving = root.dataset.motion ? root.dataset.motion === "on" : !calm.matches;
    if (!moving || !document.startViewTransition) return flip();
    const { left, top, width, height } = button.getBoundingClientRect();
    root.style.setProperty("--from", `${left + width / 2}px ${top + height / 2}px`);
    document.startViewTransition(flip).ready.catch(() => {});
  });
})();
