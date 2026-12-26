import { SONGS } from "./data.js";

const DEGREES = "12356";
const TONIC = 10;
const LENGTHS = { "": 1, ".": 1.5, _: 0.5, "=": 0.25 };
const LOUD = 0.72;
const DOWNBEAT = 0.82;
const SOFT = 0.3;
const CLEAR = 0.6;
const HELD = 2.5;

const degreeOf = (index) => index % DEGREES.length;

function melodyOf(score) {
  const melody = [];
  const bars = [];
  let at = 0;
  for (const bar of score.split("|")) {
    bars.push(at);
    for (const token of bar.trim().split(/\s+/)) {
      if (token === "-") {
        melody.at(-1).beats += 1;
        at += 1;
        continue;
      }
      const [, degree, low, length] = token.match(/^(\d)(,?)(.?)$/);
      const beats = LENGTHS[length];
      melody.push({
        index: TONIC + DEGREES.indexOf(degree) - (low ? DEGREES.length : 0),
        beat: at,
        beats,
        force: at === bars.at(-1) ? DOWNBEAT : LOUD,
      });
      at += beats;
    }
  }
  return { melody, bars, length: at };
}

function backingOf(roots, { melody, bars, length }) {
  const backing = [];
  const steps = roots.match(/\d/g).map((degree) => DEGREES.indexOf(degree));
  for (const [i, start] of bars.entries()) {
    const ladder = [0, 3, 5, 8].map((step) => steps[i] + step);
    const end = bars[i + 1] ?? length;
    const held = melody.some(({ beat, beats }) => beat <= start && beat + beats - start >= HELD);
    for (let beat = start, n = 0; beat < end; beat += held ? 0.5 : 1, n++) {
      const rung = n % 6;
      const index = ladder[rung < 4 ? rung : 6 - rung];
      if (!melody.some((note) => note.index === index && Math.abs(note.beat - beat) < CLEAR)) backing.push({ index, beat, force: SOFT });
    }
  }
  return backing;
}

export const songs = SONGS.map(({ title, credit, tempo, opening, roots, score }) => {
  const parts = melodyOf(score);
  return {
    title,
    credit,
    beat: 60 / tempo,
    length: parts.length,
    opening: parts.melody.slice(0, opening),
    events: [...parts.melody, ...backingOf(roots, parts)].sort((a, b) => a.beat - b.beat),
  };
});

export const recognise = (indexes) =>
  songs.find(({ opening }) => indexes.length >= opening.length && opening.every(({ index }, i) => degreeOf(index) === degreeOf(indexes.at(i - opening.length))));

export function stringFor(key, strings, near) {
  const degree = DEGREES.indexOf(key);
  if (degree < 0) return null;
  return strings.filter(({ index }) => degreeOf(index) === degree).sort((a, b) => Math.abs(a.index - near.index) - Math.abs(b.index - near.index))[0] ?? null;
}
