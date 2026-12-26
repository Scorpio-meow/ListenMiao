import { still } from "./motion.js";

const HEAD_WIDTH = 344;
const STIFFNESS = 150;
const DAMPING = 15;
const MAX_STEP = 1 / 30;
const REST_EPSILON = 0.002;
const BLINK_MS = 150;
const HOP_MS = 620;

export function earPaths(side, turn) {
  const left = side === "l";
  const t = left ? turn : -turn;
  const at = (x, y) => `${(left ? x : HEAD_WIDTH - x).toFixed(1)} ${y.toFixed(1)}`;
  const tipX = 68 + t * 20;
  const tipY = 134 + Math.abs(t) * 6;
  const outer = Math.max(0, -t) * -6;
  const width = 1 - Math.max(0, -t) * 0.55;
  const cup = (x) => 74 + (x - 74) * width + t * 7;
  return {
    shell: `M${at(55, 262)}C${at(50 + outer, 234)} ${at(45 + outer + t * 8, 182)} ${at(tipX - 9, tipY + 13)}C${at(tipX - 4, tipY - 3)} ${at(tipX + 9, tipY - 4)} ${at(tipX + 17, tipY + 5)}C${at(108 + t * 10, 162)} ${at(130 + t * 4, 186)} ${at(142, 214)}L${at(120, 262)}Z`,
    cup: `M${at(cup(70), 226)}C${at(cup(63), 200)} ${at(cup(64), 176)} ${at(cup(72) + t * 8, 160)}C${at(cup(92) + t * 6, 174)} ${at(cup(108) + t * 3, 190)} ${at(cup(116), 208)}C${at(cup(102), 214)} ${at(cup(84), 220)} ${at(cup(70), 226)}Z`,
  };
}

function spring() {
  return { value: 0, speed: 0, goal: 0 };
}

function advance(s, dt) {
  s.speed += ((s.goal - s.value) * STIFFNESS - s.speed * DAMPING) * dt;
  s.value += s.speed * dt;
  if (Math.abs(s.goal - s.value) < REST_EPSILON && Math.abs(s.speed) < REST_EPSILON) {
    s.value = s.goal;
    s.speed = 0;
    return false;
  }
  return true;
}

export function liveCat(svg) {
  const parts = Object.fromEntries(
    ["l", "r"].map((side) => [
      side,
      {
        shell: svg.querySelector(`[data-ear-shell="${side}"]`),
        cup: svg.querySelector(`[data-ear-cup="${side}"]`),
        spring: spring(),
      },
    ]),
  );
  let frame = 0;
  let before = 0;

  const draw = () => {
    for (const [side, part] of Object.entries(parts)) {
      const d = earPaths(side, part.spring.value);
      part.shell.setAttribute("d", d.shell);
      part.cup.setAttribute("d", d.cup);
    }
  };

  const tick = (now) => {
    const dt = Math.min(MAX_STEP, (now - before) / 1000);
    before = now;
    const moving = Object.values(parts).map((part) => advance(part.spring, dt));
    draw();
    frame = moving.some(Boolean) ? requestAnimationFrame(tick) : 0;
  };

  const wake = () => {
    if (frame) return;
    before = performance.now();
    frame = requestAnimationFrame(tick);
  };

  const turn = (left, right = left) => {
    parts.l.spring.goal = left;
    parts.r.spring.goal = right;
    if (still()) {
      for (const part of Object.values(parts)) part.spring.value = part.spring.goal;
      draw();
    } else wake();
  };

  const pulse = (name, ms) => {
    if (still()) return;
    svg.classList.remove(name);
    void svg.getBoundingClientRect();
    svg.classList.add(name);
    setTimeout(() => svg.classList.remove(name), ms);
  };

  return {
    turn,
    twitch(side) {
      if (still()) return;
      parts[side].spring.speed += side === "l" ? -9 : 9;
      wake();
    },
    blink: () => pulse("is-blink", BLINK_MS),
    hop: () => pulse("is-hop", HOP_MS),
    attend: (on) => svg.classList.toggle("is-attentive", on),
    level: (value) => svg.style.setProperty("--level", value.toFixed(3)),
    whip: () => pulse("is-whip", 520),
  };
}
