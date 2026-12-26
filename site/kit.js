import { FPS } from "./data.js";
import { still } from "./motion.js";
import { floor, sfx } from "./sound.js";

const VOICED = 0.12;
const FLY_MS = 620;
const players = new Map();

export const $ = (selector, scope = document) => scope.querySelector(selector);
export const $$ = (selector, scope = document) => [...scope.querySelectorAll(selector)];
export const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
export const levelsOf = (text) => [...text].map((ch) => parseInt(ch, 36) / 35);

export function make(name, className, text) {
  const node = document.createElement(name);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

export function sungShare(levels, from, to) {
  const first = Math.round(from * FPS);
  const last = Math.min(levels.length, Math.round(to * FPS));
  const total = [0];
  for (let i = first; i < last; i++) total.push(total.at(-1) + (levels[i] > VOICED ? 1 : 0));
  return (time) => {
    const at = clamp((time - from) * FPS, 0, total.length - 1);
    const low = Math.floor(at);
    const high = Math.min(total.length - 1, low + 1);
    return (total[low] + (total[high] - total[low]) * (at - low)) / Math.max(1, total.at(-1));
  };
}

export function playClip({ src, from, to, step, end }) {
  if (!players.has(src)) players.set(src, new Audio(src));
  const audio = players.get(src);
  let frame = 0;
  let over = false;
  const finish = (whole) => {
    if (over) return;
    over = true;
    cancelAnimationFrame(frame);
    audio.pause();
    floor.release(stop);
    end?.(whole);
  };
  const stop = () => finish(false);
  const loop = () => {
    if (over) return;
    if (audio.ended || audio.currentTime >= to) return finish(true);
    step(audio.currentTime);
    frame = requestAnimationFrame(loop);
  };
  floor.claim(stop);
  audio.currentTime = from;
  audio.play().then(loop, stop);
  return stop;
}

const two = (value) => String(value).padStart(2, "0");

export function srtTime(seconds) {
  const ms = Math.round(seconds * 1000);
  return `${two(Math.floor(ms / 3600000))}:${two(Math.floor(ms / 60000) % 60)}:${two(Math.floor(ms / 1000) % 60)},${String(ms % 1000).padStart(3, "0")}`;
}

export const clock = (seconds) => `${Math.floor(seconds / 60)}:${two(Math.floor(seconds % 60))}`;

export function spoken(seconds) {
  const whole = Math.round(seconds);
  const parts = [
    [Math.floor(whole / 3600), "小時"],
    [Math.floor(whole / 60) % 60, "分"],
    [whole % 60, "秒"],
  ];
  return parts.filter(([value]) => value).map(([value, unit]) => `${value} ${unit}`).join(" ") || "0 秒";
}

export const toSrt = (cues) => cues.map(({ start, end, text }, i) => `${i + 1}\n${srtTime(start)} --> ${srtTime(end)}\n${text}\n`).join("\n");

export function save(name, text) {
  const link = make("a");
  link.href = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}

const middle = (target) => {
  if (target.x !== undefined && target.width === undefined) return target;
  const box = target.getBoundingClientRect();
  return { x: box.left + box.width / 2, y: box.top + box.height / 2 };
};

export async function toss(label, from, to, { duration = 700, turn = -200, shrink = 0.2, lift = 160 } = {}) {
  if (still()) return;
  const start = middle(from);
  const goal = middle(to);
  const card = make("div", "toss", label);
  card.setAttribute("aria-hidden", "true");
  document.body.append(card);
  const peak = Math.min(start.y, goal.y) - lift;
  const steps = 24;
  const frames = Array.from({ length: steps + 1 }, (_, i) => {
    const t = i / steps;
    const x = start.x + (goal.x - start.x) * t;
    const y = (1 - t) ** 2 * start.y + 2 * (1 - t) * t * peak + t ** 2 * goal.y;
    return { translate: `${x}px ${y}px`, rotate: `${turn * t}deg`, scale: 1 - (1 - shrink) * t ** 3 };
  });
  sfx("fly", { rate: FLY_MS / duration });
  await card.animate(frames, { duration, easing: "cubic-bezier(.35, .1, .5, 1)" }).finished.catch(() => {});
  card.remove();
  sfx("land");
}

export function restart(node, name) {
  node.classList.remove(name);
  void node.getBoundingClientRect();
  node.classList.add(name);
}
