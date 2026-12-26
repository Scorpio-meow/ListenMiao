import { liveCat } from "./cat.js";
import { $, clamp, save, srtTime, toSrt } from "./kit.js";
import { onMotion, still } from "./motion.js";
import { floor, loadStrings, NOTES, onMusic, pluck, resonance, restLead } from "./sound.js";
import { recognise, songs, stringFor } from "./songs.js";
import { createZither, shape } from "./zither.js";

const SPACING = 34;
const FEWEST = 7;
const REPLUCK_MS = 70;
const DECAY_LOW = 1100;
const DECAY_HIGH = 520;
const QUIET = 0.01;
const PHRASE_GAP = 0.9;
const LONGEST_GAP = 2;
const TAIL = 1.2;
const SHOWN = 9;
const POKES = 3;
const POKE_GAP = 900;
const LEAD = 80;
const COUNT_IN = 0.4;
const PACE = [0.7, 1.4];
const ENTRANCE = [-24, 13];
const HOVER = [7, 5];
const SCROLL = [5, 9];
const FINE = matchMedia("(hover: hover) and (pointer: fine)");

export function setUpStrings() {
  const scope = $("[data-strings]");
  const board = $("[data-board]", scope);
  const time = $("[data-play-time]", scope);
  const text = $("[data-play-text]", scope);
  const count = $("[data-play-count]", scope);
  const again = $("[data-play-again]", scope);
  const take = $("[data-play-save]", scope);
  const clear = $("[data-play-clear]", scope);
  const actor = $("[data-play-cat]", scope);
  const cat = liveCat(actor);
  const zither = createZither($("[data-zither]", scope), actor);
  const idle = text.textContent;
  const strings = NOTES.map((note, index) => {
    const kind = `string${index % 2 ? " string--odd" : ""}${index % 5 ? "" : " string--root"}`;
    const group = shape("g", kind);
    const wire = shape("path", `${kind} string__wire`);
    const mini = shape("use");
    const name = shape("text", "string__name");
    const share = index / (NOTES.length - 1);
    mini.setAttribute("href", "#cat-bridge");
    name.textContent = note;
    wire.style.setProperty("--thick", `${(4.4 - 2.4 * share).toFixed(1)}px`);
    group.append(mini, name);
    return { note, index, share, group, wire, mini, name, force: 0, at: -Infinity };
  });
  const music = new Float32Array(NOTES.length);
  let shown = [];
  let width = 0;
  let focus = strings[10];
  let frame = 0;
  let pointer = null;
  let notes = [];
  let replaying = [];
  let last = -Infinity;
  let elapsed = 0;
  let groove = false;
  let seen = false;
  let settle = 0;
  let pokes = 0;
  let poked = 0;
  let turn = 0;
  let before = 0;
  let hover = [0, 0];
  let entered = false;

  const energy = (s, now) => (now < s.at ? 0 : s.force * Math.exp((s.at - now) / (DECAY_LOW + (DECAY_HIGH - DECAY_LOW) * s.share)));

  function draw(now) {
    let alive = false;
    const calm = still();
    const humming = groove && seen && !calm && resonance(music);
    const hits = shown.map((s) => {
      const force = energy(s, now);
      if (s.at > now || force > QUIET) alive = true;
      const hum = humming ? music[s.index] ** 3 : 0;
      const speed = (7 + 8 * s.share) * 2 * Math.PI;
      const swing = force > QUIET ? force * 0.55 * Math.sin((speed * (now - s.at)) / 1000) : 0;
      const hit = Math.min(1, Math.max(force * 1.5, hum * 0.7));
      zither.pull(s, calm ? 0 : swing + hum * 0.25 * Math.sin((speed * now) / 1000 + s.index), calm || force <= QUIET ? 0 : force * Math.abs(Math.cos((now - s.at) / 110)));
      for (const node of [s.group, s.wire]) node.style.setProperty("--hit", hit.toFixed(2));
      return hit;
    });
    zither.light(hits);
    return alive || humming;
  }
  const tick = (now) => {
    const moving = zither.move((now - before) / 1000, still());
    before = now;
    frame = draw(now) || moving ? requestAnimationFrame(tick) : 0;
  };
  const kick = () => {
    if (frame || !shown.length) return;
    before = performance.now();
    frame = requestAnimationFrame(tick);
  };

  function layout() {
    const first = !shown.length;
    width = board.clientWidth;
    const total = clamp(Math.floor(width / SPACING), FEWEST, NOTES.length);
    const from = Math.floor((NOTES.length - total) / 2);
    shown = strings.slice(from, from + total);
    if (!shown.includes(focus)) focus = shown[Math.floor(total / 2)];
    zither.layout(width, board.clientHeight, shown);
    mark();
    if (first && !still()) {
      zither.turn(...ENTRANCE);
      zither.aim(...ENTRANCE);
    }
    draw(performance.now());
  }

  function lookAround() {
    if (!entered || pointer || still()) return;
    const box = board.getBoundingClientRect();
    const drift = clamp((box.top + box.height / 2) / innerHeight - 0.5, -0.6, 0.6);
    zither.aim(hover[0] * HOVER[0] - drift * SCROLL[0], hover[1] * HOVER[1] + drift * SCROLL[1]);
    kick();
  }

  const mark = () => strings.forEach((s) => s.group.classList.toggle("is-focus", s === focus));

  function cues() {
    const list = [];
    for (const { note, at, run } of notes) {
      const cue = list.at(-1);
      if (cue && cue.run === run && (run || at - cue.last <= PHRASE_GAP)) {
        cue.last = at;
        cue.names.push(note);
      } else list.push({ start: at, last: at, names: [note], run });
    }
    return list.map(({ start, last: end, names, run }, i) => ({
      start,
      end: Math.min(end + TAIL, list[i + 1]?.start ?? Infinity),
      names,
      run,
      text: run ? `♪ ${run.song.title} ♪` : names.map((name) => name.replace(/\d/, "")).join(" "),
    }));
  }

  function write() {
    const list = cues();
    const cue = list.at(-1);
    const empty = !cue;
    for (const button of [again, take, clear]) button.disabled = empty;
    time.textContent = empty ? "" : `${srtTime(cue.start)} --> ${srtTime(cue.end)}`;
    text.classList.toggle("is-song", Boolean(cue?.run));
    if (cue?.run) {
      text.textContent = cue.run.song.title;
      text.style.setProperty("--sing", `${(cue.run.done * 100).toFixed(1)}%`);
      count.textContent = cue.run.song.credit;
      return;
    }
    text.textContent = empty ? idle : `${cue.names.length > SHOWN ? "… " : ""}${cue.names.slice(-SHOWN).map((name) => name.replace(/\d/, "")).join(" ")}`;
    count.textContent = empty ? "" : `第 ${list.length} 段`;
  }

  function ring(s, force, delay = 0) {
    const at = performance.now() + delay;
    if (at - s.at < REPLUCK_MS) return false;
    s.at = at;
    s.force = force;
    kick();
    pluck(s.index, force, delay / 1000).catch(() => {});
    cat.attend(true);
    if (shown.includes(s)) cat.turn(clamp((s.points[1][0] / width - 0.36) * 2.4, -1, 1));
    clearTimeout(settle);
    settle = setTimeout(() => {
      cat.attend(false);
      cat.turn(0);
    }, delay + 1600);
    return true;
  }

  function play(s, force, delay = 0) {
    if (replaying.length) stopReplay();
    if (!ring(s, force, delay)) return;
    const now = (performance.now() + delay) / 1000;
    if (now - last > PHRASE_GAP) cat.whip();
    elapsed = notes.length ? elapsed + clamp(now - last, 0, LONGEST_GAP) : 0;
    last = now;
    notes.push({ note: s.note, at: elapsed, force });
    write();
    const own = notes.slice(notes.findLastIndex(({ run }) => run) + 1);
    const song = recognise(own.map(({ note }) => NOTES.indexOf(note)));
    if (song) perform(song, own.slice(-song.opening.length), delay / 1000);
  }

  function perform(song, played = [], wait = 0) {
    const run = { song, done: 0 };
    const from = song.opening[played.length - 1]?.beat ?? -1;
    const pace = played.length ? clamp((played.at(-1).at - played[0].at) / from / song.beat, ...PACE) : 1;
    const beat = song.beat * pace;
    const origin = performance.now() / 1000 + (played.length ? wait - from * beat : COUNT_IN);
    const base = played.length ? elapsed - from * beat : notes.length ? elapsed + LONGEST_GAP : 0;
    for (const note of played) note.run = run;
    floor.claim(stopReplay);
    again.textContent = "停止";
    cat.hop();
    replaying = song.events
      .filter((event) => event.beat > from)
      .map(({ index, beat: at, force }) => {
        const due = (origin + at * beat) * 1000;
        return setTimeout(() => {
          ring(strings[index], force, Math.max(0, due - performance.now()));
          last = due / 1000;
          elapsed = base + at * beat;
          notes.push({ note: NOTES[index], at: elapsed, force, run });
          run.done = Math.min(1, (at + 1) / song.length);
          write();
        }, Math.max(0, due - LEAD - performance.now()));
      });
    replaying.push(
      setTimeout(() => {
        stopReplay();
        cat.hop();
      }, (origin + song.length * beat) * 1000 - performance.now()),
    );
    if (played.length) write();
  }

  function poke() {
    const now = performance.now();
    pokes = now - poked < POKE_GAP ? pokes + 1 : 1;
    poked = now;
    cat.blink();
    cat.twitch(pokes % 2 ? "l" : "r");
    if (pokes < POKES) return;
    pokes = 0;
    perform(songs[turn++ % songs.length]);
  }

  function stopReplay() {
    replaying.forEach(clearTimeout);
    replaying = [];
    floor.release(stopReplay);
    again.textContent = "再彈一次";
  }

  function sweep(from, to, ms) {
    const force = clamp(0.35 + (Math.hypot(to[0] - from[0], to[1] - from[1]) / Math.max(1, ms)) * 0.45, 0.35, 1);
    for (const { s, t } of zither.crossed(from, to)) {
      if (s === pointer.held) pointer.held = null;
      else play(s, force, t * ms);
    }
  }

  const pointOf = (event) => {
    const box = board.getBoundingClientRect();
    return [event.clientX - box.left, event.clientY - box.top];
  };

  board.addEventListener("pointerdown", (event) => {
    const at = pointOf(event);
    const s = zither.nearest(at);
    pointer = { id: event.pointerId, at, time: event.timeStamp, held: s };
    if (event.pointerType !== "touch") board.setPointerCapture(event.pointerId);
    floor.stop?.();
    if (!s) {
      if (document.elementsFromPoint(event.clientX, event.clientY).some((node) => node !== actor && actor.contains(node))) poke();
      return;
    }
    focus = s;
    mark();
    play(s, 0.75);
  });
  board.addEventListener("pointermove", (event) => {
    if (pointer?.id !== event.pointerId) return;
    for (const step of event.getCoalescedEvents?.().length ? event.getCoalescedEvents() : [event]) {
      const at = pointOf(step);
      sweep(pointer.at, at, step.timeStamp - pointer.time);
      pointer.at = at;
      pointer.time = step.timeStamp;
    }
  });
  for (const type of ["pointerup", "pointercancel"]) board.addEventListener(type, () => (pointer = null));
  scope.addEventListener("pointermove", (event) => {
    if (!FINE.matches || pointer) return;
    const box = scope.getBoundingClientRect();
    hover = [clamp((event.clientX - box.left) / box.width - 0.5, -0.5, 0.5) * 2, clamp((event.clientY - box.top) / box.height - 0.5, -0.5, 0.5) * 2];
    lookAround();
  });
  scope.addEventListener("pointerleave", () => {
    hover = [0, 0];
    lookAround();
  });
  addEventListener("scroll", () => seen && lookAround(), { passive: true });
  board.addEventListener("keydown", (event) => {
    const at = shown.indexOf(focus);
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (step) {
      focus = shown[clamp(at + step, 0, shown.length - 1)];
      play(focus, 0.75);
    } else if (event.key === "Home" || event.key === "End") {
      const run = event.key === "End" ? shown : [...shown].reverse();
      run.forEach((s, i) => play(s, 0.6, i * 34));
      focus = run.at(-1);
    } else if (event.key === " " || event.key === "Enter") play(focus, 0.75);
    else if (stringFor(event.key, shown, focus) && !event.ctrlKey && !event.metaKey && !event.altKey) {
      focus = stringFor(event.key, shown, focus);
      play(focus, 0.75);
    } else return;
    event.preventDefault();
    mark();
  });

  again.addEventListener("click", () => {
    if (replaying.length) return stopReplay();
    floor.claim(stopReplay);
    again.textContent = "停止";
    const start = notes[0].at;
    replaying = notes.map(({ note, at, force }) => setTimeout(() => ring(strings[NOTES.indexOf(note)], force), (at - start) * 1000));
    replaying.push(
      setTimeout(stopReplay, (notes.at(-1).at - start + TAIL) * 1000),
    );
  });
  take.addEventListener("click", () => save("聽喵聽到的.srt", toSrt(cues())));
  clear.addEventListener("click", () => {
    stopReplay();
    notes = [];
    write();
    board.focus();
  });

  new IntersectionObserver(([entry]) => {
    seen = entry.isIntersecting;
    restLead(seen);
    if (!seen) {
      if (replaying.length) stopReplay();
      return;
    }
    loadStrings().catch(() => {});
    kick();
  }).observe(board);
  new IntersectionObserver(
    ([entry], watcher) => {
      if (!entry.isIntersecting) return;
      watcher.disconnect();
      entered = true;
      if (still()) return;
      shown.forEach((s, i) => {
        s.at = performance.now() + 250 + i * 34;
        s.force = 0.45;
      });
      lookAround();
    },
    { threshold: 0.5 },
  ).observe(board);
  document.addEventListener("visibilitychange", () => document.hidden && replaying.length && stopReplay());
  onMusic((on) => {
    groove = on;
    kick();
  });
  onMotion(() => {
    lookAround();
    kick();
  });
  new ResizeObserver(layout).observe(board);
  write();
}
