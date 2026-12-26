import { liveCat } from "./cat.js";
import { FPS, MEETING } from "./data.js";
import { $, $$, clamp, levelsOf, spoken, sungShare, toss } from "./kit.js";
import { onMotion, still } from "./motion.js";
import { floor, meow, onMusic, resonance, rung, sfx } from "./sound.js";

const NARROW = matchMedia("(max-width: 47rem)");
const FINE = matchMedia("(hover: hover) and (pointer: fine)");
const SLEEP_MS = 25000;
const GROGGY_MS = 1500;
const SAY_MS = 3400;
const OWN_RATE = 8000;
const OWN_SECONDS = 1800;
const OWN_BYTES = 120e6;
const LINES = [
  ["喵～", "calm"],
  ["喵？", "ask"],
  ["錄音留在你的電腦，我只負責聽。", "short"],
  ["要不要先給我幾個熱詞？", "ask"],
  ["再摸下去，字幕就要對不上了。", "calm"],
];
const SPOTS = {
  sting: [310, 140, 416, 280],
  l: [40, 128, 140, 262],
  r: [204, 128, 304, 262],
};

const meetingLevels = levelsOf(MEETING.levels);
const meetingCues = MEETING.runs.hotPunct.map(([start, end, speaker, text], i) => ({
  start,
  end,
  speaker,
  text,
  bare: MEETING.runs.hot[i][3],
  share: sungShare(meetingLevels, start, end),
}));

async function readOwn(file, seconds) {
  if (!(seconds <= OWN_SECONDS) || file.size > OWN_BYTES) return {};
  const buffer = await new OfflineAudioContext(2, 1, OWN_RATE).decodeAudioData(await file.arrayBuffer());
  const size = OWN_RATE / FPS;
  const count = Math.ceil(buffer.length / size);
  const loudness = (channel) => {
    const data = buffer.getChannelData(channel);
    return Float32Array.from({ length: count }, (_, i) => {
      let sum = 0;
      const end = Math.min(data.length, (i + 1) * size);
      for (let k = i * size; k < end; k++) sum += data[k] ** 2;
      return Math.sqrt(sum / size);
    });
  };
  const left = loudness(0);
  const right = buffer.numberOfChannels > 1 ? loudness(1) : left;
  const both = left.map((value, i) => Math.max(value, right[i]));
  const top = [...both].sort((a, b) => a - b)[Math.floor(count * 0.98)] || 1;
  return {
    levels: Array.from(both, (value) => Math.min(1, value / top) ** 0.7),
    sides: buffer.numberOfChannels > 1 ? Array.from(left, (value, i) => (right[i] - value) / (right[i] + value + 1e-5)) : null,
  };
}

export function setUpStage() {
  const hero = $("[data-hero]");
  const button = $("[data-cat]");
  const svg = $("[data-live-cat]");
  const cat = liveCat(svg);
  const stage = $("[data-stage]");
  const play = $("[data-play]");
  const label = $("[data-play-label]");
  const seek = $("[data-seek]");
  const wave = $("[data-wave]");
  const chart = $("[data-wave-bars]");
  const note = $("[data-note]");
  const own = $("[data-own]");
  const picker = $("[data-pick]");
  const ktv = $("[data-ktv]");
  const catLine = $("[data-cat-line]");
  const catStatus = $("[data-cat-status]");
  const lines = $$("[data-ktv-line]").map((line) => ({ who: $(".ktv__who", line), text: $(".ktv__text", line) }));
  const names = lines.map(({ who }) => who.textContent);
  const meeting = { audio: $("[data-meeting]"), levels: meetingLevels, seconds: MEETING.seconds, cues: meetingCues, idle: label.textContent };
  let track = meeting;
  let bars = [];
  let frame = 0;
  let shown = -1;
  let blinked = -1;
  let bare = false;
  let line = 0;
  let sayTimer = 0;
  let sleepTimer = 0;
  let blinkTimer = 0;
  let wokenAt = -Infinity;
  let grooving = false;
  let grooveFrame = 0;
  const beats = new Float32Array(21);

  const playing = () => !track.audio.paused && !track.audio.ended;
  const cueAt = (time) => {
    const at = track.cues.findIndex((cue) => time < cue.end);
    return at < 0 ? track.cues.length - 1 : at;
  };

  function drawBars() {
    const count = NARROW.matches ? 92 : 184;
    chart.setAttribute("viewBox", `0 0 ${count * 3} 100`);
    bars = Array.from({ length: count }, (_, i) => {
      const { levels, seconds, cues } = track;
      const step = (levels?.length ?? count) / count;
      const peak = levels ? Math.max(...levels.slice(Math.floor(i * step), Math.max(Math.floor(i * step) + 1, Math.ceil((i + 1) * step)))) : 0.12;
      const time = ((i + 0.5) / count) * seconds;
      const height = 5 + peak * 95;
      const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      rect.setAttribute("x", i * 3 + 0.5);
      rect.setAttribute("width", 2);
      rect.setAttribute("rx", 1);
      rect.setAttribute("y", (100 - height) / 2);
      rect.setAttribute("height", height);
      return { rect, time, speaker: cues ? cues[cueAt(time)].speaker : 1 };
    });
    chart.replaceChildren(...bars.map(({ rect }) => rect));
  }

  const put = ({ text }, words, share) => {
    if (text.textContent !== words) text.textContent = words;
    text.style.setProperty("--p", (share * 100).toFixed(2));
  };

  function renderMeeting(time) {
    const at = cueAt(time);
    const cue = track.cues[at];
    const share = cue.share(time);
    const words = ({ text, bare: plain }) => (bare ? plain : text);
    const other = ({ speaker }) => speaker !== cue.speaker;
    const next = track.cues.slice(at + 1).find(other);
    const previous = track.cues.slice(0, at).findLast(other);
    put(lines[cue.speaker - 1], words(cue), share);
    if (next && (!previous || track.cues[at - 1].speaker === cue.speaker || share > 0.35)) put(lines[next.speaker - 1], words(next), 0);
    else if (previous) put(lines[previous.speaker - 1], words(previous), 1);
    seek.setAttribute("aria-valuetext", `${Math.floor(time)} 秒，說話者 ${cue.speaker}：${words(cue)}`);
    if (!playing()) return;
    svg.dataset.side = cue.speaker;
    if (shown !== at) {
      cat.turn(cue.speaker === 1 ? -1 : 1);
      if (at !== blinked) cat.blink();
      blinked = at;
    }
    shown = at;
  }

  function renderOwn(time) {
    put(lines[0], track.name, time / track.seconds);
    put(lines[1], track.words, 0);
    seek.setAttribute("aria-valuetext", spoken(time));
    if (!playing()) return;
    const at = Math.floor(time * FPS);
    const near = track.sides?.slice(Math.max(0, at - 6), at + 6) ?? [];
    const side = clamp((near.reduce((sum, value) => sum + value, 0) / Math.max(1, near.length)) * 3, -1, 1);
    cat.turn(side);
    if (Math.abs(side) > 0.35) svg.dataset.side = side < 0 ? 1 : 2;
    else delete svg.dataset.side;
  }

  const render = () => {
    const time = Math.min(track.audio.currentTime, track.seconds);
    if (track.cues) renderMeeting(time);
    else renderOwn(time);
    for (const bar of bars) bar.rect.setAttribute("class", bar.time <= time && time > 0 ? `on${bar.speaker}` : "");
    seek.value = time;
    if (playing()) cat.level(track.levels ? (track.levels[Math.floor(time * FPS)] ?? 0) : 0.4);
    else if (!grooving) cat.level(0);
  };

  const loop = () => {
    render();
    frame = playing() ? requestAnimationFrame(loop) : 0;
  };
  const stop = () => track.audio.pause();

  const settle = () => {
    const on = playing();
    stage.classList.toggle("is-playing", on);
    label.textContent = on ? "暫停" : track.audio.currentTime > 0 && !track.audio.ended ? "繼續播放" : track.idle;
    cat.attend(on || grooving);
    if (!on) {
      delete svg.dataset.side;
      shown = -1;
      cat.turn(0);
      floor.release(stop);
    }
    render();
  };

  function listen(audio) {
    audio.addEventListener("play", () => {
      hush();
      awake();
      settle();
      if (!frame) frame = requestAnimationFrame(loop);
    });
    for (const type of ["pause", "ended", "seeked"]) audio.addEventListener(type, settle);
  }

  function start() {
    if (track.audio.ended) track.audio.currentTime = 0;
    floor.claim(stop);
    track.audio.play().catch(settle);
  }

  function hush() {
    clearTimeout(sayTimer);
    ktv.classList.remove("is-cat");
  }

  function say(words) {
    catStatus.textContent = `聽喵：${words}`;
    if (playing()) return;
    catLine.textContent = words;
    ktv.classList.remove("is-cat");
    void ktv.offsetWidth;
    ktv.classList.add("is-cat");
    clearTimeout(sayTimer);
    sayTimer = setTimeout(hush, SAY_MS);
  }

  function react([words, kind]) {
    meow(kind).catch(() => {});
    cat.hop();
    cat.twitch("l");
    cat.twitch("r");
    cat.attend(true);
    setTimeout(() => cat.attend(playing() || grooving), 900);
    say(words);
  }

  function awake() {
    clearTimeout(sleepTimer);
    if (svg.classList.contains("is-asleep")) {
      svg.classList.remove("is-asleep");
      wokenAt = performance.now();
      cat.twitch("l");
      cat.twitch("r");
    }
    if (!still()) sleepTimer = setTimeout(() => !playing() && !grooving && svg.classList.add("is-asleep"), SLEEP_MS);
  }

  function scheduleBlink() {
    clearTimeout(blinkTimer);
    blinkTimer = setTimeout(() => {
      if (!still() && !svg.classList.contains("is-asleep")) cat.blink();
      scheduleBlink();
    }, 2600 + Math.random() * 4400);
  }

  function punctuate() {
    bare = !bare;
    cat.whip();
    sfx(bare ? "off" : "on");
    hush();
    if (track.cues) render();
    if (track.cues) catStatus.textContent = bare ? "標點收起來了。" : "標點放回去了。";
    else say(bare ? "標點先收起來。" : "標點放好了。");
  }

  function spotAt(event) {
    if (!event.detail) return null;
    const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(svg.getScreenCTM().inverse());
    return Object.keys(SPOTS).find((name) => {
      const [left, top, right, bottom] = SPOTS[name];
      return point.x > left && point.x < right && point.y > top && point.y < bottom;
    });
  }

  button.addEventListener("pointermove", (event) => {
    const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(svg.getScreenCTM().inverse());
    const [left, top, right, bottom] = SPOTS.sting;
    button.classList.toggle("is-sting", point.x > left && point.x < right && point.y > top && point.y < bottom);
  });
  button.addEventListener("click", (event) => {
    const groggy = performance.now() - wokenAt < GROGGY_MS;
    wokenAt = -Infinity;
    if (groggy) return react(["喵。這一段沒有字幕。", "ask"]);
    const spot = spotAt(event);
    if (spot === "sting") return punctuate();
    if (spot) {
      cat.twitch(spot);
      return rung(spot === "r" ? 2 : 0);
    }
    react(LINES[line++ % LINES.length]);
  });

  play.addEventListener("click", () => (playing() ? track.audio.pause() : start()));
  seek.addEventListener("input", () => {
    const { audio } = track;
    const time = Number(seek.value);
    hush();
    if (audio.readyState >= HTMLMediaElement.HAVE_METADATA) {
      audio.currentTime = time;
      return render();
    }
    audio.addEventListener("loadedmetadata", () => (audio.currentTime = time), { once: true });
    audio.load();
  });

  if (FINE.matches) {
    wave.addEventListener("pointermove", (event) => {
      const box = wave.getBoundingClientRect();
      const at = clamp((event.clientX - box.left) / box.width, 0, 1);
      wave.style.setProperty("--ghost", `${at * 100}%`);
      if (track.cues && !playing()) {
        hush();
        renderMeeting(at * track.seconds);
      }
      stage.classList.add("is-pointing");
    });
    wave.addEventListener("pointerleave", () => {
      stage.classList.remove("is-pointing");
      render();
    });
    hero.addEventListener("pointermove", (event) => {
      if (playing()) return;
      const box = svg.getBoundingClientRect();
      cat.turn(clamp((event.clientX - box.left - box.width * 0.25) / (innerWidth * 0.42), -1, 1));
    });
    hero.addEventListener("pointerleave", () => playing() || cat.turn(0));
  }

  function use(next) {
    if (playing()) track.audio.pause();
    if (track.url && track !== next) URL.revokeObjectURL(track.url);
    track = next;
    seek.max = track.seconds;
    drawBars();
    stage.classList.toggle("is-own", !track.cues);
    own.hidden = Boolean(track.cues);
    note.hidden = !track.cues;
    lines.forEach(({ who }, i) => (who.textContent = track.cues ? names[i] : ["你的錄音", "聽喵"][i]));
    settle();
  }

  async function take(file, from) {
    hush();
    awake();
    if (!/^(audio|video)\//.test(file.type)) return react(["這個不是錄音，我聽不懂。", "ask"]);
    const url = URL.createObjectURL(file);
    const audio = new Audio();
    audio.preload = "metadata";
    const ready = new Promise((resolve, reject) => {
      audio.addEventListener("loadedmetadata", resolve, { once: true });
      audio.addEventListener("error", reject, { once: true });
    });
    audio.src = url;
    const face = svg.getBoundingClientRect();
    const mouth = { x: face.left + face.width * 0.25, y: face.top + face.height * 0.86 };
    svg.classList.add("is-attentive");
    await Promise.allSettled([ready, toss(file.name, from ?? { x: innerWidth / 2, y: innerHeight }, mouth)]);
    try {
      await ready;
    } catch {
      URL.revokeObjectURL(url);
      return react(["這個檔案瀏覽器打不開，換一個試試。", "ask"]);
    }
    cat.hop();
    meow("short").catch(() => {});
    const seconds = Number.isFinite(audio.duration) ? audio.duration : 0;
    const pc = $('input[name="pc"]:checked');
    const wait = seconds * Number(pc.value);
    const words = seconds ? `${spoken(seconds)}的錄音，用 ${$("b", pc.nextElementSibling).textContent} 大約寫 ${spoken(wait < 120 ? wait : Math.round(wait / 60) * 60)}。` : "收到了，但讀不出長度。";
    const next = { audio, url, name: file.name, words, seconds: seconds || 1, idle: "播放你的錄音" };
    listen(audio);
    use(next);
    catStatus.textContent = `聽喵：${words}`;
    if (seconds) document.dispatchEvent(new CustomEvent("own-recording", { detail: seconds }));
    const read = await readOwn(file, seconds).catch(() => ({}));
    if (track !== next) return;
    Object.assign(next, read);
    drawBars();
    render();
  }

  $("[data-pick-open]").addEventListener("click", () => picker.click());
  picker.addEventListener("change", () => {
    if (picker.files.length) take(picker.files[0]);
    picker.value = "";
  });
  $("[data-own-back]").addEventListener("click", () => {
    use(meeting);
    play.focus();
  });

  let over = 0;
  const carriesFile = (event) => event.dataTransfer?.types.includes("Files");
  addEventListener("dragenter", (event) => {
    if (!carriesFile(event)) return;
    over++;
    awake();
    hero.classList.add("is-dropping");
    cat.turn(-0.3, 0.3);
  });
  addEventListener("dragleave", (event) => {
    if (!carriesFile(event) || --over > 0) return;
    over = 0;
    hero.classList.remove("is-dropping");
    cat.turn(0);
  });
  addEventListener("dragover", (event) => carriesFile(event) && event.preventDefault());
  addEventListener("drop", (event) => {
    if (!carriesFile(event)) return;
    event.preventDefault();
    over = 0;
    hero.classList.remove("is-dropping");
    const [file] = event.dataTransfer.files;
    if (!file) return;
    if (hero.getBoundingClientRect().bottom < innerHeight * 0.5) scrollTo({ top: 0, behavior: "instant" });
    take(file, { x: event.clientX, y: event.clientY });
  });

  const groove = () => {
    if (!grooving) return (grooveFrame = 0);
    if (resonance(beats)) {
      const beat = Math.max(...beats.slice(0, 8)) ** 2;
      svg.style.setProperty("--beat", still() ? 0 : beat.toFixed(3));
      if (!playing()) cat.level(beat);
    }
    grooveFrame = requestAnimationFrame(groove);
  };
  onMusic((on) => {
    grooving = on;
    svg.classList.toggle("is-grooving", on);
    cat.attend(on || playing());
    if (on) awake();
    else {
      svg.style.setProperty("--beat", 0);
      if (!playing()) cat.level(0);
    }
    if (on && !grooveFrame) grooveFrame = requestAnimationFrame(groove);
  });

  for (const type of ["pointerdown", "pointermove", "keydown", "wheel", "touchstart", "scroll"]) addEventListener(type, awake, { passive: true });
  onMotion((off) => {
    if (off) svg.classList.remove("is-asleep");
    awake();
  });

  listen(meeting.audio);
  drawBars();
  render();
  awake();
  scheduleBlink();
  return { react };
}
