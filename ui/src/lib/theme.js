// Light / dark: "auto" follows the phone or laptop setting; "light" and "dark" force one.
// The choice is kept on the laptop, so every phone, browser and installed app shows the same; this device keeps a copy
// (localStorage) only so the first paint is already in the right colours.
const KEY = "awa.theme";
const LIGHT_BAR = "#ffffff", DARK_BAR = "#1f3a5f", FORCED_DARK_BAR = "#1b222b";   // the phone's status-bar colour
export const getTheme = () => { const t = localStorage.getItem(KEY); return t === "light" || t === "dark" ? t : "auto"; };
export function applyTheme(t = getTheme()) {
  if (t === "light" || t === "dark") document.documentElement.setAttribute("data-theme", t);
  else document.documentElement.removeAttribute("data-theme");
  // index.html has one theme-color tag for a light phone and one for a dark phone; a forced theme sets both.
  for (const m of document.querySelectorAll('meta[name="theme-color"]')) {
    const darkTag = (m.getAttribute("media") || "").includes("dark");
    m.setAttribute("content", t === "light" ? LIGHT_BAR : t === "dark" ? FORCED_DARK_BAR : darkTag ? DARK_BAR : LIGHT_BAR);
  }
}
function keep(t) {
  if (t === "light" || t === "dark") localStorage.setItem(KEY, t); else localStorage.removeItem(KEY);
  applyTheme(t);
}
// Chosen in Settings: here at once, and on the laptop for every other device.
export function setTheme(t) {
  keep(t);
  fetch("/api/settings/set", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ theme: t }) }).catch(() => {});
}
// The laptop's choice (from the sign-in status check): follow it if another device changed it.
// Nothing saved on the laptop yet (first time): this device's own choice becomes the shared one (once signed in).
export function syncTheme(t, authed) {
  if (t === "auto" || t === "light" || t === "dark") { if (t !== getTheme()) keep(t); }
  else if (t === undefined && authed && getTheme() !== "auto") setTheme(getTheme());
}
