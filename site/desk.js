import { MEETING } from "./data.js";
import { $, $$, clamp, levelsOf, make, playClip, save, toSrt } from "./kit.js";
import { rung, sfx, tick } from "./sound.js";

const SRC = "media/meeting.m4a";
const SHORTEST = 0.3;
const HISTORY = 100;
const GOALS = [
  ["印象檔", "映像檔"],
  ["為了", "Word"],
  ["openvino", "OpenVINO"],
];
const levels = levelsOf(MEETING.levels);
const original = MEETING.runs.punct.map(([start, end, speaker, text]) => ({ start, end, speaker, text }));
const place = (seconds) => `${(seconds / MEETING.seconds) * 100}%`;
const stamp = (seconds) => `0:${seconds.toFixed(1).padStart(4, "0")}`;

export function setUpDesk(celebrate) {
  const scope = $("[data-desk]");
  const lane = $("[data-desk-lane]", scope);
  const head = $("[data-desk-head]", scope);
  const rows = $("[data-desk-rows]", scope);
  const status = $("[data-desk-status]", scope);
  const goals = $$("[data-goal]", scope);
  const nameFields = $$("[data-name]", scope);
  const act = Object.fromEntries($$("[data-act]", scope).map((button) => [button.dataset.act, button]));
  const edges = Object.fromEntries($$("[data-edge]", scope).map((button) => [button.dataset.edge, button]));
  const from = nameFields.map((field) => field.value);
  let cues = structuredClone(original);
  let names = [...from];
  let past = [];
  let at = 3;
  let caret = null;
  let stop = null;
  let done = false;
  let right = GOALS.map(() => false);

  const nameOf = (speaker) => names[speaker - 1] || from[speaker - 1];
  const keep = () => {
    past.push(JSON.stringify({ cues, names, at }));
    if (past.length > HISTORY) past.shift();
  };
  const say = (words) => (status.textContent = words);

  let width = 0;

  function drawWave() {
    const chart = $("[data-desk-wave]", scope);
    const count = 220;
    const step = levels.length / count;
    chart.setAttribute("viewBox", `0 0 ${count * 3} 100`);
    for (let i = 0; i < count; i++) {
      const high = 6 + 94 * Math.max(...levels.slice(Math.floor(i * step), Math.ceil((i + 1) * step)));
      const bar = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      for (const [key, value] of Object.entries({ x: i * 3 + 0.5, y: (100 - high) / 2, width: 2, height: high, rx: 1 })) bar.setAttribute(key, value);
      chart.append(bar);
    }
  }

  function grow(...areas) {
    for (const area of areas) area.style.height = "auto";
    const heights = areas.map((area) => area.scrollHeight);
    areas.forEach((area, i) => (area.style.height = `${heights[i]}px`));
  }

  function drawLane() {
    $$(".cue", lane).forEach((node) => node.remove());
    cues.forEach((cue, i) => {
      const block = make("button", `cue s${cue.speaker}${i === at ? " is-now" : ""}`);
      block.type = "button";
      block.tabIndex = -1;
      block.setAttribute("aria-hidden", "true");
      block.style.left = place(cue.start);
      block.style.width = place(cue.end - cue.start);
      block.addEventListener("click", () => {
        select(i);
        listen(i);
      });
      lane.append(block);
    });
    const cue = cues[at];
    for (const [key, edge] of Object.entries(edges)) {
      edge.style.left = place(cue[key]);
      edge.setAttribute("aria-valuenow", cue[key].toFixed(1));
      edge.setAttribute("aria-valuetext", `第 ${at + 1} 段${key === "start" ? "開始" : "結束"}，${cue[key].toFixed(1)} 秒`);
    }
  }

  function drawTimes() {
    $$("[data-row-time]", rows).forEach((node, i) => (node.textContent = `${stamp(cues[i].start)} – ${stamp(cues[i].end)}`));
  }

  function draw() {
    rows.replaceChildren(
      ...cues.map((cue, i) => {
        const row = make("li", `row s${cue.speaker}${i === at ? " is-now" : ""}`);
        const play = make("button", "row__play");
        const who = make("button", "row__who", nameOf(cue.speaker));
        const time = make("span", "row__time");
        const area = make("textarea", "row__text");
        play.type = who.type = "button";
        play.innerHTML = '<svg class="i-play" aria-hidden="true"><use href="#i-play"/></svg><svg class="i-pause" aria-hidden="true"><use href="#i-pause"/></svg>';
        play.setAttribute("aria-label", `播放第 ${i + 1} 段`);
        who.setAttribute("aria-label", `第 ${i + 1} 段是${nameOf(cue.speaker)}說的，按一下換人`);
        time.dataset.rowTime = "";
        area.rows = 1;
        area.spellcheck = false;
        area.value = cue.text;
        area.setAttribute("aria-label", `第 ${i + 1} 段字幕`);
        play.addEventListener("click", () => {
          select(i);
          listen(i);
        });
        who.addEventListener("click", () => {
          keep();
          cue.speaker = 3 - cue.speaker;
          at = i;
          draw();
          rung(cue.speaker === 1 ? 0 : 2);
          say(`第 ${i + 1} 段改成${nameOf(cue.speaker)}說的。`);
          $$(".row__who", rows)[i].focus();
        });
        area.addEventListener("focus", () => select(i));
        area.addEventListener("input", () => {
          if (!area.dirty) {
            keep();
            area.dirty = true;
          }
          cue.text = area.value.replace(/\n/g, " ");
          grow(area);
          act.undo.disabled = false;
          check();
        });
        area.addEventListener("blur", () => (area.dirty = false));
        for (const type of ["keyup", "click", "select", "blur"]) area.addEventListener(type, () => (caret = { i, at: area.selectionStart }));
        area.addEventListener("keydown", (event) => {
          if (event.key !== "Enter" || event.isComposing) return;
          event.preventDefault();
          $$(".row__text", rows)[i + (event.shiftKey ? -1 : 1)]?.focus();
        });
        row.append(play, time, who, area);
        return row;
      }),
    );
    if (width) grow(...$$(".row__text", rows));
    drawTimes();
    drawLane();
    act.undo.disabled = !past.length;
    act.merge.disabled = at >= cues.length - 1;
    check();
  }

  function select(i) {
    if (i === at) return;
    at = i;
    $$(".row", rows).forEach((row, k) => row.classList.toggle("is-now", k === at));
    act.merge.disabled = at >= cues.length - 1;
    drawLane();
  }

  function check() {
    const all = cues.map(({ text }) => text).join("\n");
    const fixed = GOALS.map(([wrong, right]) => !all.includes(wrong) && all.includes(right));
    goals.forEach((goal, i) => {
      goal.classList.toggle("is-done", fixed[i]);
      goal.textContent = GOALS[i][fixed[i] ? 1 : 0];
    });
    const whole = fixed.every(Boolean);
    if (whole && !done) {
      say("三個都對了，可以下載 SRT。");
      sfx("done");
      celebrate();
    } else if (fixed.some((ok, i) => ok && !right[i])) sfx("right");
    done = whole;
    right = fixed;
  }

  function listen(i) {
    if (stop) return stop();
    const cue = cues[i];
    const row = rows.children[i];
    row.classList.add("is-playing");
    stop = playClip({
      src: SRC,
      from: cue.start,
      to: cue.end,
      step: (time) => {
        head.style.left = place(time);
        head.hidden = false;
      },
      end: () => {
        stop = null;
        head.hidden = true;
        for (const playing of $$(".is-playing", rows)) playing.classList.remove("is-playing");
      },
    });
  }

  function split() {
    const cue = cues[at];
    const letters = cue.text.length;
    const cut = caret?.i === at && caret.at > 0 && caret.at < letters ? caret.at : Math.round(letters / 2);
    if (letters < 2 || cue.end - cue.start < SHORTEST * 2) {
      sfx("no");
      return say("這段太短，不能再分。");
    }
    keep();
    sfx("split");
    const middle = clamp(cue.start + ((cue.end - cue.start) * cut) / letters, cue.start + SHORTEST, cue.end - SHORTEST);
    cues.splice(at, 1, { ...cue, end: middle, text: cue.text.slice(0, cut).trim() }, { ...cue, start: middle, text: cue.text.slice(cut).trim() });
    draw();
    say(`第 ${at + 1} 段分成兩段。`);
  }

  function merge() {
    const next = cues[at + 1];
    if (!next) return;
    keep();
    sfx("join");
    const cue = cues[at];
    const gap = /[\w]$/.test(cue.text) || /^[\w]/.test(next.text) ? " " : "";
    cues.splice(at, 2, { ...cue, end: next.end, text: `${cue.text}${gap}${next.text}` });
    draw();
    say(`第 ${at + 1} 段合併了下一段。`);
  }

  function undo() {
    if (!past.length) return;
    ({ cues, names, at } = JSON.parse(past.pop()));
    nameFields.forEach((field, i) => (field.value = names[i]));
    draw();
    sfx("undo");
    say("已復原。");
  }

  function move(key, seconds) {
    const cue = cues[at];
    const [low, high] = key === "start" ? [cues[at - 1]?.end ?? 0, cue.end - SHORTEST] : [cue.start + SHORTEST, cues[at + 1]?.start ?? MEETING.seconds];
    cue[key] = Math.round(clamp(seconds, low, high) * 100) / 100;
    drawTimes();
    drawLane();
    tick(cue[key] / MEETING.seconds);
  }

  for (const [key, edge] of Object.entries(edges)) {
    edge.addEventListener("pointerdown", (event) => {
      keep();
      act.undo.disabled = false;
      edge.setPointerCapture(event.pointerId);
      const box = lane.getBoundingClientRect();
      const drag = (step) => move(key, ((step.clientX - box.left) / box.width) * MEETING.seconds);
      const drop = () => {
        edge.removeEventListener("pointermove", drag);
        say(`第 ${at + 1} 段是 ${cues[at].start.toFixed(1)} 到 ${cues[at].end.toFixed(1)} 秒。`);
      };
      edge.addEventListener("pointermove", drag);
      edge.addEventListener("lostpointercapture", drop, { once: true });
    });
    edge.addEventListener("keydown", (event) => {
      const step = { ArrowLeft: -0.1, ArrowDown: -0.1, ArrowRight: 0.1, ArrowUp: 0.1, PageDown: -0.5, PageUp: 0.5 }[event.key];
      if (!step) return;
      event.preventDefault();
      keep();
      act.undo.disabled = false;
      move(key, cues[at][key] + step);
    });
  }

  nameFields.forEach((field, i) => {
    field.addEventListener("focus", () => (field.before = names[i]));
    field.addEventListener("input", () => {
      if (field.before !== undefined) {
        keep();
        delete field.before;
      }
      names[i] = field.value.trim();
      $$(".row__who", rows).forEach((who, k) => (who.textContent = nameOf(cues[k].speaker)));
      act.undo.disabled = false;
    });
  });

  act.split.addEventListener("pointerdown", (event) => event.preventDefault());
  act.split.addEventListener("click", split);
  act.merge.addEventListener("click", merge);
  act.undo.addEventListener("click", undo);
  act.save.addEventListener("click", () => {
    save("產品週會.srt", toSrt(cues.map((cue) => ({ ...cue, text: `${nameOf(cue.speaker)}：${cue.text}` }))));
    sfx("right");
    say("已下載 產品週會.srt。");
  });
  new ResizeObserver(([{ contentRect }]) => {
    if (contentRect.width === width) return;
    width = contentRect.width;
    requestAnimationFrame(() => grow(...$$(".row__text", rows)));
  }).observe(rows);
  drawWave();
  draw();
}
