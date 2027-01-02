import { CHARTS, CHART_ROWS } from "./newyear-2027-charts.js";

const DIGITS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
const WAVE = [4, 10, 18, 8, 14, 5];
const SHORT_WAVE = [8, 16];
const EDGE = 5;
const GAP = 2;
const RED = 0;
const CREAM = 1;
const YARN = [
  { back: "#7d1420", tones: [["#c4303a", "#a81e2a"], ["#bd2b36", "#a21b27"], ["#cb3640", "#ae222e"]] },
  { back: "#c9b48c", tones: [["#fdf5e3", "#ecdfc4"], ["#f9efda", "#e6d8bb"], ["#fffaec", "#f0e4cb"]] },
];

export const SCARF_ROWS = CHART_ROWS + EDGE * 2;

function inked(text, letter, column, row) {
  const at = (letter * CHART_ROWS + column) * 4;
  const bits = [...CHARTS[text].slice(at, at + 4)].reduce((sum, digit) => sum * 64 + DIGITS.indexOf(digit), 0);
  return Math.floor(bits / 2 ** (CHART_ROWS - 1 - row)) % 2;
}

function blank(cols, rows) {
  return { cols, rows, cells: new Uint8Array(cols * rows) };
}

function stamp(chart, text, letter, left, top) {
  for (let column = 0; column < CHART_ROWS; column += 1) {
    for (let row = 0; row < CHART_ROWS; row += 1) {
      if (inked(text, letter, column, row)) chart.cells[(left + column) * chart.rows + top + row] = CREAM;
    }
  }
}

export function scarfChart(text, short) {
  const wave = short ? SHORT_WAVE : WAVE;
  const waveCols = wave.length * 3 - 1;
  const textCols = text.length * (CHART_ROWS + GAP) - GAP;
  const start = GAP + waveCols + GAP * 2;
  const chart = blank(start * 2 + textCols, SCARF_ROWS);
  for (let column = 0; column < chart.cols; column += 1) {
    if (Math.floor(column / 2) % 2) continue;
    chart.cells[column * SCARF_ROWS + 2] = CREAM;
    chart.cells[column * SCARF_ROWS + SCARF_ROWS - 3] = CREAM;
  }
  wave.forEach((height, index) => {
    const top = (SCARF_ROWS - height) / 2;
    for (const left of [GAP + index * 3, chart.cols - GAP - index * 3 - 2]) {
      for (const column of [left, left + 1]) {
        for (let row = Math.floor(top); row < Math.floor(top) + height; row += 1) chart.cells[column * SCARF_ROWS + row] = CREAM;
      }
    }
  });
  for (let letter = 0; letter < text.length; letter += 1) stamp(chart, text, letter, start + letter * (CHART_ROWS + GAP), EDGE);
  return { ...chart, start, end: start + textCols };
}

export function bannerChart(text) {
  const side = EDGE + 1;
  const step = CHART_ROWS + GAP * 2;
  const chart = blank(CHART_ROWS + side * 2, text.length * step + side * 2);
  for (let row = 0; row < chart.rows; row += 1) {
    if (Math.floor(row / 2) % 2) continue;
    chart.cells[2 * chart.rows + row] = CREAM;
    chart.cells[(chart.cols - 3) * chart.rows + row] = CREAM;
  }
  for (let letter = 0; letter < text.length; letter += 1) stamp(chart, text, letter, side, side + GAP + letter * step);
  return chart;
}

function surface(width, height) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  return canvas;
}

function stitch({ back, tones }, size) {
  return tones.map(([near, far]) => {
    const canvas = surface(size, size * 2);
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = back;
    ctx.fillRect(0, size / 2, size, size);
    ctx.lineCap = "round";
    ctx.lineWidth = size * 0.4;
    for (const [color, outer, inner] of [[far, 0.8, 0.6], [near, 0.2, 0.4]]) {
      ctx.strokeStyle = color;
      ctx.beginPath();
      ctx.moveTo(size * outer, size * 0.62);
      ctx.lineTo(size * inner, size * 1.42);
      ctx.stroke();
    }
    return canvas;
  });
}

export function knit(chart, size) {
  const canvas = surface(chart.cols * size, chart.rows * size);
  const ctx = canvas.getContext("2d");
  const tiles = YARN.map((yarn) => stitch(yarn, size));
  for (let row = chart.rows - 1; row >= 0; row -= 1) {
    for (let column = 0; column < chart.cols; column += 1) {
      const yarn = tiles[chart.cells[column * chart.rows + row]];
      ctx.drawImage(yarn[(column * 7 + row * 5 + ((column * row) % 3)) % yarn.length], column * size, (row - 0.5) * size);
    }
  }
  return canvas;
}

export function sketch(chart, size, { paper, grid, mark }) {
  const canvas = surface(chart.cols * size, chart.rows * size);
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = paper;
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = mark;
  for (let column = 0; column < chart.cols; column += 1) {
    for (let row = 0; row < chart.rows; row += 1) {
      if (chart.cells[column * chart.rows + row] !== RED) ctx.fillRect(column * size, row * size, size, size);
    }
  }
  ctx.fillStyle = grid;
  for (let column = 1; column < chart.cols; column += 1) ctx.fillRect(column * size, 0, 1, canvas.height);
  for (let row = 1; row < chart.rows; row += 1) ctx.fillRect(0, row * size, canvas.width, 1);
  return canvas;
}

export const YARN_COLORS = { red: "#b72733", deep: "#7d1420", cream: "#f6ead2", gold: "#e5ab3d", ink: "#0c0b0f" };
