import { bannerChart, knit, YARN_COLORS } from "./newyear-2027-knit.js";
import { createCat, draw } from "./newyear-2027-cat.js";

const VERSES = ["字字成章是好年", "聲聲入耳皆佳話"];
const WIDTH = 420;
const ABOVE = 140;
const BELOW = 20;
const UNIT = 2;
const SIDE = 64;
const TALLEST = 3;
const TYPING_REST = 900;

function paintBanner(canvas, verse, size, ratio) {
  const cloth = knit(bannerChart(verse), size);
  const margin = size * 3;
  const fringe = size * 9;
  const height = Math.round(window.innerHeight * ratio);
  const top = Math.round((height - cloth.height) / 2);
  canvas.width = cloth.width + margin * 2;
  canvas.height = top + cloth.height + fringe;
  canvas.style.width = `${canvas.width / ratio}px`;
  const ctx = canvas.getContext("2d");
  const middle = canvas.width / 2;
  const knot = top - size * 22;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.strokeStyle = YARN_COLORS.red;
  ctx.lineWidth = size * 0.9;
  ctx.beginPath();
  ctx.moveTo(middle, 0);
  ctx.lineTo(middle, knot);
  ctx.moveTo(margin, top - size);
  ctx.lineTo(middle, knot);
  ctx.lineTo(canvas.width - margin, top - size);
  ctx.stroke();
  for (const [width, colors] of [[2.5, [YARN_COLORS.ink]], [1.3, [YARN_COLORS.cream, YARN_COLORS.red]]]) {
    ctx.lineWidth = width * size;
    for (let index = 0; index < 13; index += 1) {
      const x = margin + (2.4 + index * 2.6) * size;
      ctx.strokeStyle = colors[index % colors.length];
      ctx.beginPath();
      ctx.moveTo(x, top + cloth.height);
      ctx.lineTo(x, canvas.height - size * (index % 2 ? 2.6 : 1.6));
      ctx.stroke();
    }
  }
  ctx.fillStyle = YARN_COLORS.ink;
  ctx.fillRect(margin - size, top, cloth.width + size * 2, cloth.height + size);
  ctx.drawImage(cloth, margin, top);
  for (const [width, color] of [[4.4, YARN_COLORS.ink], [2.4, YARN_COLORS.gold]]) {
    ctx.lineWidth = width * size;
    ctx.strokeStyle = color;
    ctx.beginPath();
    ctx.moveTo(margin - size * 0.2, top);
    ctx.lineTo(canvas.width - margin + size * 0.2, top);
    ctx.stroke();
  }
}

export function dressDoor() {
  const dialog = document.getElementById("login-dialog");
  const secret = document.getElementById("login-secret");
  const off = new AbortController();
  const { signal } = off;
  const cat = createCat();
  const frame = { class: "ny-door ny-porch", viewBox: `0 0 ${WIDTH} ${ABOVE + BELOW}`, "aria-hidden": "true" };
  const rear = draw("svg", frame, cat.back);
  const front = draw("svg", { ...frame, class: "ny-door ny-porch ny-paws" }, cat.front);
  const banners = VERSES.map((verse, index) => {
    const canvas = document.createElement("canvas");
    canvas.className = `ny-door ny-banner ${index ? "ny-right" : "ny-left"}`;
    canvas.setAttribute("aria-hidden", "true");
    return canvas;
  });
  const middle = 156;
  const root = middle + 84 * UNIT;
  cat.place({ x: middle, edge: ABOVE, scale: (52 * UNIT) / 250, unit: UNIT });
  cat.pose({ x: root - 40 * UNIT, y: ABOVE - 25 * UNIT, turn: 0, lean: -32, root, edge: ABOVE });
  cat.look(middle + 20, ABOVE + 200);
  let painted = "";
  let rest = 0;

  function hang() {
    if (!dialog.open) return;
    const ratio = window.devicePixelRatio;
    const rows = bannerChart(VERSES[0]).rows;
    const size = Math.floor(Math.min(TALLEST, (window.innerHeight - 72) / rows) * ratio);
    const shown = size / ratio >= 2 && window.innerWidth >= WIDTH + 2 * (SIDE + (42 * size) / ratio + 16);
    for (const banner of banners) banner.hidden = !shown;
    const key = `${size} ${ratio} ${window.innerHeight}`;
    if (!shown || key === painted) return;
    painted = key;
    banners.forEach((banner, index) => paintBanner(banner, VERSES[index], size, ratio));
  }

  function perch() {
    if (!dialog.open) return;
    const { top, width } = dialog.getBoundingClientRect();
    const room = top >= ((ABOVE - 2) * width) / WIDTH;
    for (const node of [rear, front]) node.classList.toggle("ny-off", !room);
    dialog.classList.toggle("ny-decked", room);
  }

  function dress() {
    perch();
    hang();
  }

  secret.addEventListener("input", () => {
    cat.open(false);
    clearTimeout(rest);
    rest = setTimeout(cat.open, TYPING_REST, true);
  }, { signal });
  window.addEventListener("resize", dress, { signal });
  const openings = new MutationObserver(dress);
  openings.observe(dialog, { attributes: true, attributeFilter: ["open"] });
  const sizes = new ResizeObserver(perch);
  dialog.append(rear, front, ...banners);
  sizes.observe(dialog);
  dress();

  return () => {
    off.abort();
    openings.disconnect();
    sizes.disconnect();
    clearTimeout(rest);
    dialog.classList.remove("ny-decked");
    for (const node of [rear, front, ...banners]) node.remove();
  };
}
