// Size of the text across the app, chosen per device.
export const SIZES = { min: 12, max: 20, normal: 16 };
export function getTextSize() {
  const n = Number(localStorage.getItem("awa.textSize"));
  return n >= SIZES.min && n <= SIZES.max ? n : SIZES.normal;
}
export function setTextSize(n) {
  localStorage.setItem("awa.textSize", String(n));
  applyTextSize();
}
// Font sizes are written in rem (16px = 1rem), so setting the page's base size scales all of them.
export function applyTextSize() { document.documentElement.style.fontSize = getTextSize() + "px"; }
