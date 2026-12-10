// Size of the text in chats (messages and the message box), chosen per device.
export const SIZES = { min: 12, max: 20, normal: 16 };
export function getTextSize() {
  const n = Number(localStorage.getItem("awa.textSize"));
  return n >= SIZES.min && n <= SIZES.max ? n : SIZES.normal;
}
export function setTextSize(n) {
  localStorage.setItem("awa.textSize", String(n));
  applyTextSize();
}
export function applyTextSize() { document.documentElement.style.setProperty("--chat-fs", getTextSize() + "px"); }
