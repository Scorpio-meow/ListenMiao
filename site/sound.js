import { createMix, effectVoice, stringVoice } from "./mixer.js";

export const NOTES = "D2 E2 F♯2 A2 B2 D3 E3 F♯3 A3 B3 D4 E4 F♯4 A4 B4 D5 E5 F♯5 A5 B5 D6".split(" ");
const SAMPLES = "D2 F2 G2 A2 C3 D3 F3 G3 A3 C4 D4 F4 G4 A4 C5 D5 F5 G5 A5 C6 D6".split(" ");
const STEPS = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
const RATE = 48000;
const ONSET_LEVEL = 0.001;
const ONSET_LEAD = 0.002;
const SCORE = ["audio/steps-band.mp3", "audio/steps-lead.mp3"];
const LOOP_FROM = 0.5;
const LOOP_TO = 77.3;
const SEAM = 0.05;
const FADE_IN = 1.2;
const FADE_OUT = 0.5;
const MEOWS = { calm: "audio/meow/meow-long.mp3", ask: "audio/meow/meow-ask.mp3", short: "audio/meow/meow-short.mp3" };
const MEOW_GAIN = 0.34;
const EFFECTS = "on off step tick split join undo fly land no unplug plug right done".split(" ");
const RUNGS = [0, 2, 5, 7, 9, 12, 14];
const TICK_MS = 45;
const STALE = 0.6;
const FFT = 4096;

const midi = (name) => {
  const [, letter, sharp, octave] = name.match(/^([A-G])(♯?)(\d)$/);
  return 12 * (Number(octave) + 1) + STEPS[letter] + (sharp ? 1 : 0);
};
const RATES = NOTES.map((name, i) => 2 ** ((midi(name) - midi(SAMPLES[i])) / 12));
const PITCHES = NOTES.map((name) => 440 * 2 ** ((midi(name) - 69) / 12));

const saved = (key) => {
  try {
    return localStorage.getItem(key) === "on";
  } catch {
    return false;
  }
};
const channels = {
  music: { key: "listenmiao-site:music", on: saved("listenmiao-site:music") },
  effects: { key: "listenmiao-site:effects", on: saved("listenmiao-site:effects") },
};
const musicListeners = new Set();
const buffers = new Map();
const voices = new Array(NOTES.length);
const speaking = new Set();
let ctx = null;
let mix = null;
let musicGain = null;
let analyser = null;
let spectrum = null;
let score = null;
let lead = null;
let leadRests = false;
let ticked = 0;
let armed = false;

function context() {
  if (!ctx) {
    ctx = new AudioContext({ latencyHint: "interactive", sampleRate: RATE });
    mix = createMix(ctx);
    musicGain = new GainNode(ctx, { gain: 0 });
    analyser = new AnalyserNode(ctx, { fftSize: FFT, smoothingTimeConstant: 0.82, minDecibels: -88, maxDecibels: -24 });
    spectrum = new Uint8Array(analyser.frequencyBinCount);
    musicGain.connect(mix.music);
    musicGain.connect(analyser);
  }
  if (ctx.state === "suspended") ctx.resume().catch(() => {});
  return ctx;
}

function load(file) {
  if (!buffers.has(file)) {
    const loading = (async () => {
      const response = await fetch(file);
      if (!response.ok) throw new Error(`${file}: ${response.status}`);
      const buffer = await new OfflineAudioContext(2, 1, RATE).decodeAudioData(await response.arrayBuffer());
      let first = buffer.length;
      for (let c = 0; c < buffer.numberOfChannels; c++) {
        const at = buffer.getChannelData(c).findIndex((value) => Math.abs(value) > ONSET_LEVEL);
        if (at >= 0) first = Math.min(first, at);
      }
      return { buffer, offset: Math.max(0, first / buffer.sampleRate - ONSET_LEAD) };
    })();
    loading.catch(() => buffers.delete(file));
    buffers.set(file, loading);
  }
  return buffers.get(file);
}

const stringFile = (i) => `audio/strings/string-${String(i + 1).padStart(2, "0")}.mp3`;

export const loadStrings = () => Promise.all(NOTES.map((_, i) => load(stringFile(i))));

function voice(i, item, at, velocity, position, previous) {
  return stringVoice(ctx, mix.strings, item.buffer, item.offset, at, velocity, position, previous, RATES[i]);
}

export async function pluck(i, velocity, delay = 0) {
  context();
  const asked = ctx.currentTime;
  const item = await load(stringFile(i));
  const at = Math.max(ctx.currentTime, asked + delay);
  if (ctx.currentTime - asked > STALE) return;
  voices[i] = voice(i, item, at, velocity, i / (NOTES.length - 1), voices[i]);
}

const effectFile = (name) => `audio/fx/${name}.mp3`;

function loadEffects() {
  if (channels.effects.on) for (const name of EFFECTS) load(effectFile(name)).catch(() => {});
}

export async function sfx(name, { rate = 1, gain = 1, delay = 0 } = {}) {
  if (!channels.effects.on || !armed) return;
  context();
  const at = ctx.currentTime + delay;
  const item = await load(effectFile(name)).catch(() => null);
  if (!item || ctx.currentTime - at > STALE) return;
  effectVoice(ctx, mix.effects, item.buffer, item.offset, Math.max(ctx.currentTime, at), gain, rate);
}

export const rung = (i, gain) => sfx("step", { rate: 2 ** (RUNGS[i % RUNGS.length] / 12), gain });

export function tick(share) {
  const now = performance.now();
  if (now - ticked < TICK_MS) return;
  ticked = now;
  sfx("tick", { rate: 0.8 + share * 0.6 });
}

export async function meow(kind = "calm") {
  context();
  const asked = ctx.currentTime;
  const item = await load(MEOWS[kind]);
  if (ctx.currentTime - asked > 0.8) return;
  effectVoice(ctx, mix.effects, item.buffer, item.offset, ctx.currentTime, MEOW_GAIN);
}

function seamless(buffer) {
  const fade = Math.round(SEAM * buffer.sampleRate);
  const head = Math.round(LOOP_FROM * buffer.sampleRate) - fade;
  const tail = Math.round(LOOP_TO * buffer.sampleRate) - fade;
  for (let c = 0; c < buffer.numberOfChannels; c++) {
    const data = buffer.getChannelData(c);
    for (let i = 0; i < fade; i++) data[tail + i] += (data[head + i] - data[tail + i]) * ((i + 1) / fade);
  }
  return buffer;
}

const musicWanted = () => channels.music.on && armed && !speaking.size && !document.hidden;

function ramp(target, seconds) {
  const now = ctx.currentTime;
  musicGain.gain.cancelScheduledValues(now);
  musicGain.gain.setValueAtTime(musicGain.gain.value, now);
  musicGain.gain.linearRampToValueAtTime(target, now + seconds);
}

async function syncMusic() {
  for (const listener of musicListeners) listener(channels.music.on && armed);
  if (!musicWanted()) {
    if (lead) ramp(0, FADE_OUT);
    return;
  }
  context();
  if (!lead) {
    score ??= Promise.all(SCORE.map(async (file) => seamless((await load(file)).buffer)));
    let parts;
    try {
      parts = await score;
    } catch {
      score = null;
      return;
    }
    if (!lead) {
      lead = new GainNode(ctx, { gain: leadRests ? 0 : 1 });
      lead.connect(musicGain);
      const at = ctx.currentTime + 0.05;
      parts.forEach((buffer, i) => {
        const node = new AudioBufferSourceNode(ctx, { buffer, loop: true, loopStart: LOOP_FROM, loopEnd: LOOP_TO });
        node.connect(i ? lead : musicGain);
        node.start(at, LOOP_FROM);
      });
    }
  }
  ramp(musicWanted() ? 1 : 0, FADE_IN);
}

export const isOn = (name) => channels[name].on;

export function setChannel(name, on) {
  const channel = channels[name];
  armed = true;
  if (!on) sfx("off");
  channel.on = on;
  try {
    localStorage.setItem(channel.key, on ? "on" : "off");
  } catch {}
  if (on) sfx("on");
  loadEffects();
  syncMusic();
}

export function restLead(on) {
  leadRests = on;
  lead?.gain.setTargetAtTime(on ? 0 : 1, ctx.currentTime, 0.35);
}

export function onMusic(listener) {
  musicListeners.add(listener);
}

export function resonance(out) {
  if (!lead || !musicWanted()) return false;
  analyser.getByteFrequencyData(spectrum);
  const width = ctx.sampleRate / FFT;
  PITCHES.forEach((pitch, i) => {
    const bin = Math.round(pitch / width);
    out[i] = Math.max(spectrum[bin - 1], spectrum[bin], spectrum[bin + 1]) / 255;
  });
  return true;
}

export const floor = {
  stop: null,
  claim(stop) {
    if (this.stop && this.stop !== stop) this.stop();
    this.stop = stop;
    for (const video of document.querySelectorAll("video")) video.pause();
    speaking.add("floor");
    syncMusic();
  },
  release(stop) {
    if (this.stop !== stop) return;
    this.stop = null;
    speaking.delete("floor");
    syncMusic();
  },
};

for (const [type, on] of [["play", true], ["pause", false], ["ended", false], ["emptied", false]]) {
  document.addEventListener(
    type,
    ({ target }) => {
      if (on) speaking.add(target);
      else speaking.delete(target);
      if (on && target.localName === "video") {
        floor.stop?.();
        for (const other of document.querySelectorAll("video")) if (other !== target) other.pause();
      }
      syncMusic();
    },
    true,
  );
}
document.addEventListener("visibilitychange", syncMusic);

const arm = () => {
  if (armed) return;
  armed = true;
  if (channels.music.on) syncMusic();
  loadEffects();
};
for (const type of ["pointerup", "keydown"]) addEventListener(type, arm, { once: true });
