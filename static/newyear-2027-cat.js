const SVG = "http://www.w3.org/2000/svg";
const SEGMENTS = 16;
const STING = { x: 41, y: -116 };
const SEGMENT = "M-37 -24C-20 -37 18 -38 38 -27C47 -11 47 12 38 27C18 37 -20 36 -37 24C-44 10 -44 -10 -37 -24Z";
const SEGMENT_SHINE = "M-24 -18C-10 -26 12 -27 27 -20";
const HORN = "M98 210C90 207 66 191 50 190C35 189 17 197 6 205C-5 214 -12 231 -14 244C-15 256 -10 272 -3 281C4 290 17 297 27 299C37 301 50 297 57 292C65 287 71 276 72 268C74 261 71 251 68 245C64 239 56 235 50 234C45 232 37 236 34 237L38 250C39 250 42 248 43 249C45 249 48 250 50 252C51 254 52 258 52 261C51 264 50 268 47 270C44 272 39 274 35 273C31 272 25 270 22 266C19 262 17 256 17 251C18 245 21 238 25 234C30 230 38 227 45 227C52 227 63 234 67 235Z";
const HORN_RIDGES = "M50 190L48 208M6 205L16 220M-14 244L2 247M-3 281L10 274M27 299L31 286M57 292L52 281";
const EAR = "M55 262C50 234 45 182 59 147C64 131 77 130 85 139C108 162 130 186 142 214L120 262Z";
const EAR_CUP = "M70 226C63 200 64 176 72 160C92 174 108 190 116 208C102 214 84 220 70 226Z";
const HEAD = "M66 400C46 356 44 322 53 298C58 284 57 274 55 262L61 262C60 232 76 211 104 205C126 202 148 201 172 201C196 201 218 202 240 205C268 211 284 232 283 262L289 262C287 274 286 284 291 298C300 322 298 356 278 400Z";
const HEAD_EDGE = "M66 400C46 356 44 322 53 298C58 284 57 274 55 262M278 400C298 356 300 322 291 298C286 284 287 274 289 262";
const NOSE = "M154 325C162 320 182 320 190 325C192 334 182 343 172 345C162 343 152 334 154 325Z";
const MOUTH = "M172 343V351M130 350C138 366 160 366 172 351C184 366 206 366 214 350";
const SHUT = "M104 300C110 311 132 311 138 300M206 300C212 311 234 311 240 300";
const PAW = "M-31 26C-38 4 -32 -25 0 -25C32 -25 38 4 31 26C27 43 -27 43 -31 26Z";
const PAW_TOES = "M-11 17V31M11 17V31";
const WOOL = [[100, 220, 21], [110, 198, 22], [134, 183, 25], [164, 174, 26], [195, 177, 25], [221, 188, 24], [240, 207, 21], [243, 226, 17], [220, 231, 17], [196, 232, 18], [171, 233, 18], [146, 232, 18], [122, 232, 17]];
const WOOL_CURLS = "M124 190c5 -9 18 -6 17 4c-1 7 -10 7 -11 1M166 184c5 -9 18 -6 17 4c-1 7 -10 7 -11 1M209 197c5 -9 18 -6 17 4c-1 7 -10 7 -11 1M145 212c5 -9 18 -6 17 4c-1 7 -10 7 -11 1M187 212c5 -9 18 -6 17 4c-1 7 -10 7 -11 1";
const STING_BODY = "M366 150C393 150 407 170 407 196C407 238 376 271 332 273C321 273 319 262 328 258C345 252 353 243 354 232C336 223 325 208 325 188C325 165 343 150 366 150Z";
const STING_GLOSS = "M340 188C341 174 350 164 362 163";

export const CHIN = 372;
export const MIDDLE = 172;

export function draw(tag, attributes = {}, ...children) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  node.append(...children);
  return node;
}

const path = (d, name = "") => draw("path", { d, class: name });
const mirrored = (...nodes) => draw("g", { transform: `translate(${MIDDLE * 2} 0) scale(-1 1)` }, ...nodes);
const wool = (name) => draw("g", { class: name }, ...WOOL.map(([cx, cy, r]) => draw("circle", { cx, cy, r })), draw("ellipse", { cx: 172, cy: 208, rx: 66, ry: 26 }));

function outline() {
  return draw("g", { class: "ny-halo" }, path(EAR), mirrored(path(EAR), path(HORN)), path(HORN), path(HEAD), wool(""));
}

function segment() {
  return draw("g", { class: "ny-line" }, path(SEGMENT), path(SEGMENT_SHINE, "ny-shine"));
}

function sting() {
  return draw("g", {}, draw("g", { transform: "translate(-325 -266)" }, path(STING_BODY, "ny-sting"), path(STING_GLOSS, "ny-gloss")));
}

function bezier([a, b, c, d], t) {
  const s = 1 - t;
  const at = (axis) => s * s * s * a[axis] + 3 * s * s * t * b[axis] + 3 * s * t * t * c[axis] + t * t * t * d[axis];
  return [at(0), at(1)];
}

export function tailCurve(pose, unit, scale) {
  const turn = (pose.turn * Math.PI) / 180;
  const lean = (pose.lean * Math.PI) / 180;
  const reach = scale * 0.9;
  const joint = [
    pose.x + (STING.x * Math.cos(turn) - STING.y * Math.sin(turn)) * reach,
    pose.y + (STING.x * Math.sin(turn) + STING.y * Math.cos(turn)) * reach,
  ];
  const root = [pose.root, pose.edge + 12 * unit];
  const pull = Math.abs(root[0] - joint[0]) * 0.5 + 8 * unit;
  return [
    joint,
    [joint[0] + Math.cos(lean) * pull, joint[1] + Math.sin(lean) * pull],
    [root[0] + 12 * unit, root[1] - 46 * unit],
    root,
  ];
}

function walk(curve, unit) {
  const steps = 72;
  const points = Array.from({ length: steps + 1 }, (_, index) => bezier(curve, index / steps));
  const lengths = [0];
  for (let index = 1; index <= steps; index += 1) lengths.push(lengths[index - 1] + Math.hypot(points[index][0] - points[index - 1][0], points[index][1] - points[index - 1][1]));
  const total = lengths[steps];
  const top = points.reduce((best, point, index) => (point[1] < points[best][1] ? index : best), 0);
  const spots = [];
  let along = 4 * unit;
  let index = 1;
  while (along < total && spots.length < SEGMENTS) {
    while (lengths[index] < along) index += 1;
    const [from, to] = [points[index - 1], points[index]];
    const part = (along - lengths[index - 1]) / (lengths[index] - lengths[index - 1]);
    const size = 1 + 0.24 * (along / total);
    spots.push({
      x: from[0] + (to[0] - from[0]) * part,
      y: from[1] + (to[1] - from[1]) * part,
      angle: (Math.atan2(to[1] - from[1], to[0] - from[0]) * 180) / Math.PI,
      size,
      front: index <= top,
    });
    along += 11.6 * unit * size;
  }
  return spots;
}

export function createCat() {
  const pupils = [121, 223].map((cx) => draw("g", {}, draw("ellipse", { cx, cy: 300, rx: 15.5, ry: 19, class: "ny-ink" }), draw("circle", { cx: cx + 5, cy: 292, r: 4.6, class: "ny-glint" })));
  const gaze = draw("g", {}, ...pupils);
  const shut = path(SHUT, "ny-edge");
  const ears = [draw("g", { class: "ny-ear" }, draw("g", { class: "ny-line" }, path(EAR)), path(EAR_CUP, "ny-cup"))];
  ears.push(ears[0].cloneNode(true));
  const horn = () => draw("g", {}, draw("circle", { cx: 42, cy: 250, r: 34, class: "ny-ink" }), path(HORN, "ny-horn"), path(HORN_RIDGES, "ny-ridge"));
  const head = draw("g", {}, outline(), ears[0], mirrored(ears[1]), path(HEAD, "ny-fur"), path(HEAD_EDGE, "ny-edge"), horn(), mirrored(horn()), wool("ny-wool-edge"), wool("ny-wool"), path(WOOL_CURLS, "ny-curl"), gaze, shut, path(NOSE, "ny-ink"), path(MOUTH, "ny-edge ny-thin"));
  const halos = Array.from({ length: SEGMENTS }, () => path(SEGMENT, "ny-halo"));
  const behind = Array.from({ length: SEGMENTS }, segment);
  const ahead = Array.from({ length: SEGMENTS }, segment);
  const stingHalo = draw("g", {}, draw("g", { transform: "translate(-325 -266)" }, path(STING_BODY, "ny-halo")));
  const needle = sting();
  const body = path("", "ny-body");
  const bodyHalo = path("", "ny-halo ny-body-halo");
  const paws = [-82, 82].map((x) => draw("g", { transform: `translate(${MIDDLE + x} ${CHIN - 15}) scale(1 0.84)` }, draw("g", { class: "ny-line" }, path(PAW)), path(PAW_TOES, "ny-edge ny-thin")));
  const pawSet = draw("g", {}, ...paws);
  const back = draw("g", {}, bodyHalo, stingHalo, ...halos.toReversed(), body, ...behind.toReversed(), head);
  const front = draw("g", {}, ...ahead.toReversed(), needle, pawSet);
  let blink = 0;

  function open(yes) {
    gaze.classList.toggle("ny-off", !yes);
    shut.classList.toggle("ny-off", yes);
  }
  open(true);

  return {
    back,
    front,
    open,
    place({ x, edge, scale, unit }) {
      const transform = `translate(${x - MIDDLE * scale} ${edge - CHIN * scale}) scale(${scale})`;
      head.setAttribute("transform", transform);
      pawSet.setAttribute("transform", transform);
      body.setAttribute("stroke-width", 12 * scale);
      bodyHalo.setAttribute("stroke-width", 26 * scale);
      this.at = { x, edge, scale, unit };
    },
    pose(pose) {
      const { x, edge, scale, unit } = this.at;
      const spots = walk(tailCurve(pose, unit, scale), unit);
      for (let index = 0; index < SEGMENTS; index += 1) {
        const spot = spots[index];
        const far = [halos[index], behind[index]];
        for (const node of [...far, ahead[index]]) node.classList.toggle("ny-off", !spot || (node === ahead[index] && !spot.front));
        if (!spot) continue;
        const transform = `translate(${spot.x.toFixed(1)} ${spot.y.toFixed(1)}) rotate(${spot.angle.toFixed(1)}) scale(${(spot.size * scale * 0.78).toFixed(3)})`;
        for (const node of [...far, ahead[index]]) node.setAttribute("transform", transform);
      }
      const sharp = `translate(${pose.x.toFixed(1)} ${pose.y.toFixed(1)}) rotate(${pose.turn.toFixed(1)}) scale(${(scale * 0.9).toFixed(3)})`;
      needle.setAttribute("transform", sharp);
      stingHalo.setAttribute("transform", sharp);
      const low = edge + 8 * unit;
      const from = x + 18 * unit;
      const to = pose.root + 7 * unit;
      const wide = to - from;
      const d = `M${from} ${low}V${edge - 5 * unit}C${from + wide * 0.25} ${edge - 11 * unit} ${from + wide * 0.55} ${edge - 11 * unit} ${to - 5 * unit} ${edge - 6 * unit}Q${to} ${edge - 3 * unit} ${to} ${low}Z`;
      body.setAttribute("d", d);
      bodyHalo.setAttribute("d", d);
    },
    look(x, y) {
      const { scale, edge } = this.at;
      const dx = x - this.at.x;
      const dy = y - (edge - (CHIN - 300) * scale);
      const far = Math.hypot(dx, dy) || 1;
      const strength = Math.min(1, far / (120 * scale));
      gaze.setAttribute("transform", `translate(${((dx / far) * 7 * strength).toFixed(1)} ${((dy / far) * 6 * strength).toFixed(1)})`);
    },
    petted(lively) {
      open(false);
      clearTimeout(blink);
      blink = setTimeout(open, 700, true);
      if (!lively) return;
      for (const ear of ears) ear.animate([{ transform: "rotate(0deg)" }, { transform: "rotate(-9deg)" }, { transform: "rotate(5deg)" }, { transform: "rotate(-4deg)" }, { transform: "rotate(0deg)" }], { duration: 420, easing: "ease-out" });
    },
    remove() {
      clearTimeout(blink);
      back.remove();
      front.remove();
    },
  };
}
