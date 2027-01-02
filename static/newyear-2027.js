import { dayOf, inSeason, msUntilTomorrow } from "./newyear-2027-days.js";

const KEY = "listenmiao:newyear-2027";
const OFF = "off";
const STYLES = "newyear-2027.css";
const SCENE = "./newyear-2027-scene.js";
const REMINDER = "按版本號可以再打開新年裝扮";
let wanted = readChoice();
let scene = null;
let outfit = null;
let timer = 0;

function readChoice() {
  try {
    return localStorage.getItem(KEY) !== OFF;
  } catch {
    return true;
  }
}

function saveChoice() {
  try {
    if (wanted) localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, OFF);
  } catch {
    return;
  }
}

const row = document.createElement("label");
const box = document.createElement("input");
const name = document.createElement("span");
row.className = "share-row";
row.style.marginTop = "12px";
box.type = "checkbox";
box.id = "newyear-2027";
name.textContent = "新年裝扮";
row.append(box, name);

function loadStyles() {
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = STYLES;
  return new Promise((resolve, reject) => {
    link.addEventListener("load", resolve);
    link.addEventListener("error", () => {
      link.remove();
      reject(new Error(STYLES));
    });
    document.head.append(link);
  });
}

function choose(on) {
  const detail = document.getElementById("status-detail");
  if (on && detail.textContent === REMINDER) detail.textContent = "";
  wanted = on;
  saveChoice();
  refresh();
}

function putAway() {
  choose(false);
  const back = document.getElementById("version-btn");
  if (back.hidden) return;
  back.focus();
  document.getElementById("status-detail").textContent = REMINDER;
  document.getElementById("announcer").textContent = "已收起新年裝扮，按版本號可以再打開";
}

async function refresh() {
  const now = new Date();
  const day = dayOf(now);
  const open = inSeason(day);
  clearTimeout(timer);
  timer = setTimeout(refresh, msUntilTomorrow(now));
  box.checked = wanted;
  if (!open) row.remove();
  else if (!row.isConnected) document.querySelector("#about-dialog .about-cat")?.before(row);
  if (!open || !wanted) {
    scene?.remove();
    scene = null;
    return;
  }
  if (scene) {
    scene.setDay(day);
    return;
  }
  outfit ??= Promise.all([import(SCENE), loadStyles()]);
  let module;
  try {
    [module] = await outfit;
  } catch {
    return;
  }
  const today = dayOf(new Date());
  if (!scene && wanted && inSeason(today)) scene = module.dressUp(today, putAway);
}

box.addEventListener("change", () => choose(box.checked));
window.addEventListener("storage", ({ key }) => {
  if (key !== KEY && key !== null) return;
  wanted = readChoice();
  refresh();
});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") refresh();
});
refresh();
