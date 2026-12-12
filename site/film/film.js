const root = document.documentElement;
const video = document.querySelector("[data-watch-video]");
const frame = video.closest(".film__frame");
const chapters = [...document.querySelectorAll("[data-chapters] [data-start]")];
const still = matchMedia("(prefers-reduced-motion: reduce)");
let raf = 0;

const requested = (search) => {
  const t = new URLSearchParams(search).get("t");
  return t !== null && /^\d+$/.test(t) ? Number(t) : null;
};

const mark = () => {
  const t = video.currentTime;
  for (const link of chapters) {
    const start = Number(link.dataset.start);
    const end = Number(link.dataset.end);
    const on = t >= start && t < end;
    link.parentElement.classList.toggle("is-now", on);
    link.parentElement.style.setProperty("--p", on ? String((t - start) / (end - start)) : "0");
    if (on) link.setAttribute("aria-current", "true");
    else link.removeAttribute("aria-current");
  }
};

const loop = () => {
  mark();
  raf = video.paused ? 0 : requestAnimationFrame(loop);
};

const seek = (t) => {
  const apply = () => {
    if (t < video.duration) video.currentTime = t;
    mark();
  };
  if (video.readyState >= HTMLMediaElement.HAVE_METADATA) apply();
  else video.addEventListener("loadedmetadata", apply, { once: true });
};

const start = requested(location.search);
if (start !== null) seek(start);

for (const link of chapters) {
  link.addEventListener("click", (e) => {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    if (requested(new URL(link.href).search) === null) return;
    e.preventDefault();
    history.replaceState(null, "", link.href);
    seek(Number(link.dataset.start));
    video.play().catch(() => video.focus());
    const r = frame.getBoundingClientRect();
    if (r.top < parseFloat(getComputedStyle(root).scrollPaddingTop) || r.bottom > innerHeight) {
      frame.scrollIntoView({ block: "nearest", behavior: still.matches || root.dataset.motion === "paused" ? "instant" : "smooth" });
    }
  });
}

video.addEventListener("play", () => {
  if (!raf) raf = requestAnimationFrame(loop);
});
for (const type of ["pause", "seeked", "loadedmetadata"]) video.addEventListener(type, mark);
