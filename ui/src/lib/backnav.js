// The phone's Back button (or back gesture). Instead of leaving the app at once, Back first closes whatever is open on top (a pop-up, the Nox panel, a
// menu), then steps back one screen. At the very top (Today) the first Back shows "Press back again to exit"; a second Back within 2.5 seconds exits.
//
// How: the page keeps one extra history entry (a "sentinel"). Back lands on the entry below it, we do the in-app step and put the sentinel back.
// Parts of the app register a handler with registerBack(priority, fn): fn() returns true if it closed something. Lower priority numbers run first.
const handlers = [];
let lastBack = 0, installed = false, goBack = () => false, say = () => {};
export const onHint = fn => { say = fn; };      // how the "press back again" hint is shown (App passes toast)

export function registerBack(priority, fn) {
  const h = { priority, fn };
  handlers.push(h);
  handlers.sort((a, b) => a.priority - b.priority);
  return () => { const i = handlers.indexOf(h); if (i >= 0) handlers.splice(i, 1); };
}

// One back step. Returns "handled" when something closed or moved back, or "exit" when the user really wants out.
export function stepBack(now = Date.now()) {
  for (const h of handlers.slice()) {
    try { if (h.fn()) return "handled"; } catch (e) { /* a broken handler must never trap the user */ }
  }
  if (goBack()) return "handled";
  if (now - lastBack < 2500) return "exit";
  lastBack = now;
  say("Press back again to exit");
  return "handled";
}
export const _reset = () => { handlers.length = 0; lastBack = 0; goBack = () => false; say = () => {}; };
export const _setNav = fn => { goBack = fn; };

// `navBack()` moves the app one screen back and returns true if it did (false at the top level).
export function installBack(navBack) {
  goBack = navBack;
  if (installed || typeof window === "undefined") return;
  installed = true;
  if (!(history.state && history.state.awa === 1)) {
    history.replaceState({ awa: 0 }, "");
    history.pushState({ awa: 1 }, "");
  }
  window.addEventListener("popstate", e => {
    if (e.state && e.state.awa === 1) return;                 // moving forward onto the sentinel: nothing to do
    const r = stepBack();
    if (r === "exit") { history.back(); return; }              // we are on the base entry: one more Back leaves the app
    history.pushState({ awa: 1 }, "");                         // stay in the app: put the sentinel back
  });
}
