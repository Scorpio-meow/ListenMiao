import { phrasesOn } from "./newyear-2027-days.js";
import { SCARF_ROWS, YARN_COLORS, knit, scarfChart, sketch } from "./newyear-2027-knit.js";
import { CHIN, createCat, draw } from "./newyear-2027-cat.js";
import { dressDoor } from "./newyear-2027-door.js";
import { createSound, tuneFor } from "./newyear-2027-sound.js";

const MARK = "mark.svg";
const MARK_2027 = "newyear-2027-mark.svg";
const IDLE_TEXT = "沒有字幕";
const WORK_TEXT = "辨識中…";
const DONE_TEXT = "完成";
const LAST_JOB = "breeze-asr:job";
const LAST_JOB_WAIT = 10000;
const SHIELD = 400;
const RECENT = 800;
const CAT_ROWS = 60;
const FLOOR_ROWS = 12;
const FRINGE = 7;
const BIGGEST = 4;
const NARROW_HEIGHT = 240;
const NARROW_SHARE = 0.36;
const SMALLEST = 1;
const SPARE = 13;
const HEAD_SIDE = 29;
const WORK_TICK = 84;
const PACE = 7.3;
const BEAT = 0.2;
const ROLL = 45;
const SECRETS = new Map([[5, "咩咩咩"], [10, "喵喵喵"]]);

const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const mix = (from, to, part) => from + (to - from) * part;
const smooth = (value) => value * value * (3 - 2 * value);

function button(name, ...parts) {
  const node = document.createElement("button");
  node.type = "button";
  node.className = name;
  node.append(...parts);
  return node;
}

function hint(...parts) {
  const node = document.createElement("span");
  node.className = "visually-hidden";
  node.append(...parts);
  return node;
}

function checkbox(name) {
  const node = document.createElement("label");
  const box = document.createElement("input");
  const text = document.createElement("span");
  node.className = name;
  box.type = "checkbox";
  text.textContent = "新年音效";
  node.append(box, text);
  return { node, box };
}

function spoken({ text, lang }) {
  const node = document.createElement("span");
  node.lang = lang;
  node.textContent = text;
  return node;
}

function jobId() {
  try {
    return localStorage.getItem(LAST_JOB);
  } catch {
    return null;
  }
}

export function dressUp(today, putAway) {
  const off = new AbortController();
  const { signal } = off;
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const narrow = matchMedia("(max-width: 899px)");
  const empty = document.getElementById("grid-empty");
  const scroller = empty.parentElement;
  const meter = document.getElementById("eta");
  const meterBox = document.getElementById("eta-wrap");
  const announcer = document.getElementById("announcer");
  const status = document.getElementById("status-line");

  const cat = createCat();
  const rear = draw("svg", { class: "ny-layer", "aria-hidden": "true" }, cat.back);
  const cloth = document.createElement("canvas");
  cloth.className = "ny-cloth";
  cloth.setAttribute("aria-hidden", "true");
  const ctx = cloth.getContext("2d");
  const thread = draw("path", { class: "ny-thread" });
  const shadow = draw("ellipse", { class: "ny-shadow" });
  const ballTurn = draw("g", {},
    draw("circle", { r: 50, class: "ny-ball-skin" }),
    draw("path", { class: "ny-ball-dark", d: "M-44 -12C-20 -34 18 -36 38 -24M-46 6C-20 -18 22 -20 45 -8M-43 22C-18 0 22 -4 47 9" }),
    draw("path", { class: "ny-ball-light", d: "M-36 30C-28 12 -8 2 2 -45M-22 40C-12 22 8 10 20 -40M-4 45C6 30 24 16 33 -30" }),
    draw("path", { class: "ny-ball-dark", d: "M8 45C22 38 38 28 45 18" }),
  );
  const ballNode = draw("g", { class: "ny-ball" }, ballTurn);
  const front = draw("svg", { class: "ny-layer", "aria-hidden": "true" }, shadow, cat.front, thread, ballNode);
  cat.front.before(thread);
  const scarfName = hint();
  const petButton = button("ny-hit ny-pet", hint("摸摸聽喵"));
  const scarfButton = button("ny-hit ny-scarf", scarfName);
  const closeButton = button("link-btn ny-close", "收起新年裝扮");
  const soundSwitch = checkbox("tb-check ny-sound");
  const soundRow = checkbox("share-row ny-sound-row");
  const tools = document.createElement("div");
  tools.className = "ny-tools";
  tools.append(soundSwitch.node, closeButton);
  const scene = document.createElement("div");
  scene.className = "ny-scene";
  scene.hidden = true;
  scene.append(rear, cloth, petButton, scarfButton, tools, front);
  empty.after(scene);
  document.getElementById("newyear-2027")?.parentElement.after(soundRow.node);
  const showSound = (on) => {
    for (const { box } of [soundSwitch, soundRow]) box.checked = on;
  };
  const sound = createSound(showSound);
  showSound(sound.on);

  let day = today;
  let nextDay = today;
  let job = null;
  let byPointer = false;
  let touched = -RECENT;
  let shield = 0;
  let pool = phrasesOn(day);
  let turn = 0;
  let line = -1;
  let phrase = pool[0];
  let mode = "off";
  let chart = null;
  let fabric = null;
  let plan = null;
  let room = null;
  let knitted = 0;
  let shown = -1;
  let ratio = 0;
  let pose = null;
  let motion = null;
  let frame = 0;
  let last = 0;
  let worker = 0;
  let dip = 0;
  let pets = 0;
  let grabbed = null;
  let played = false;
  let ready = false;
  let waiting = 0;
  const ball = { x: 0, y: 0, vx: 0, vy: 0, angle: 0, r: 0, awake: false, placed: false, dropped: false };

  const lively = () => !still.matches;

  const covered = () => document.querySelector("dialog[open]") !== null;

  function space() {
    const width = scroller.clientWidth;
    if (narrow.matches) return { width, height: Math.min(NARROW_HEIGHT, Math.floor(window.innerHeight * NARROW_SHARE)) };
    const above = scene.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop;
    return { width, height: Math.floor(scroller.clientHeight - above) - 1 };
  }

  function layout() {
    const { width, height } = space();
    const ratioPx = window.devicePixelRatio;
    const rows = CAT_ROWS + SCARF_ROWS + FLOOR_ROWS;
    const spare = tools.offsetHeight + 12;
    const fit = (cols) => {
      const unit = Math.min(BIGGEST, (width - 16) / (cols + FRINGE * 2), (height - (narrow.matches ? 0 : spare)) / rows);
      return narrow.matches && unit * FLOOR_ROWS < spare ? Math.min(unit, (height - spare) / (rows - FLOOR_ROWS)) : unit;
    };
    const chartFor = (text) => {
      const full = scarfChart(text, false);
      return fit(full.cols) < 1.6 ? scarfChart(text, true) : full;
    };
    const next = chartFor(phrase.text);
    const daily = fit(chartFor(pool[0].text).cols);
    const pixels = Math.floor(Math.min(daily, fit(next.cols)) * ratioPx);
    if (pixels / ratioPx < SMALLEST || pixels < 2) return false;
    const unit = pixels / ratioPx;
    const wide = next.cols * unit;
    const roomy = width - wide - FRINGE * 2 * unit > SPARE * 2 * unit;
    const foot = narrow.matches ? Math.max(0, spare - FLOOR_ROWS * unit) : spare;
    const largest = Math.floor(daily * ratioPx) / ratioPx;
    const tall = narrow.matches ? Math.ceil((rows - FLOOR_ROWS) * largest + Math.max(spare, FLOOR_ROWS * largest)) : height;
    scene.style.height = `${tall}px`;
    const left = Math.round(((width - wide) / 2 - (roomy ? 4 * unit : 0)) * ratioPx) / ratioPx;
    const top = Math.round((Math.max(0, (tall - foot - rows * unit) / 2) + CAT_ROWS * unit) * ratioPx) / ratioPx;
    const middle = left + clamp(wide * 0.27, 0, 42 * unit);
    chart = next;
    room = { width, height: tall, unit, pixels, ratioPx, left, top, wide, right: left + wide, middle, floor: top + (SCARF_ROWS + FLOOR_ROWS) * unit, roomy, slack: 34 * unit };
    cloth.width = (next.cols + FRINGE * 2) * pixels;
    cloth.height = (SCARF_ROWS + 14) * pixels;
    cloth.style.width = `${cloth.width / ratioPx}px`;
    cloth.style.height = `${cloth.height / ratioPx}px`;
    cloth.style.left = `${left - FRINGE * unit}px`;
    cloth.style.top = `${top - 2 * unit}px`;
    fabric = drape(knit(next, pixels), true);
    plan = drape(sketch(next, pixels, dark.matches ? { paper: "#2a2827", grid: "#383432", mark: "#6d3236" } : { paper: "#fbf7ef", grid: "#ebe3d5", mark: "#eab9b6" }), false);
    shown = -1;
    cat.place({ x: middle, edge: top, scale: (52 * unit) / 250, unit });
    thread.setAttribute("stroke-width", Math.max(1.5, unit * 0.9));
    const size = { left: `${middle - 41 * unit}px`, top: `${top - 52 * unit}px`, width: `${82 * unit}px`, height: `${50 * unit}px` };
    Object.assign(petButton.style, size);
    Object.assign(scarfButton.style, { left: `${left}px`, top: `${top}px`, width: `${wide}px`, height: `${(SCARF_ROWS + 3) * unit}px` });
    return true;
  }

  const sag = (x) => {
    const { middle, right, left, unit } = room;
    const part = x > middle ? (x - middle) / (right - middle) : (middle - x) / (middle - left) / 2;
    return Math.round(3.4 * unit * part ** 1.7 * room.ratioPx) / room.ratioPx;
  };
  const edgeX = () => room.left + knitted * room.unit;

  function fringes(pen, atRight) {
    const { pixels, left, right, ratioPx } = room;
    const base = atRight ? (FRINGE + chart.cols) * pixels : FRINGE * pixels;
    const fall = sag(atRight ? right : left) * ratioPx;
    const way = atRight ? 1 : -1;
    pen.lineCap = "round";
    for (const [width, colors] of [[2.5, [YARN_COLORS.ink]], [1.3, [YARN_COLORS.cream, YARN_COLORS.red]]]) {
      pen.lineWidth = width * pixels;
      for (let index = 0; index < 13; index += 1) {
        const y = (2 + 1.4 + index * 2.6) * pixels + fall;
        pen.strokeStyle = colors[index % colors.length];
        pen.beginPath();
        pen.moveTo(base, y);
        pen.quadraticCurveTo(base + way * 3 * pixels, y, base + way * (index % 2 ? 4.9 : 5.5) * pixels, y + 1.9 * pixels);
        pen.stroke();
      }
    }
  }

  function drape(flat, finished) {
    const { pixels, left, unit, ratioPx } = room;
    const sheet = document.createElement("canvas");
    sheet.width = cloth.width;
    sheet.height = cloth.height;
    const pen = sheet.getContext("2d");
    const tall = SCARF_ROWS * pixels;
    const rim = Math.max(1, Math.round(pixels * 1.1));
    const fall = (column) => 2 * pixels + sag(left + column * unit) * ratioPx;
    if (finished) {
      fringes(pen, false);
      fringes(pen, true);
      pen.fillStyle = YARN_COLORS.ink;
      pen.fillRect(FRINGE * pixels - rim, fall(0), rim, tall);
      pen.fillRect((FRINGE + chart.cols) * pixels, fall(chart.cols), rim, tall);
    }
    for (let column = 0; column < chart.cols; column += 1) {
      const x = (FRINGE + column) * pixels;
      const y = fall(column);
      if (finished) pen.fillRect(x, y - rim, pixels, tall + rim * 2);
      pen.drawImage(flat, column * pixels, 0, pixels, tall, x, y, pixels, tall);
    }
    return sheet;
  }

  function paintCloth() {
    const done = Math.round(knitted);
    if (done === shown) return;
    shown = done;
    const { width, height } = cloth;
    const seam = done >= chart.cols ? width : (FRINGE + done) * room.pixels;
    ctx.clearRect(0, 0, width, height);
    ctx.drawImage(fabric, 0, 0, seam, height, 0, 0, seam, height);
    if (seam < width) ctx.drawImage(plan, seam, 0, width - seam, height, seam, 0, width - seam, height);
  }

  function restPose() {
    const { right, unit, middle, top } = room;
    const root = Math.min(right - 9 * unit, middle + 84 * unit);
    return { x: root - 39 * unit, y: top - 25 * unit, turn: 0, lean: -32, root, edge: top };
  }

  function workPose() {
    const { unit, top, right, middle } = room;
    const x = edgeX();
    const headRight = middle + HEAD_SIDE * unit;
    const clear = smooth(clamp((x - headRight + 14 * unit) / (20 * unit), 0, 1));
    const late = smooth(clamp((x - right + 50 * unit) / (26 * unit), 0, 1));
    return {
      x,
      y: top + sag(x) + (19 - dip * 4) * unit,
      turn: mix(54, 0, clear) - late * 30,
      lean: mix(-4, -40, clear) - late * 26,
      root: clamp(x + 52 * unit, headRight + 30 * unit, right - 8.5 * unit),
      edge: top,
    };
  }

  const blend = (from, to, part) => Object.fromEntries(Object.keys(to).map((key) => [key, mix(from[key], to[key], part)]));

  function ballSize() {
    const { unit } = room;
    const left = 1 - knitted / chart.cols;
    return (room.roomy ? 4.6 : 3.6) * unit + left * 3.4 * unit;
  }

  function settleBall() {
    ball.r = ballSize();
    if (!ball.placed) {
      ball.x = room.roomy ? room.right + (FRINGE + 4) * room.unit + ball.r : room.width - ball.r - 6;
      ball.y = room.floor - ball.r;
      ball.placed = true;
      return;
    }
    ball.x = clamp(ball.x, ball.r, room.width - ball.r);
    ball.y = Math.min(ball.y, room.floor - ball.r);
  }

  function paintBall() {
    const { unit, floor } = room;
    ballNode.setAttribute("transform", `translate(${ball.x.toFixed(1)} ${ball.y.toFixed(1)}) scale(${(ball.r / 53).toFixed(3)})`);
    ballTurn.setAttribute("transform", `rotate(${ball.angle.toFixed(1)})`);
    const lift = clamp(1 - (floor - ball.r - ball.y) / (60 * unit), 0.25, 1);
    shadow.setAttribute("cx", ball.x);
    shadow.setAttribute("cy", floor);
    shadow.setAttribute("rx", ball.r * 0.95 * lift);
    shadow.setAttribute("ry", ball.r * 0.16 * lift);
    const knitting = pose && Math.round(knitted) < chart.cols;
    const x = knitting ? edgeX() : room.right;
    const y = room.top + sag(x) + (knitting ? 19 - dip * 4 : SCARF_ROWS - 3) * unit;
    const away = Math.hypot(ball.x - x, ball.y - y);
    const loose = Math.max(0, room.slack - away) * 0.5;
    const handle = Math.min(12 * unit, away * 0.35);
    const way = Math.sign(ball.x - x) || 1;
    const low = Math.min(floor, Math.max(y, ball.y) + loose);
    thread.setAttribute("d", `M${x} ${y}C${x + way * handle} ${mix(y, low, 0.8)} ${ball.x - way * (ball.r + handle)} ${low} ${ball.x - way * ball.r * 0.7} ${ball.y + ball.r * 0.5}`);
  }

  function paint() {
    cat.pose(pose);
    paintCloth();
    paintBall();
  }

  function rollBall(seconds) {
    if (!ball.awake || grabbed) return false;
    const floor = room.floor - ball.r;
    const { unit } = room;
    ball.vy += 520 * unit * seconds;
    ball.x += ball.vx * seconds;
    ball.y += ball.vy * seconds;
    if (ball.y > floor) {
      if (ball.dropped) sound.thud(clamp(ball.vy / (300 * unit), 0, 1));
      ball.dropped = false;
      ball.y = floor;
      ball.vy = Math.abs(ball.vy) > 46 * unit ? -ball.vy * 0.46 : 0;
      ball.vx *= 0.9;
    }
    if (ball.y < ball.r) {
      ball.y = ball.r;
      ball.vy = Math.abs(ball.vy) * 0.4;
    }
    if (ball.x < ball.r || ball.x > room.width - ball.r) {
      ball.x = clamp(ball.x, ball.r, room.width - ball.r);
      ball.vx *= -0.6;
    }
    if (ball.y === floor) ball.vx *= Math.exp(-1.9 * seconds);
    ball.angle += ((ball.vx * seconds) / ball.r) * 57.3;
    ball.awake = ball.vy !== 0 || ball.y < floor || Math.abs(ball.vx) > 2 * unit;
    return ball.awake;
  }

  function wake() {
    if (!frame && ready) {
      last = performance.now();
      frame = requestAnimationFrame(run);
    }
  }

  function run(now) {
    frame = 0;
    if (!ready) return;
    const seconds = Math.min(0.04, Math.max(0, (now - last) / 1000));
    last = now;
    let busy = false;
    if (motion) {
      motion.spent += seconds * 1000;
      const part = Math.min(1, motion.spent / motion.length);
      motion.step(part);
      busy = true;
      if (part === 1) {
        const { then } = motion;
        motion = null;
        then?.();
      }
    }
    busy = rollBall(seconds) || busy;
    if (!grabbed) {
      ball.r = mix(ball.r, ballSize(), 0.2);
      if (!ball.awake) ball.y = room.floor - ball.r;
    }
    if (ball.awake) cat.look(ball.x, ball.y);
    paint();
    if (busy || motion) frame = requestAnimationFrame(run);
  }

  function animate(length, step, then) {
    motion = { spent: 0, length, step, then };
    wake();
  }

  function knitTo(target, length, then) {
    const from = knitted;
    animate(length, (part) => {
      knitted = mix(from, target, part);
      dip = Math.abs(Math.sin(knitted * 0.9));
      pose = workPose();
      cat.look(pose.x, pose.y);
    }, then);
  }

  function goTo(target, length, then) {
    const from = { ...pose };
    animate(length, (part) => {
      dip = 0;
      pose = blend(from, typeof target === "function" ? target() : target, ease(part));
    }, then);
  }

  const tune = () => tuneFor(phrase.text.length, Math.max(0, line));

  function sing(length) {
    const step = (chart.end - chart.start) / phrase.text.length;
    const speed = length / 1000 / (chart.cols - knitted);
    const due = tune().map((note, index) => [note, (chart.start + step * (index + 1) - knitted) * speed]).filter(([, at]) => at > 0);
    sound.sing(due.map(([note]) => note), due.map(([, at]) => at));
  }

  function finishScarf(then, aloud = true) {
    const left = chart.cols - knitted;
    const length = Math.max(320 + (900 * left) / chart.cols, left * PACE);
    goTo(workPose, 260, () => {
      if (aloud) sing(length);
      knitTo(chart.cols, length, () => {
        then?.();
        goTo(restPose(), 420, () => cat.look(ball.x, ball.y));
      });
    });
  }

  function setLabel() {
    scarfName.replaceChildren("圍巾：", spoken(phrase), ...(mode === "work" ? [] : ["，換一句"]));
  }

  function tell(...parts) {
    announcer.replaceChildren(...parts);
  }

  function handFocusOver() {
    if (scene.contains(document.activeElement)) document.querySelector('input[name="view"]:checked')?.focus({ preventScroll: true });
  }

  function guard() {
    if (performance.now() - touched > RECENT || scene.hidden) return;
    const box = scroller.getBoundingClientRect();
    const cover = document.createElement("div");
    cover.className = "ny-shield";
    Object.assign(cover.style, { left: `${box.left}px`, top: `${box.top}px`, width: `${box.width}px`, height: `${box.height}px` });
    document.body.append(cover);
    shield = setTimeout(() => cover.remove(), SHIELD);
  }

  function halt() {
    handFocusOver();
    cancelAnimationFrame(frame);
    clearTimeout(worker);
    frame = 0;
    worker = 0;
    motion = null;
    grabbed = null;
    ready = false;
    scene.hidden = true;
  }

  function show(next) {
    phrase = next;
    setLabel();
    if (layout()) settleBall();
    else halt();
    return ready;
  }

  function rewrite(next) {
    const report = () => tell("圍巾織成「", spoken(next), "」");
    line += 1;
    sound.hold();
    if (!lively()) {
      if (!show(next)) return;
      knitted = chart.cols;
      pose = restPose();
      paint();
      report();
      sound.sing(tune(), tune().map((_, index) => index * BEAT));
      return;
    }
    const swap = () => {
      if (!show(next)) return;
      knitted = Math.min(knitted, chart.start);
      finishScarf(report);
    };
    if (knitted <= chart.start) {
      swap();
      return;
    }
    sound.roll();
    goTo(workPose, 180, () => knitTo(chart.start, 360, swap));
  }

  function nextPhrase() {
    if (mode !== "idle") return;
    turn = (turn + 1) % pool.length;
    rewrite(pool[turn]);
  }

  function pet() {
    cat.petted(lively());
    sound.meow();
    pets += 1;
    const secret = SECRETS.get(pets);
    if (pets >= 10) pets = 0;
    if (secret && mode === "idle") {
      rewrite({ text: secret, lang: "zh-Hant-TW" });
      return;
    }
    tell(lively() ? "聽喵瞇起眼睛，撥了一下毛線球" : "聽喵瞇起眼睛");
    if (!lively()) return;
    const way = ball.x > room.width / 2 ? -1 : 1;
    ball.vx = way * (34 + Math.random() * 26) * room.unit;
    ball.vy = -(95 + Math.random() * 40) * room.unit;
    ball.awake = true;
    wake();
  }

  function placeAtOnce() {
    scene.hidden = false;
    ready = layout();
    if (!ready) {
      halt();
      return false;
    }
    motion = null;
    settleBall();
    knitted = mode === "work" ? workTarget() : chart.cols;
    dip = 0;
    pose = mode === "work" ? workPose() : restPose();
    cat.look(pose.x, mode === "work" ? pose.y : ball.y);
    paint();
    return true;
  }

  function workTarget() {
    return chart.start + ratio * (chart.end - chart.start);
  }

  function work() {
    clearTimeout(worker);
    worker = 0;
    if (mode !== "work" || !ready || document.hidden || motion) return;
    const gap = workTarget() - knitted;
    if (gap < 0.5) {
      if (dip) {
        dip = 0;
        pose = workPose();
        paint();
      }
      return;
    }
    const before = Math.round(knitted);
    knitted += Math.min(gap, Math.max(0.34, gap * 0.1));
    if (!lively()) knitted = workTarget();
    if (Math.round(knitted) !== before) {
      dip = lively() && !dip ? 1 : 0;
      pose = workPose();
      cat.look(pose.x, pose.y);
      if (!grabbed && !ball.awake) {
        ball.r = ballSize();
        ball.y = room.floor - ball.r;
      }
      paint();
    }
    worker = setTimeout(work, WORK_TICK);
  }

  function readMeter() {
    if (meterBox.hidden) return;
    const match = /scaleX\(([\d.]+)\)/.exec(meter.style.transform);
    if (match) ratio = Math.max(ratio, Number(match[1]));
    if (!worker) work();
  }

  function applyDay() {
    if (day === nextDay) return;
    day = nextDay;
    pool = phrasesOn(day);
    turn = 0;
    phrase = pool[0];
  }

  function open() {
    knitted = chart.start;
    pose = workPose();
    ball.r = ballSize();
    ball.y = room.floor - ball.r;
    paint();
    if (covered()) return;
    played = true;
    finishScarf(null, false);
  }

  function enter(next) {
    const before = mode;
    if (next === before) return;
    mode = next;
    sound.hold();
    clearTimeout(worker);
    worker = 0;
    if (next === "off") {
      guard();
      halt();
      return;
    }
    if (next === "idle") applyDay();
    if (grabbed) grabbed.pulled = false;
    scarfButton.setAttribute("aria-disabled", String(next === "work"));
    if (next === "work") {
      ratio = 0;
      played = true;
    }
    setLabel();
    if (next === "work" && before === "idle" && lively() && ready) {
      goTo(workPose, 200, () => knitTo(chart.start, 420, () => work()));
      return;
    }
    if (!placeAtOnce()) return;
    if (next === "idle" && !played && lively() && !document.hidden) open();
  }

  function restart() {
    ratio = 0;
    motion = null;
    if (ready) placeAtOnce();
  }

  function keepWaiting() {
    waiting = setTimeout(() => {
      if (document.body.classList.contains("locked")) {
        keepWaiting();
        return;
      }
      waiting = -1;
      readState();
    }, LAST_JOB_WAIT);
  }

  function readState() {
    const text = empty.hidden ? "" : empty.textContent;
    if (text === WORK_TEXT) {
      const now = jobId();
      if (mode === "work" && now !== job) restart();
      job = now;
      enter("work");
      readMeter();
      return;
    }
    if (text !== IDLE_TEXT) {
      const done = mode === "work" && status.textContent === DONE_TEXT;
      enter("off");
      if (done) sound.done(job);
      if (done && empty.hidden) sweep();
      return;
    }
    if (waiting >= 0 && jobId() !== null) {
      if (!waiting) keepWaiting();
      return;
    }
    enter("idle");
  }

  function sweep() {
    if (!lively()) return;
    if (document.hidden) {
      document.addEventListener("visibilitychange", sweep, { once: true, signal });
      return;
    }
    const view = scroller.getBoundingClientRect();
    const text = document.createRange();
    const lines = [...document.querySelectorAll("#segments .cue-edit")].map((node) => {
      text.selectNodeContents(node);
      return text.getBoundingClientRect();
    }).filter((box) => box.width && box.bottom < Math.min(view.bottom, window.innerHeight) && box.top > view.top);
    document.addEventListener("scroll", () => {
      for (const line of document.querySelectorAll(".ny-sweep")) line.remove();
    }, { once: true, capture: true, signal });
    lines.slice(0, 24).forEach((box, index) => {
      const line = document.createElement("span");
      line.className = "ny-sweep";
      line.style.left = `${box.left}px`;
      line.style.top = `${box.bottom + 1}px`;
      line.style.width = `${box.width}px`;
      document.body.append(line);
      const play = line.animate([{ clipPath: "inset(0 100% 0 0)" }, { clipPath: "inset(0 0 0 0)", offset: 0.5 }, { clipPath: "inset(0 0 0 100%)" }], { duration: 720, delay: index * 22, easing: "ease-in-out", fill: "both" });
      play.finished.then(() => line.remove(), () => line.remove());
    });
  }

  function refit() {
    if (mode === "off") return;
    if (ready && space().width === room.width && (narrow.matches || space().height === room.height)) return;
    ball.placed = false;
    placeAtOnce();
    if (mode === "work") work();
  }

  function point(event) {
    const box = scene.getBoundingClientRect();
    return { x: event.clientX - box.left, y: event.clientY - box.top, time: event.timeStamp };
  }

  function pull() {
    if (mode !== "idle" || motion || !lively()) return;
    const x = room.right;
    const y = room.top + (SCARF_ROWS - 3) * room.unit;
    const taut = (Math.hypot(ball.x - x, ball.y - y) - room.slack) / room.unit;
    if (taut <= 0 && !grabbed.pulled) return;
    grabbed.pulled = true;
    knitted = clamp(chart.cols - taut * 1.6, chart.start, chart.cols);
  }

  function release() {
    if (!grabbed) return;
    const { pulled, speed } = grabbed;
    grabbed = null;
    if (!lively()) {
      ball.y = room.floor - ball.r;
      ball.awake = false;
      paint();
      sound.thud(0.5);
      return;
    }
    ball.vx = clamp(speed.x, -400 * room.unit, 400 * room.unit);
    ball.vy = clamp(speed.y, -400 * room.unit, 400 * room.unit);
    ball.awake = true;
    ball.dropped = true;
    if (pulled && mode === "idle") {
      if (knitted <= chart.start + 1) nextPhrase();
      else finishScarf();
    }
    wake();
  }

  ballNode.addEventListener("pointerdown", (event) => {
    if (event.button) return;
    event.preventDefault();
    ballNode.setPointerCapture(event.pointerId);
    const at = point(event);
    grabbed = { dx: ball.x - at.x, dy: ball.y - at.y, from: at, last: at, speed: { x: 0, y: 0 }, rolled: 0, pulled: false };
    ball.awake = false;
  }, { signal });
  ballNode.addEventListener("pointermove", (event) => {
    if (!grabbed) return;
    const at = point(event);
    const spent = Math.max(8, at.time - grabbed.last.time) / 1000;
    grabbed.speed = { x: mix(grabbed.speed.x, (at.x - grabbed.last.x) / spent, 0.5), y: mix(grabbed.speed.y, (at.y - grabbed.last.y) / spent, 0.5) };
    ball.angle += ((at.x - grabbed.last.x) / ball.r) * 57.3;
    grabbed.rolled += Math.hypot(at.x - grabbed.last.x, at.y - grabbed.last.y);
    if (grabbed.rolled > ROLL * room.unit) {
      grabbed.rolled = 0;
      sound.roll();
    }
    grabbed.last = at;
    ball.x = clamp(at.x + grabbed.dx, ball.r, room.width - ball.r);
    ball.y = clamp(at.y + grabbed.dy, ball.r, room.floor - ball.r);
    pull();
    cat.look(ball.x, ball.y);
    if (!motion) {
      pose = grabbed.pulled ? { ...pose, ...restPose() } : pose;
      wake();
    }
  }, { signal });
  for (const name of ["pointerup", "pointercancel", "lostpointercapture"]) ballNode.addEventListener(name, release, { signal });

  let glance = 0;
  window.addEventListener("pointermove", (event) => {
    if (mode !== "idle" || glance || motion || grabbed || ball.awake || covered() || event.pointerType !== "mouse" || !lively()) return;
    glance = requestAnimationFrame(() => {
      glance = 0;
      if (mode !== "idle") return;
      const at = point(event);
      cat.look(at.x, at.y);
    });
  }, { passive: true, signal });

  for (const node of [petButton, scarfButton]) node.addEventListener("mousedown", (event) => event.preventDefault(), { signal });
  scene.addEventListener("click", () => {
    touched = performance.now();
  }, { signal });
  document.addEventListener("close", () => {
    if (mode === "idle" && ready && !played && lively() && !covered()) open();
  }, { capture: true, signal });
  petButton.addEventListener("click", pet, { signal });
  scarfButton.addEventListener("click", nextPhrase, { signal });
  closeButton.addEventListener("click", putAway, { signal });
  for (const { box } of [soundSwitch, soundRow]) box.addEventListener("change", () => sound.choose(box.checked), { signal });
  for (const [type, pressed] of [["pointerdown", true], ["keydown", false]]) {
    soundSwitch.node.addEventListener(type, () => {
      byPointer = pressed;
    }, { signal });
  }
  soundSwitch.box.addEventListener("change", ({ target }) => {
    if (byPointer) target.blur();
  }, { signal });
  document.addEventListener("visibilitychange", () => {
    if (mode === "work") work();
  }, { signal });
  dark.addEventListener("change", () => {
    if (mode !== "off") placeAtOnce();
  }, { signal });
  still.addEventListener("change", () => {
    if (mode !== "off") placeAtOnce();
  }, { signal });

  const states = new MutationObserver(readState);
  states.observe(empty, { childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: ["hidden"] });
  const meters = new MutationObserver(readMeter);
  for (const node of [meter, meterBox]) meters.observe(node, { attributes: true, attributeFilter: ["style", "hidden"] });
  const sizes = new ResizeObserver(refit);
  sizes.observe(scroller);

  const marks = [...document.querySelectorAll(`img[src="${MARK}"]`)];
  for (const image of marks) image.src = MARK_2027;
  const undress = dressDoor();
  readState();

  return {
    setDay(next) {
      if (next === day && next === nextDay) return;
      nextDay = next;
      if (mode === "work") return;
      applyDay();
      setLabel();
      if (mode === "idle") placeAtOnce();
    },
    remove() {
      off.abort();
      states.disconnect();
      meters.disconnect();
      sizes.disconnect();
      clearTimeout(worker);
      clearTimeout(waiting);
      cancelAnimationFrame(frame);
      cancelAnimationFrame(glance);
      mode = "off";
      ready = false;
      clearTimeout(shield);
      sound.remove();
      soundRow.node.remove();
      handFocusOver();
      cat.remove();
      scene.remove();
      for (const node of document.querySelectorAll(".ny-sweep, .ny-shield")) node.remove();
      for (const image of marks) image.src = MARK;
      undress();
    },
  };
}
