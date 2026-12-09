// Workspaces: which one this device is working in, and the header every request carries.
// The active workspace is kept on THIS device (localStorage); the laptop checks it on every request and refuses an unknown one.
const KEY = "awa-workspace";
export const getActive = () => { try { return localStorage.getItem(KEY) || ""; } catch (e) { return ""; } };
export const setActive = id => { try { if (id) localStorage.setItem(KEY, id); else localStorage.removeItem(KEY); } catch (e) { /* private mode: stay on the default */ } };

// Device-wide calls that must work whatever workspace is remembered (the list itself, the lock).
const DEVICE = ["/api/auth/", "/api/workspaces"];
const isApi = u => u.startsWith("/api/") || u.startsWith(location.origin + "/api/");

// First visit from this device (or the remembered workspace is gone): ask the laptop which workspaces exist and use the first one.
let ensuring = null;
async function ensureActive(orig, force) {
  if (getActive() && !force) return true;
  ensuring = ensuring || (async () => {
    try {
      const r = await orig("/api/workspaces");
      if (!r.ok) return false;
      const j = await r.json();
      const list = (j.workspaces || []).filter(w => !w.archived);
      if (!list.length) return false;
      if (!list.some(w => w.id === getActive())) setActive(list[0].id);
      return true;
    } catch (e) { return false; }
    finally { ensuring = null; }
  })();
  return ensuring;
}

// Every same-origin /api call gets X-Workspace, so no screen has to remember to send it. If the laptop says the workspace is missing or
// unknown, pick a valid one and try the request once more.
export function installWorkspaceHeader() {
  if (window.__awaWs) return;
  window.__awaWs = true;
  const orig = window.fetch.bind(window);
  const withHeader = (input, init) => {
    const url = typeof input === "string" ? input : (input && input.url) || "";
    const path = url.replace(location.origin, "");
    const id = getActive();
    if (id && isApi(url) && !DEVICE.some(p => path.startsWith(p))) {
      return [input, { ...(init || {}), headers: { ...Object.fromEntries(new Headers((init && init.headers) || (typeof input !== "string" && input.headers) || {})), "X-Workspace": id } }, true];
    }
    return [input, init, isApi(url) && !DEVICE.some(p => path.startsWith(p))];
  };
  window.fetch = async (input, init) => {
    let args;
    try { args = withHeader(input, init); } catch (e) { return orig(input, init); }
    if (args[2] && !getActive() && await ensureActive(orig)) args = withHeader(input, init);
    const r = await orig(args[0], args[1]);
    if (args[2] && r.status === 400) {
      try {
        const j = await r.clone().json();
        if ((j.code === "workspace_required" || j.code === "workspace_unknown") && await ensureActive(orig, j.code === "workspace_unknown")) {
          const again = withHeader(input, init);
          if ((again[1] && again[1].headers && again[1].headers["X-Workspace"]) !== undefined) return orig(again[0], again[1]);
        }
      } catch (e) { /* not our error */ }
    }
    return r;
  };
}

// For things the browser loads itself (audio, pictures): the workspace goes in the address.
export const wsUrl = u => { const id = getActive(); return id && u.startsWith("/api/") ? u + (u.includes("?") ? "&" : "?") + "ws=" + encodeURIComponent(id) : u; };
