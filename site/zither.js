import { MEETING } from "./data.js";
import { clamp, levelsOf } from "./kit.js";

const SVG = "http://www.w3.org/2000/svg";
const DEGREE = Math.PI / 180;
const NARROW = 420;
const WIDE = 1000;
const YAW = [9, 62];
const PITCH = [40, 28];
const STRETCH = [1.7, 3.4];
const DISTANCE = 3.1;
const BEHIND = 0.42;
const FOOT = 2;
const THICK = 4.6;
const ARCH = 1.7;
const NUT = 0.6;
const NEAR_NUT = 0.075;
const FAR_NUT = 0.91;
const BRIDGES = [0.2, 0.68];
const BARS = 46;
const SLICES = 14;
const MINI = [1.62, 2];
const CAPTION = [0.85, 0.52];
const PRINT = [0.055, 0.115];
const MINI_WIDTH = 36;
const NOTCH = 24;
const STIFFNESS = 42;
const DAMPING = 10;
const MAX_STEP = 1 / 30;
const REST = 0.01;
const REACH = 1.6;
const CAT = {
  wide: { box: "20 84 590 316", size: 1.42 / 570, chin: 372, lean: -7 },
  narrow: { box: "20 84 304 316", size: 0.72 / 236, chin: 352, lean: 0 },
};

const mix = ([a, b], t) => a + (b - a) * t;
const line = (points) => `M${points.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join("L")}`;

export function shape(name, className) {
  const node = document.createElementNS(SVG, name);
  if (className) node.setAttribute("class", className);
  return node;
}

export function createZither(svg, actor) {
  const levels = levelsOf(MEETING.levels);
  const body = shape("g");
  const wires = shape("g");
  const choir = shape("g");
  svg.append(body, wires, choir);
  const parts = [];
  const bars = [];
  const camera = { yaw: 0, pitch: 0, yawSpeed: 0, pitchSpeed: 0, yawGoal: 0, pitchGoal: 0 };
  let across = 1;
  let along = 1;
  let wide = 1;
  let strings = [];
  let scale = 1;
  let left = 0;
  let top = 0;
  let pose = CAT.wide;
  let view = null;

  const deck = (x) => FOOT + THICK + ARCH * (1 - ((2 * x) / across) ** 2);

  function look(yaw, pitch) {
    const [sy, cy, sp, cp] = [Math.sin(yaw * DEGREE), Math.cos(yaw * DEGREE), Math.sin(pitch * DEGREE), Math.cos(pitch * DEGREE)];
    const far = along * DISTANCE;
    view = (x, y, z) => {
      const deep = z - along / 2;
      const back = deep * cy - x * sy;
      const near = far / (far + back * cp - y * sp);
      return [(x * cy + deep * sy) * near, -(y * cp + back * sp) * near, near];
    };
  }
  const at = (x, y, z) => {
    const [sx, sy, near] = view(x, y, z);
    return [sx * scale + left, sy * scale + top, near * scale];
  };
  const arch = (z, from = -0.5, to = 0.5, lift = 0) =>
    Array.from({ length: SLICES + 1 }, (_, i) => {
      const x = across * (from + ((to - from) * i) / SLICES);
      return at(x, deck(x) + lift, z * along);
    });
  const sheet = (z0, z1, from, to) => `${line([...arch(z0, from, to), ...arch(z1, from, to).reverse()])}Z`;

  function part(className, draw, name = "path") {
    const node = shape(name, className);
    body.append(node);
    parts.push(() => draw(node));
    return node;
  }
  const path = (className, d) => part(className, (node) => node.setAttribute("d", d()));
  const stamp = (href, className, place) => {
    const node = part(className, (it) => it.setAttribute("transform", `matrix(${place().map((n) => n.toFixed(4)).join(" ")})`), "use");
    node.setAttribute("href", href);
  };
  const upright = (x, y, z, size) => {
    const [sx, sy, unit] = at(x, y, z);
    return [unit * size, 0, 0, unit * size, sx, sy];
  };
  const flat = (x, z, size, turn) => {
    const [ox, oy] = at(x, deck(x), z);
    const [c, s] = [Math.cos(turn * DEGREE) * size, Math.sin(turn * DEGREE) * size];
    const [ux, uy] = at(x + c, deck(x + c), z + s);
    const [vx, vy] = at(x + s, deck(x + s), z - c);
    return [ux - ox, uy - oy, vx - ox, vy - oy, ox, oy];
  };

  path("zither__shade", () => `${line([[-0.46, 0.03], [0.62, -0.02], [0.62, 0.97], [-0.46, 1]].map(([x, z]) => at(x * across, 0, z * along)))}Z`);
  for (const [x, z] of [[-0.4, 0.05], [0.42, 0.88], [0.42, 0.09]]) stamp("#paw", "zither__foot", () => upright(x * across, 0, z * along, 0.13));
  path("zither__side", () => `${line([[FOOT, 0], [FOOT + THICK, 0], [FOOT + THICK, 1], [FOOT, 1]].map(([y, z]) => at(across / 2, y, z * along)))}Z`);
  for (let i = 0; i < BARS; i++) {
    const share = i / (BARS - 1);
    const from = Math.floor((i / BARS) * levels.length);
    const level = Math.max(0.1, ...levels.slice(from, Math.ceil(((i + 1) / BARS) * levels.length)));
    const node = part("zither__bar", (it) => {
      const z = (0.06 + 0.88 * share) * along;
      const middle = FOOT + THICK * 0.48;
      const low = at(across / 2, middle - level * THICK * 0.3, z);
      it.setAttribute("d", line([low, at(across / 2, middle + level * THICK * 0.3, z)]));
      it.setAttribute("stroke-width", (low[2] * 0.62 * mix([0.5, 1], wide)).toFixed(2));
    });
    bars.push({ node, share, lit: 0 });
  }
  path("zither__cap", () => `${line([at(-across / 2, FOOT, 0), ...arch(0), at(across / 2, FOOT, 0)])}Z`);
  for (const [y, from, to] of [[0.66, -0.36, 0.2], [0.3, -0.36, -0.02]]) {
    part("zither__caption", (it) => {
      const start = at(from * across, FOOT + THICK * y, 0);
      it.setAttribute("d", line([start, at(to * across, FOOT + THICK * y, 0)]));
      it.setAttribute("stroke-width", (start[2] * mix(CAPTION, wide)).toFixed(2));
    });
  }
  path("zither__deck", () => sheet(0, 1));
  path("zither__light", () => sheet(0, 1, -0.33, -0.2));
  path("zither__dark", () => sheet(0, 1, 0.4, 0.5));
  for (const [x, sway] of [[-0.42, 0.012], [-0.14, -0.01], [0.04, 0.014], [0.2, -0.012], [0.34, 0.01]])
    path("zither__grain", () => line(Array.from({ length: 13 }, (_, i) => {
      const across_ = (x + sway * Math.sin(i * 0.9 + x * 20)) * across;
      return at(across_, deck(across_), (0.05 + (0.87 * i) / 12) * along);
    })));
  for (let i = 0; i < 5; i++) stamp("#print", "zither__print", () => flat((i % 2 ? 0.3 : 0.16) * across, (0.16 + i * 0.075) * along, mix(PRINT, wide), 90));
  path("zither__lid", () => sheet(0, 0.05));
  path("zither__lid", () => sheet(0.935, 1));
  path("zither__nut", () => line(arch(NEAR_NUT, -0.47, 0.47, NUT / 2)));
  path("zither__nut zither__nut--top", () => line(arch(NEAR_NUT, -0.47, 0.47, NUT)));
  path("zither__nut", () => line(arch(FAR_NUT, -0.47, 0.47, NUT / 2)));
  path("zither__nut zither__nut--top", () => line(arch(FAR_NUT, -0.47, 0.47, NUT)));

  const anchor = () => (pose === CAT.wide ? [-across / 2, deck(across / 2), BEHIND * along] : [0, deck(0), along]);

  function placeCat() {
    const [x, y, unit] = at(...anchor());
    const size = unit * across * pose.size;
    actor.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) rotate(${pose.lean}deg) scale(${size.toFixed(4)}) translate(-152px, ${84 - pose.chin}px)`;
  }

  function project() {
    look(rest.yaw + camera.yaw, rest.pitch + camera.pitch);
    for (const draw of parts) draw();
    for (const s of strings) {
      const x = s.x * across;
      const height = deck(x) + NUT;
      const [bx, by, unit] = at(x, deck(x), s.z * along);
      const size = (unit * mix(MINI, wide)) / MINI_WIDTH;
      const near = at(x, height, NEAR_NUT * along);
      const far = at(x, height, FAR_NUT * along);
      const long = Math.hypot(far[0] - bx, far[1] - by) || 1;
      s.points = [near, [bx, by - NOTCH * size], far];
      s.side = [(-(far[1] - by) / long) * unit, ((far[0] - bx) / long) * unit];
      s.base = [bx, by, size];
      s.name.setAttribute("x", bx.toFixed(1));
      s.name.setAttribute("y", (by - 42 * size).toFixed(1));
    }
    placeCat();
  }

  const rest = { yaw: 0, pitch: 0 };

  function layout(width, height, shown) {
    const share = clamp((width - NARROW) / (WIDE - NARROW), 0, 1);
    strings = shown;
    across = shown.length + 1.4;
    along = across * mix(STRETCH, share);
    wide = share;
    rest.yaw = mix(YAW, share);
    rest.pitch = mix(PITCH, share);
    pose = share > 0.3 ? CAT.wide : CAT.narrow;
    actor.setAttribute("viewBox", pose.box);
    actor.style.width = `${pose.box.split(" ")[2]}px`;
    actor.classList.toggle("is-near", pose === CAT.narrow);
    shown.forEach((s, i) => {
      s.x = (i - (shown.length - 1) / 2) / across;
      s.z = mix(BRIDGES, i / (shown.length - 1));
    });
    look(rest.yaw, rest.pitch);
    const corners = [view(0.62 * across, 0, -0.02 * along)];
    for (const x of [-across / 2, across / 2]) for (const z of [0, along]) corners.push(view(x, 0, z), view(x, FOOT + THICK, z));
    const [cx, cy, near] = view(...anchor());
    const cat = near * across * pose.size;
    corners.push([cx - 134 * cat, cy - (pose.chin - 122) * cat], [cx + (pose === CAT.wide ? 420 : 134) * cat, cy]);
    const xs = corners.map(([x]) => x);
    const ys = corners.map(([, y]) => y);
    const [low, high, up, down] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    scale = Math.min((width - 16) / (high - low), (height - 16) / (down - up));
    left = width / 2 - ((low + high) / 2) * scale;
    top = height - 8 - down * scale;
    const deep = (s) => s.z * along * Math.cos(rest.yaw * DEGREE) - s.x * across * Math.sin(rest.yaw * DEGREE);
    const ranks = [...shown].sort((a, b) => deep(b) - deep(a));
    wires.replaceChildren(...ranks.map(({ wire }) => wire));
    choir.replaceChildren(...ranks.map(({ group }) => group));
    project();
  }

  function pull(s, bend, hop) {
    const [near, apex, far] = s.points;
    const [bx, by, size] = s.base;
    const lift = hop * 9 * size;
    const middle = [(apex[0] + far[0]) / 2 + s.side[0] * bend * 2, (apex[1] - lift + far[1]) / 2 + s.side[1] * bend * 2];
    s.wire.setAttribute("d", `${line([near, [apex[0], apex[1] - lift]])}Q${middle[0].toFixed(1)} ${middle[1].toFixed(1)} ${far[0].toFixed(1)} ${far[1].toFixed(1)}`);
    s.mini.setAttribute("transform", `translate(${bx.toFixed(1)} ${(by - lift).toFixed(1)}) scale(${size.toFixed(4)})`);
  }

  function light(hits) {
    for (const bar of bars) {
      const lit = hits[Math.round(bar.share * (hits.length - 1))];
      if (Math.abs(lit - bar.lit) < 0.01 && (lit > 0 || bar.lit === 0)) continue;
      bar.lit = lit;
      bar.node.style.setProperty("--hit", lit.toFixed(2));
    }
  }

  function move(dt, jump) {
    let moving = false;
    for (const axis of ["yaw", "pitch"]) {
      const goal = jump ? 0 : camera[`${axis}Goal`];
      const speed = `${axis}Speed`;
      if (jump) {
        moving ||= camera[axis] !== 0;
        camera[axis] = 0;
        camera[speed] = 0;
        continue;
      }
      const step = Math.min(dt, MAX_STEP);
      camera[speed] += ((goal - camera[axis]) * STIFFNESS - camera[speed] * DAMPING) * step;
      camera[axis] += camera[speed] * step;
      if (Math.abs(goal - camera[axis]) < REST && Math.abs(camera[speed]) < REST) {
        moving ||= camera[axis] !== goal;
        camera[axis] = goal;
        camera[speed] = 0;
      } else moving = true;
    }
    if (moving) project();
    return moving && !jump;
  }

  function meets([ax, ay], [bx, by], [cx, cy], [dx, dy]) {
    const base = (bx - ax) * (dy - cy) - (by - ay) * (dx - cx);
    if (!base) return -1;
    const t = ((cx - ax) * (dy - cy) - (cy - ay) * (dx - cx)) / base;
    const u = ((cx - ax) * (by - ay) - (cy - ay) * (bx - ax)) / base;
    return t > 0 && t <= 1 && u >= 0 && u <= 1 ? t : -1;
  }

  function away([px, py], [ax, ay], [bx, by]) {
    const [dx, dy] = [bx - ax, by - ay];
    const t = clamp(((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy || 1), 0, 1);
    return Math.hypot(px - ax - dx * t, py - ay - dy * t);
  }

  return {
    layout,
    move,
    pull,
    light,
    aim(yaw, pitch) {
      camera.yawGoal = yaw;
      camera.pitchGoal = pitch;
    },
    turn(yaw, pitch) {
      camera.yaw = yaw;
      camera.pitch = pitch;
      project();
    },
    crossed(from, to) {
      const hits = [];
      for (const s of strings) {
        const t = Math.max(meets(from, to, s.points[0], s.points[1]), meets(from, to, s.points[1], s.points[2]));
        if (t >= 0) hits.push({ s, t });
      }
      return hits.sort((a, b) => a.t - b.t);
    },
    nearest(point) {
      const touched = strings.filter(({ base: [x, y, size] }) => Math.abs(point[0] - x) <= 16 * size && point[1] <= y && point[1] >= y - 34 * size);
      if (touched.length) return touched.reduce((a, b) => (Math.abs(b.base[0] - point[0]) < Math.abs(a.base[0] - point[0]) ? b : a));
      let best = null;
      let least = Infinity;
      for (const s of strings) {
        const gap = Math.min(away(point, s.points[0], s.points[1]), away(point, s.points[1], s.points[2]));
        if (gap < least) [best, least] = [s, gap];
      }
      return least <= Math.max(24, REACH * scale) ? best : null;
    },
  };
}
