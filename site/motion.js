const KEY = "listenmiao-site:motion";
const root = document.documentElement;
const query = matchMedia("(prefers-reduced-motion: reduce)");
const listeners = new Set();
let choice = null;

try {
  choice = localStorage.getItem(KEY);
} catch {}

export const still = () => (choice ? choice === "off" : query.matches);

const apply = () => {
  root.dataset.motion = still() ? "off" : "on";
  for (const listener of listeners) listener(still());
};

export function setMotion(on) {
  choice = on ? "on" : "off";
  try {
    localStorage.setItem(KEY, choice);
  } catch {}
  apply();
}

export function onMotion(listener) {
  listeners.add(listener);
}

query.addEventListener("change", apply);
apply();
