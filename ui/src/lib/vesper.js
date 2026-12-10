// Little sister's cameo: her on/off switches (saved on this device) and her sound effects, made on the spot so no files are needed.
import { reactive } from "vue";

const KEYS = { on: "nox.cameo", sound: "nox.cameoSound" };
export const cameo = reactive({ on: localStorage.getItem(KEYS.on) !== "off", sound: localStorage.getItem(KEYS.sound) !== "off", preview: false });
export function setCameo(key, value) {
  cameo[key] = value;
  localStorage.setItem(KEYS[key], value ? "on" : "off");
}

// A browser only lets a page make sound after it has been tapped once.
let ctx = null;
function unlock() {
  const Audio = window.AudioContext || window.webkitAudioContext;
  if (!Audio) return;
  ctx = ctx || new Audio();
  if (ctx.state !== "running") ctx.resume().catch(() => {});
}
window.addEventListener("pointerdown", unlock, { capture: true, passive: true });

// One note that slides from one pitch to another.
function note(from, to, at, length, type = "sine", volume = 0.12) {
  const osc = ctx.createOscillator(), gain = ctx.createGain(), start = ctx.currentTime + at;
  osc.type = type;
  osc.frequency.setValueAtTime(from, start);
  osc.frequency.exponentialRampToValueAtTime(to, start + length);
  gain.gain.setValueAtTime(0.0001, start);
  gain.gain.exponentialRampToValueAtTime(volume, start + 0.02);
  gain.gain.exponentialRampToValueAtTime(0.0001, start + length);
  osc.connect(gain).connect(ctx.destination);
  osc.start(start);
  osc.stop(start + length + 0.05);
}

const SOUNDS = {
  peek: () => { note(700, 1150, 0, 0.12); note(950, 1550, 0.16, 0.14); },          // "pi-ip?"
  hmph: () => { note(210, 190, 0, 0.12, "triangle", 0.18); note(175, 110, 0.15, 0.3, "triangle", 0.2); },   // big sis is not amused
  bye: () => { note(1300, 320, 0, 0.35, "sine", 0.09); note(1600, 1700, 0.34, 0.07, "sine", 0.07); },       // whoosh, pip
};
export function sfx(name) {
  if (cameo.sound && ctx && ctx.state === "running") SOUNDS[name]();
}
