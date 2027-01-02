const KEY = "listenmiao:newyear-2027-sound";
const CHANNEL = "listenmiao:newyear-2027";
const FILES = {
  done: "newyear-2027-done.mp3",
  notes: "newyear-2027-notes.mp3",
  meow: "newyear-2027-meow.mp3",
  roll: "newyear-2027-roll.mp3",
  thud: "newyear-2027-thud.mp3",
};
const RATE = 48000;
const ONSET = 0.001;
const LEAD = 0.002;
const SLOT = 1.5;
const RING = 1.4;
const FADE = 0.03;
const PATIENCE = 400;
const DONE_PATIENCE = 3000;
const ANSWER = 150;
const GONE = 3000;
const RETRY = 30000;
const NAP = 1000;
const LINES = {
  3: ["134", "543", "456", "321"],
  4: ["1345", "4323", "5654", "3421"],
  5: ["12345", "45423", "34565", "43201"],
};

export function tuneFor(count, turn) {
  if (LINES[count]) return [...LINES[count][turn % 4]].map(Number);
  const first = Math.floor(count / 2);
  return [...tuneFor(first, turn), ...tuneFor(count - first, turn + 1)];
}

function readChoice() {
  try {
    return localStorage.getItem(KEY) === "on";
  } catch {
    return false;
  }
}

function saveChoice(on) {
  try {
    if (on) localStorage.setItem(KEY, "on");
    else localStorage.removeItem(KEY);
  } catch {
    return;
  }
}

async function fetchSound(file) {
  const response = await fetch(file);
  if (!response.ok) throw new Error(file);
  const buffer = await new OfflineAudioContext(1, 1, RATE).decodeAudioData(await response.arrayBuffer());
  const first = buffer.getChannelData(0).findIndex((value) => Math.abs(value) > ONSET);
  return { buffer, onset: Math.max(0, first / buffer.sampleRate - LEAD) };
}

async function fetchAll() {
  const sounds = {};
  for (const [name, file] of Object.entries(FILES)) sounds[name] = await fetchSound(file);
  return sounds;
}

export function createSound(onChange) {
  const off = new AbortController();
  const { signal } = off;
  const me = Math.random();
  const peers = new Map();
  const claims = new Map();
  const voices = new Map();
  const channel = new BroadcastChannel(CHANNEL);
  const recorder = document.getElementById("record-btn");
  let on = readChoice();
  let alive = true;
  let kit = null;
  let failed = -RETRY;
  let ctx = null;
  let nap = 0;
  let resting = false;
  let told = false;

  const busy = () => recorder.disabled || recorder.getAttribute("aria-pressed") === "true" || [...document.querySelectorAll("audio, video")].some((media) => !media.paused);
  const muted = () => !alive || !on || busy() || document.body.classList.contains("locked");
  const quiet = () => muted() || peers.size > 0;
  const untouched = () => navigator.userActivation?.hasBeenActive === false;

  function load() {
    if (!kit && performance.now() - failed >= RETRY) {
      kit = fetchAll().catch(() => {
        kit = null;
        failed = performance.now();
        return null;
      });
    }
    return kit;
  }

  function rest() {
    clearTimeout(nap);
    nap = setTimeout(() => {
      if (voices.size || ctx?.state !== "running") return;
      resting = true;
      ctx.suspend().catch(() => {});
    }, NAP);
  }

  function stop(name) {
    for (const voice of voices.get(name) ?? []) {
      voice.level.gain.cancelScheduledValues(ctx.currentTime);
      voice.level.gain.setTargetAtTime(0, ctx.currentTime, FADE / 4);
      voice.node.stop(ctx.currentTime + FADE);
    }
    voices.delete(name);
  }

  function hush() {
    for (const name of [...voices.keys()]) stop(name);
  }

  function start(name, sound, { at = 0, gain = 1, rate = 1, from = 0, span } = {}) {
    const node = new AudioBufferSourceNode(ctx, { buffer: sound.buffer, playbackRate: rate });
    const level = new GainNode(ctx, { gain });
    const voice = { node, level };
    node.connect(level).connect(ctx.destination);
    node.start(ctx.currentTime + at, from + sound.onset, span);
    if (!voices.has(name)) voices.set(name, new Set());
    voices.get(name).add(voice);
    node.addEventListener("ended", () => {
      level.disconnect();
      const group = voices.get(name);
      if (group?.delete(voice) && !group.size) voices.delete(name);
      if (!voices.size) rest();
    });
  }

  function wake() {
    if (!muted() && peers.size) ask();
    if (quiet() || untouched()) return null;
    clearTimeout(nap);
    try {
      ctx ??= new AudioContext({ latencyHint: "interactive" });
    } catch {
      return null;
    }
    if (ctx.state === "running" && !resting) return true;
    resting = false;
    return ctx.resume().then(() => true, () => false);
  }

  async function ready(patience) {
    const asked = performance.now();
    const awake = wake();
    if (!awake) return null;
    const sounds = await load();
    if (!sounds || !(await awake)) {
      rest();
      return null;
    }
    if (quiet() || performance.now() - asked > patience) {
      rest();
      return null;
    }
    return sounds;
  }

  function settle() {
    if (quiet()) hush();
    const now = busy();
    if (now === told) return;
    told = now;
    channel.postMessage({ id: me, busy: now });
  }

  async function ask() {
    const asked = performance.now();
    const missing = () => [...peers].filter(([, heard]) => heard < asked);
    channel.postMessage({ ask: true });
    do await new Promise((next) => setTimeout(next, ANSWER));
    while (missing().length && performance.now() - asked < GONE);
    for (const [id] of missing()) peers.delete(id);
  }

  function turn(next) {
    on = next;
    if (on) load();
    else hush();
    onChange(on);
  }

  const api = {
    get on() {
      return on;
    },
    choose(next) {
      saveChoice(next);
      failed = -RETRY;
      turn(next);
      if (next) api.sing(tuneFor(3, 0), [0, 0.15, 0.3], 1500);
    },
    async sing(notes, times, patience = PATIENCE) {
      const sounds = await ready(patience);
      if (!sounds) return;
      stop("notes");
      notes.forEach((note, index) => start("notes", sounds.notes, { at: times[index], from: note * SLOT, span: RING, gain: index ? 0.85 : 1 }));
    },
    async meow() {
      const sounds = await ready(PATIENCE);
      if (sounds && !voices.has("meow")) start("meow", sounds.meow, { rate: 0.95 + Math.random() * 0.1 });
    },
    async roll() {
      const sounds = await ready(PATIENCE);
      if (sounds && !voices.has("roll")) start("roll", sounds.roll, { rate: 0.94 + Math.random() * 0.12 });
    },
    async thud(force) {
      const sounds = await ready(PATIENCE);
      if (!sounds) return;
      stop("roll");
      stop("thud");
      start("thud", sounds.thud, { gain: 0.4 + 0.6 * force });
    },
    async done(job) {
      if (muted() || untouched() || claims.has(job)) return;
      claims.set(job, me);
      channel.postMessage({ id: me, job });
      await ask();
      if (claims.get(job) !== me) return;
      const sounds = await ready(DONE_PATIENCE);
      if (!sounds) return;
      hush();
      start("done", sounds.done);
    },
    hold() {
      if (voices.has("notes")) stop("notes");
    },
    remove() {
      alive = false;
      hush();
      off.abort();
      watch.disconnect();
      if (told) channel.postMessage({ id: me, busy: false });
      channel.close();
      clearTimeout(nap);
      if (ctx) setTimeout(() => ctx.close().catch(() => {}), FADE * 2000);
    },
  };

  const watch = new MutationObserver(settle);
  watch.observe(recorder, { attributes: true, attributeFilter: ["disabled", "aria-pressed"] });
  watch.observe(document.body, { attributes: true, attributeFilter: ["class"] });
  for (const type of ["play", "pause", "ended", "emptied"]) document.addEventListener(type, settle, { capture: true, signal });
  for (const type of ["pointerup", "keydown"]) {
    document.addEventListener(type, () => {
      if (!ctx && wake()) rest();
    }, { capture: true, signal });
  }
  channel.addEventListener("message", ({ data }) => {
    if (data.ask) {
      if (busy()) channel.postMessage({ id: me, busy: true });
      return;
    }
    if (data.job) {
      claims.set(data.job, Math.min(data.id, claims.get(data.job) ?? data.id));
      return;
    }
    if (data.busy) peers.set(data.id, performance.now());
    else peers.delete(data.id);
    settle();
  }, { signal });
  window.addEventListener("pagehide", () => {
    if (told) channel.postMessage({ id: me, busy: false });
    told = false;
  }, { signal });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    settle();
    ask();
  }, { signal });
  window.addEventListener("storage", ({ key }) => {
    if (key === KEY || key === null) turn(readChoice());
  }, { signal });
  if (on) load();
  settle();
  ask();
  return api;
}
