import { FPS, MEETING, TAIGI_LEVELS } from "./data.js";
import { setUpDesk } from "./desk.js";
import { $, $$, clamp, levelsOf, make, playClip, restart, sungShare, toss } from "./kit.js";
import { onMotion, setMotion, still } from "./motion.js";
import { isOn, meow, rung, setChannel, sfx, tick } from "./sound.js";
import { setUpStage } from "./stage.js";
import { setUpStrings } from "./strings.js";

const FINE = matchMedia("(hover: hover) and (pointer: fine)");
const meetingLevels = levelsOf(MEETING.levels);

function setUpMenu() {
  const toggle = $("[data-menu-toggle]");
  const menu = $("[data-menu]");
  const set = (open) => {
    toggle.setAttribute("aria-expanded", String(open));
    menu.classList.toggle("is-open", open);
  };
  toggle.addEventListener("click", () => set(toggle.getAttribute("aria-expanded") !== "true"));
  menu.addEventListener("click", (event) => event.target.closest("a") && set(false));
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || toggle.getAttribute("aria-expanded") !== "true") return;
    set(false);
    toggle.focus();
  });
  document.addEventListener("click", (event) => !event.target.closest("[data-nav]") && set(false));
  const links = new Map($$('a[href^="#"]', menu).map((link) => [link.hash.slice(1), link]));
  const seen = new IntersectionObserver(
    (entries) => {
      for (const { target, isIntersecting } of entries) {
        if (isIntersecting) links.get(target.id).setAttribute("aria-current", "true");
        else links.get(target.id).removeAttribute("aria-current");
      }
    },
    { rootMargin: "-45% 0px -54% 0px" },
  );
  for (const id of links.keys()) seen.observe(document.getElementById(id));
}

const GLYPHS = 6;
const SPARE_MS = 6;

function* glyphRuns(sections) {
  const known = new Set();
  for (const section of sections) {
    const walker = document.createTreeWalker(section, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const { fontWeight, fontSize, fontFamily } = getComputedStyle(walker.currentNode.parentElement);
      const font = `${fontWeight} ${fontSize} ${fontFamily}`;
      const fresh = [...new Set(walker.currentNode.data.trim())].filter((glyph) => !known.has(font + glyph));
      for (const glyph of fresh) known.add(font + glyph);
      for (let i = 0; i < fresh.length; i += GLYPHS) yield [font, fresh.slice(i, i + GLYPHS).join("")];
    }
    yield null;
  }
}

function setUpLayout() {
  if (!document.documentElement.classList.contains("is-lazy")) return;
  const rest = $$("main > section:nth-of-type(n + 3)");
  const runs = glyphRuns([...rest]);
  const pen = document.createElement("canvas").getContext("2d");
  const lay = (count) => rest.splice(0, count).forEach((section) => section.classList.add("is-laid"));
  const work = (deadline) => {
    do {
      const { value } = runs.next();
      if (!value) {
        lay(1);
        break;
      }
      pen.font = value[0];
      pen.measureText(value[1]);
    } while (deadline.timeRemaining() > SPARE_MS);
    if (rest.length) requestIdleCallback(work);
  };
  if (document.readyState === "complete") requestIdleCallback(work);
  else addEventListener("load", () => requestIdleCallback(work), { once: true });
  document.addEventListener(
    "click",
    (event) => {
      const id = event.target.closest('a[href^="#"]')?.hash.slice(1);
      if (id) lay(rest.findIndex((section) => section.contains(document.getElementById(id))) + 1);
    },
    true,
  );
}

const HOT_WORDS = ["映像檔", "Word", "OpenVINO"];
const MISHEARD = ["印象檔", "為了", "openvino"];
let alias = "說話者";

function changedCharacters(before, after) {
  const a = [...before];
  const b = [...after];
  const table = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      table[i][j] = a[i] === b[j] ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1]);
    }
  }
  const fresh = new Set();
  let i = 0;
  let j = 0;
  while (j < b.length) {
    if (i < a.length && a[i] === b[j]) {
      i++;
      j++;
    } else if (i < a.length && table[i + 1][j] >= table[i][j + 1]) i++;
    else fresh.add(j++);
  }
  return fresh;
}

function captionNodes(text, fresh, hot) {
  const marks = new Map();
  for (const word of hot ? HOT_WORDS : MISHEARD) {
    const at = text.indexOf(word);
    if (at >= 0) marks.set(at, word);
  }
  const nodes = [];
  const push = (into, part, offset) => {
    [...part].forEach((ch, k) => {
      if (!fresh.has(offset + k)) return into.push(ch);
      const letter = document.createElement("i");
      letter.textContent = ch;
      into.push(letter);
    });
  };
  for (let at = 0; at < text.length; ) {
    const word = marks.get(at);
    if (word) {
      const mark = document.createElement("mark");
      if (!hot) mark.className = "bad";
      const inside = [];
      push(inside, word, at);
      mark.append(...inside);
      nodes.push(mark);
      at += word.length;
    } else {
      push(nodes, text[at], at);
      at++;
    }
  }
  return nodes;
}

function setUpLab() {
  const list = $("[data-script]");
  const result = $("[data-lab-result]");
  const state = { hot: true, punct: true, who: true };
  const cuesOf = () => MEETING.runs[state.hot ? (state.punct ? "hotPunct" : "hot") : state.punct ? "punct" : "plain"];
  let cues = cuesOf();
  let halt = () => {};

  const say = {
    hot: () =>
      state.hot
        ? "映像檔、Word、OpenVINO 都寫對了。"
        : "變成印象檔、為了、openvino。",
    punct: () => (state.punct ? "標點補上了，偶爾會停錯位置。" : "沒有標點。"),
    who: () => (state.who ? "分出兩位說話者。" : "不分說話者。"),
  };

  const hear = (line, start, end) => {
    if (line.classList.contains("is-playing")) return halt();
    const share = sungShare(meetingLevels, start, end);
    halt = playClip({
      src: "media/meeting.m4a",
      from: start,
      to: end,
      step: (time) => line.style.setProperty("--p", (share(time) * 100).toFixed(2)),
      end: () => line.classList.remove("is-playing"),
    });
    line.style.setProperty("--p", 0);
    line.classList.add("is-playing");
  };

  const draw = (animate) => {
    halt();
    const before = cues;
    cues = cuesOf();
    list.replaceChildren(
      ...cues.map(([start, end, speaker, text]) => {
        const old = before
          .filter((cue) => Math.min(cue[1], end) - Math.max(cue[0], start) > 0.2)
          .map((cue) => cue[3])
          .join("");
        const item = document.createElement("li");
        const name = document.createElement("b");
        const line = make("button", "script__line");
        item.className = `s${speaker}`;
        name.textContent = `${alias} ${speaker}`;
        line.type = "button";
        line.title = "播這一句";
        line.addEventListener("click", () => hear(line, start, end));
        line.append(...captionNodes(text, animate ? changedCharacters(old, text) : new Set(), state.hot));
        item.append(name, line);
        return item;
      }),
    );
  };

  $("[data-lab-switches]").addEventListener("click", (event) => {
    const button = event.target.closest("[data-opt]");
    if (!button) return;
    const { opt } = button.dataset;
    state[opt] = !state[opt];
    button.setAttribute("aria-checked", String(state[opt]));
    if (opt === "who") list.classList.toggle("is-anon", !state.who);
    else draw(true);
    for (const name of $$("b", list)) name.toggleAttribute("aria-hidden", !state.who);
    result.textContent = say[opt]();
  });
  draw(false);
}

function setUpLook() {
  const image = $("[data-screen] img");
  const group = $("[data-look]");
  group.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    rung($$("button", group).indexOf(button));
    for (const other of $$("button", group)) other.setAttribute("aria-pressed", String(other === button));
    image.style.setProperty("--z", 100 / Number(button.dataset.w));
    image.style.setProperty("--x", `${-button.dataset.x}%`);
    image.style.setProperty("--y", `${-button.dataset.y}%`);
  });
}

function setUpTabs(scope) {
  const list = $('[role="tablist"]', scope);
  const tabs = $$('[role="tab"]', list);
  const panelOf = (tab) => document.getElementById(tab.getAttribute("aria-controls"));
  let chosen;
  let laid = false;
  const center = () => {
    if (list.scrollWidth > list.clientWidth) list.scrollTo({ left: chosen.offsetLeft - (list.clientWidth - chosen.offsetWidth) / 2 });
  };
  const select = (tab, focus = false) => {
    chosen = tab;
    for (const other of tabs) {
      const on = other === tab;
      other.setAttribute("aria-selected", String(on));
      other.tabIndex = on ? 0 : -1;
      const panel = panelOf(other);
      if (panel.hasAttribute("tabindex")) panel.tabIndex = on ? 0 : -1;
      if (on) panel.removeAttribute("hidden");
      else panel.setAttribute("hidden", "until-found");
    }
    if (focus) tab.focus();
    if (laid) center();
  };
  list.addEventListener("click", (event) => {
    const tab = event.target.closest('[role="tab"]');
    if (!tab) return;
    select(tab);
    rung(tabs.indexOf(tab));
  });
  list.addEventListener("keydown", (event) => {
    const at = tabs.indexOf(event.target.closest('[role="tab"]'));
    if (at < 0) return;
    const to = {
      ArrowRight: at + 1,
      ArrowDown: at + 1,
      ArrowLeft: at - 1,
      ArrowUp: at - 1,
      Home: 0,
      End: tabs.length - 1,
    }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    const next = (to + tabs.length) % tabs.length;
    select(tabs[next], true);
    rung(next);
  });
  for (const tab of tabs) panelOf(tab).addEventListener("beforematch", () => select(tab));
  select(tabs.find((tab) => tab.getAttribute("aria-selected") === "true"));
  new ResizeObserver(() => {
    laid = true;
    center();
  }).observe(list);
  return { tabs, select };
}

function setUpSystemTab({ tabs, select }) {
  const platform = navigator.userAgentData?.platform ?? navigator.platform;
  const phone = /Android|iPhone|iPad|iPod/.test(navigator.userAgent) || (/Mac/.test(platform) && navigator.maxTouchPoints > 1);
  if (phone) return;
  const system = /Mac/.test(platform) ? "mac" : /Linux/.test(platform) ? "linux" : "win";
  select(tabs.find((tab) => tab.dataset.os === system));
}

function setUpCopy() {
  document.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-copy]");
    if (!button) return;
    const text = $("span", button);
    const code = $("code", button.parentElement);
    try {
      await navigator.clipboard.writeText(code.textContent);
      text.textContent = "已複製";
      sfx("right");
    } catch {
      getSelection().selectAllChildren(code);
      text.textContent = "已選取，請按複製鍵";
      sfx("no");
    }
    clearTimeout(button.timer);
    button.timer = setTimeout(() => (text.textContent = "複製"), 2000);
  });
}

function setUpSongs() {
  const all = $("[data-songs-all]");
  const songs = $$(".song").map((button) => {
    const text = $(".song__got", button);
    const from = Number(button.dataset.from ?? 0);
    const levels = TAIGI_LEVELS[button.dataset.levels] ? levelsOf(TAIGI_LEVELS[button.dataset.levels]) : meetingLevels;
    const to = Number(button.dataset.to ?? levels.length / FPS);
    const share = sungShare(levels, from, to);
    let stop = null;
    button.setAttribute("aria-pressed", "false");
    const play = (next) => {
      stop = playClip({
        src: button.dataset.src,
        from,
        to,
        step: (time) => text.style.setProperty("--p", (share(time) * 100).toFixed(2)),
        end: (whole) => {
          stop = null;
          button.classList.remove("is-playing");
          button.setAttribute("aria-pressed", "false");
          text.style.setProperty("--p", 0);
          next?.(whole);
        },
      });
      button.classList.add("is-playing");
      button.setAttribute("aria-pressed", "true");
    };
    button.addEventListener("click", () => (stop ? stop() : play()));
    return { play, halt: () => stop?.() };
  });
  let running = false;
  const finish = () => {
    running = false;
    all.textContent = "全部播放";
  };
  const chain = (i) => {
    if (!songs[i]) return finish();
    songs[i].play((whole) => (whole && running ? setTimeout(() => running && chain(i + 1), 450) : finish()));
  };
  all.addEventListener("click", () => {
    if (running) {
      finish();
      return songs.forEach(({ halt }) => halt());
    }
    running = true;
    all.textContent = "停止";
    chain(0);
  });
}

function setUpBurn() {
  const scope = $("[data-burn]");
  const range = $("input", scope);
  const video = $("video", scope);
  range.addEventListener("input", () => {
    range.parentElement.style.setProperty("--cut", `${range.value}%`);
    tick(range.value / 100);
  });
  $("[data-burn-play]").addEventListener("click", ({ currentTarget }) => {
    const open = scope.classList.toggle("is-open");
    currentTarget.textContent = open ? "回到比較" : "播放影片";
    if (open) video.play().catch(() => video.focus());
    else video.pause();
  });
}

function setUpTime() {
  const scope = $("[data-time]");
  const range = $("[data-time-range]");
  const length = $("[data-time-length]");
  const title = $("[data-time-title]");
  const value = $("[data-time-value]");
  const unit = $("[data-time-unit]");
  const status = $("[data-time-status]");
  let quiet = 0;
  let frame = 0;
  let now = Number(value.textContent);

  const lengthText = (minutes) => {
    const hours = Math.floor(minutes / 60);
    const rest = minutes % 60;
    return [hours && `${hours} 小時`, rest && `${rest} 分鐘`].filter(Boolean).join(" ");
  };
  const roll = (goal) => {
    cancelAnimationFrame(frame);
    const start = now;
    const began = performance.now();
    const step = (time) => {
      const t = still() ? 1 : clamp((time - began) / 380, 0, 1);
      now = start + (goal - start) * (1 - (1 - t) ** 3);
      value.textContent = Math.round(now);
      if (t < 1) frame = requestAnimationFrame(step);
    };
    step(began);
  };
  const update = (announce) => {
    const minutes = Number(range.value);
    const seconds = minutes * 60 * Number($("input:checked", scope).value);
    const short = seconds < 120;
    const goal = Math.round(short ? seconds : seconds / 60);
    length.textContent = lengthText(minutes);
    title.textContent = lengthText(minutes);
    range.setAttribute("aria-valuetext", lengthText(minutes));
    range.style.setProperty("--fill", `${((minutes - range.min) / (range.max - range.min)) * 100}%`);
    unit.textContent = short ? "秒" : "分鐘";
    roll(goal);
    if (!announce) return;
    clearTimeout(quiet);
    quiet = setTimeout(() => (status.textContent = `大約 ${goal} ${unit.textContent}`), 500);
  };
  const machines = $$('[name="pc"]', scope);
  scope.addEventListener("input", ({ target }) => {
    update(true);
    if (target === range) tick((range.value - range.min) / (range.max - range.min));
    else rung(machines.indexOf(target));
  });
  document.addEventListener("own-recording", ({ detail }) => {
    range.value = clamp(Math.round(detail / 300) * 5, range.min, range.max);
    update(false);
  });
  update(false);
}

const RACE_MS = 5200;

function setUpRace() {
  const scope = $("[data-race]");
  const button = $("[data-race-run]", scope);
  const lanes = $$("[data-ratio]", scope).map((lane) => ({ lane, ratio: Number(lane.dataset.ratio) }));
  const slowest = Math.max(...lanes.map(({ ratio }) => ratio));
  let frame = 0;
  const show = (t) => {
    for (const { lane, ratio } of lanes) {
      const share = ratio / slowest;
      lane.style.setProperty("--run", Math.min(1, t / share).toFixed(4));
      lane.classList.toggle("is-in", t >= share);
    }
    scope.classList.toggle("is-over", t >= 1);
  };
  const run = () => {
    cancelAnimationFrame(frame);
    if (still()) return show(1);
    const began = performance.now();
    let home = 0;
    const step = (now) => {
      const t = clamp((now - began) / RACE_MS, 0, 1);
      show(t);
      const arrived = lanes.filter(({ lane }) => lane.classList.contains("is-in")).length;
      if (arrived > home && t < 1) rung(home);
      home = arrived;
      if (t < 1) frame = requestAnimationFrame(step);
      else sfx("done");
    };
    frame = requestAnimationFrame(step);
  };
  button.addEventListener("click", run);
  new IntersectionObserver(
    ([entry], watcher) => {
      if (!entry.isIntersecting) return;
      watcher.disconnect();
      run();
    },
    { threshold: 0.4 },
  ).observe(scope);
  show(still() ? 1 : 0);
}

function setUpPlug() {
  const button = $("[data-plug]");
  const scope = $("[data-home]");
  const status = $("[data-plug-status]");
  button.addEventListener("click", () => {
    const off = button.getAttribute("aria-checked") !== "true";
    button.setAttribute("aria-checked", String(off));
    scope.classList.toggle("is-offline", off);
    sfx(off ? "unplug" : "plug");
    status.textContent = off
      ? "辨識、標點、分辨說話者、校對、匯出、燒字幕都照常。"
      : "接回來了，辨識還是用不到它。";
  });
}

const HAND_MS = 620;

function setUpShare() {
  const scope = $("[data-share]");
  const toOne = $("[data-share-to]");
  const toAll = $("[data-share-public]");
  const status = $("[data-share-status]");
  const own = $('[data-person="an"] [data-file="an-1"]', scope);
  const cards = [
    [$("[data-shared]", scope), () => toOne.checked || toAll.checked],
    [$("[data-public]", scope), () => toAll.checked],
  ];
  scope.addEventListener("change", () => {
    let flying = false;
    for (const [card, wanted] of cards) {
      const fresh = card.hidden && wanted();
      card.hidden = !wanted();
      if (!fresh || still()) continue;
      flying = true;
      const from = own.getBoundingClientRect();
      const to = card.getBoundingClientRect();
      const x = from.left - to.left;
      const y = from.top - to.top;
      card.animate(
        [
          { translate: `${x}px ${y}px`, rotate: "0deg" },
          { translate: `${x / 2}px ${y / 2 - 70}px`, rotate: "-7deg", offset: 0.5 },
          { translate: "0 0", rotate: "0deg" },
        ],
        { duration: HAND_MS, easing: "cubic-bezier(.3, .1, .3, 1)" },
      );
    }
    if (flying) {
      sfx("fly");
      sfx("land", { delay: HAND_MS / 1000 });
    }
    status.textContent = toAll.checked
      ? "阿哲和小婷都看得到小安的產品週會。"
      : toOne.checked
        ? "阿哲看得到小安的產品週會，小婷看不到。"
        : "只有小安和管理員看得到產品週會。";
  });
}

const LOG_AT = [0, 500, 2300, 3000];

function setUpLog() {
  const log = $("[data-log]");
  const whole = log.textContent;
  const lines = whole.split("\n");
  let timers = [];
  $("[data-log-run]").addEventListener("click", () => {
    timers.forEach(clearTimeout);
    if (still()) return (log.textContent = whole);
    log.style.minHeight = `${log.offsetHeight}px`;
    log.textContent = "";
    timers = lines.map((line, i) =>
      setTimeout(() => {
        log.append(`${i ? "\n" : ""}${line}`);
        if (i === lines.length - 1) sfx("right");
        else rung(i, 0.6);
      }, LOG_AT[i]),
    );
  });
}

function setUpFooter() {
  const sleeper = $("[data-cat-sleep]");
  const relay = $("[data-relay]");
  const sister = $("[data-sister]");
  let timer = 0;
  const wake = (kind) => {
    meow(kind).catch(() => {});
    sleeper.classList.add("is-awake");
    clearTimeout(timer);
    timer = setTimeout(() => sleeper.classList.remove("is-awake"), 2600);
  };
  sleeper.addEventListener("click", () => wake("ask"));
  relay.addEventListener("click", async () => {
    if (relay.disabled) return;
    wake("short");
    relay.disabled = true;
    sister.scrollIntoView({ block: "nearest", behavior: still() ? "instant" : "smooth" });
    await new Promise((resolve) => setTimeout(resolve, still() ? 0 : 420));
    await toss("產品週會.srt", relay, sister, { duration: 900, turn: 380, lift: 140 });
    restart(sister, "is-caught");
    setTimeout(() => {
      sister.classList.remove("is-caught");
      relay.disabled = false;
    }, 1600);
  });
}

function setUpPeek() {
  const button = $("[data-peek]");
  const places = [78, 12, 46, 62, 28];
  let at = 0;
  let timer = 0;
  button.addEventListener("click", () => {
    meow(at % 2 ? "ask" : "short").catch(() => {});
    if (still()) return button.style.setProperty("--at", `${places[++at % places.length]}%`);
    button.classList.add("is-down");
    clearTimeout(timer);
    timer = setTimeout(() => {
      button.style.setProperty("--at", `${places[++at % places.length]}%`);
      button.classList.remove("is-down");
    }, 420);
  });
}

function setUpEyes() {
  if (!FINE.matches) return;
  const near = new Set();
  const watcher = new IntersectionObserver((entries) => {
    for (const { target, isIntersecting } of entries) near[isIntersecting ? "add" : "delete"](target);
  });
  for (const svg of $$("[data-looks]")) watcher.observe(svg);
  let frame = 0;
  addEventListener(
    "pointermove",
    ({ clientX, clientY }) => {
      if (frame || still()) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        for (const svg of near) {
          const face = $("[data-face]", svg).getBoundingClientRect();
          const x = clientX - face.left - face.width / 2;
          const y = clientY - face.top - face.height / 2;
          const reach = Math.min(1, Math.hypot(x, y) / 260) / (Math.hypot(x, y) || 1);
          svg.style.setProperty("--look-x", `${(x * reach * 6).toFixed(1)}px`);
          svg.style.setProperty("--look-y", `${(y * reach * 6).toFixed(1)}px`);
        }
      });
    },
    { passive: true },
  );
}

function setUpHeadings() {
  const watcher = new IntersectionObserver(
    (entries) => {
      for (const { target, isIntersecting } of entries) {
        if (!isIntersecting) continue;
        watcher.unobserve(target);
        target.classList.replace("is-unsung", "is-sung");
        setTimeout(() => target.classList.remove("is-sung"), 1300);
      }
    },
    { rootMargin: "0px 0px -18% 0px" },
  );
  if (still()) return;
  const below = new IntersectionObserver((entries) => {
    below.disconnect();
    for (const { target, boundingClientRect } of entries) {
      if (still() || boundingClientRect.top < innerHeight) continue;
      for (const title of $$("h2", target)) {
        title.classList.add("is-unsung");
        watcher.observe(title);
      }
    }
  });
  for (const section of $$("main > section")) below.observe(section);
  onMotion((off) => off && $$(".is-unsung").forEach((title) => title.classList.remove("is-unsung")));
}

function setUpTune() {
  const scope = $("[data-tune]");
  const open = $("[data-tune-open]");
  const panel = $("[data-tune-panel]");
  const show = (on) => {
    open.setAttribute("aria-expanded", String(on));
    panel.hidden = !on;
  };
  open.addEventListener("click", () => show(panel.hidden));
  document.addEventListener("click", (event) => !scope.contains(event.target) && show(false));
  scope.addEventListener("focusout", ({ relatedTarget }) => relatedTarget && !scope.contains(relatedTarget) && show(false));
  scope.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || panel.hidden) return;
    show(false);
    open.focus();
  });
  const reflect = () => {
    for (const button of $$("[data-channel]", panel)) button.setAttribute("aria-checked", String(isOn(button.dataset.channel)));
    $("[data-motion-switch]", panel).setAttribute("aria-checked", String(!still()));
    open.classList.toggle("is-on", isOn("music") || isOn("effects"));
  };
  panel.addEventListener("click", (event) => {
    const button = event.target.closest('[role="switch"]');
    if (!button) return;
    const on = button.getAttribute("aria-checked") !== "true";
    if (button.dataset.channel) setChannel(button.dataset.channel, on);
    else setMotion(on);
    reflect();
  });
  onMotion(reflect);
  reflect();
}

function setUpTaps() {
  document.addEventListener("click", ({ target }) => {
    const control = target.closest('[role="switch"], a.btn');
    if (!control || control.matches("[data-channel], [data-plug]")) return;
    if (control.matches("a")) rung(0);
    else sfx(control.getAttribute("aria-checked") === "true" ? "on" : "off");
  });
  document.addEventListener("change", ({ target }) => target.matches('[type="checkbox"]') && sfx(target.checked ? "on" : "off"));
}

const ALIAS_MS = 12000;

function setUpSecrets(stage) {
  const brand = $(".brand");
  let typed = "";
  let timer = 0;
  const call = (word) => {
    for (const name of $$("[data-ktv-line] .ktv__who, [data-script] b")) name.textContent = name.textContent.replace(alias, word);
    alias = word;
  };
  brand.addEventListener("click", () => {
    if (scrollY > 2) return;
    restart(brand, "is-hop");
    stage.react(["已經在最上面了，喵。", "short"]);
  });
  document.addEventListener("play", () => restart(brand, "is-hop"), true);
  addEventListener("keydown", (event) => {
    if (event.isComposing || event.ctrlKey || event.metaKey || event.altKey || event.key.length !== 1) return;
    if (event.target.closest?.("input, textarea")) return;
    typed = (typed + event.key.toLowerCase()).slice(-4);
    if (typed !== "miao" && typed !== "meow") return;
    stage.react([typed === "miao" ? "聽到了，喵。" : "聽到了，喵喵。", "calm"]);
    typed = "";
    call("喵");
    clearTimeout(timer);
    timer = setTimeout(() => call("說話者"), ALIAS_MS);
  });
  console.info(
    "%c /\\_/\\\n( o.o )  聽喵 ListenMiao\n > ^ <%c\n\n打開開發者工具的你，要不要一起改進它？\nhttps://github.com/Scorpio-meow/ListenMiao/blob/main/CONTRIBUTING.md",
    "font: 700 13px/1.35 ui-monospace, monospace; color: #0b665f",
    "font: 12px/1.7 system-ui, sans-serif",
  );
}

setUpLayout();
setUpMenu();
setUpTune();
const stage = setUpStage();
setUpLab();
setUpSongs();
setUpDesk(() => stage.react(["三個都改對了，喵。", "calm"]));
setUpStrings();
setUpLook();
for (const scope of $$("[data-tabs]")) {
  const tabs = setUpTabs(scope);
  if (scope.matches("[data-os-tabs]")) setUpSystemTab(tabs);
}
setUpCopy();
setUpBurn();
setUpTime();
setUpRace();
setUpPlug();
setUpShare();
setUpLog();
setUpFooter();
setUpPeek();
setUpEyes();
setUpHeadings();
setUpTaps();
setUpSecrets(stage);
