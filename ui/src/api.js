// Talking to the Python server on the laptop.
export const sleep = ms => new Promise(r => setTimeout(r, ms));

const NO_REACH = "Couldn't reach the laptop. Check your connection and try again.";

// The laptop asks for the PIN: tell the app so it can show the lock screen.
function locked(r, j) {
  if (r.status === 401 && j && j.error === "locked") { window.dispatchEvent(new Event("awa-locked")); return true; }
  return false;
}

export async function api(path, body) {
  const opts = body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  let r;
  try { r = await fetch(path, opts); }
  catch (e) {
    // A phone that just resumed the page often fails the first request. Reads are safe to retry once.
    if (body) throw new Error(NO_REACH);
    await sleep(1000);
    try { r = await fetch(path, opts); } catch (e2) { throw new Error(NO_REACH); }
  }
  const j = await r.json();
  if (locked(r, j)) throw new Error("The app is locked. Enter your PIN.");
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

// Send a file chosen on the phone to the laptop, into the topic's folder in Files. Returns { path, name, size }.
export async function uploadFile(file, topic) {
  let r;
  try { r = await fetch("/api/upload?name=" + encodeURIComponent(file.name) + "&topic=" + encodeURIComponent(topic || ""), { method: "POST", body: file }); }
  catch (e) { throw new Error(NO_REACH); }
  const j = await r.json();
  if (locked(r, j)) throw new Error("The app is locked. Enter your PIN.");
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

// Poll a background job until it finishes (the same mechanism chat uses). Returns the job's result.
export async function pollJob(cid, limitMs = 15 * 60 * 1000) {
  const t0 = Date.now();
  while (Date.now() - t0 < limitMs) {
    await sleep(1500);
    let j;
    try { j = await api("/api/chatjob/" + cid); } catch (e) { continue; }
    if (j.status === "done") return j.reply;
    if (j.status === "error") throw new Error(j.error);
  }
  throw new Error("This is taking too long. Check back later.");
}

// Send raw bytes (a recording) as a background job and wait for its result.
export async function uploadJob(path, blob) {
  const cid = Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
  let r;
  try { r = await fetch(path + (path.includes("?") ? "&" : "?") + "cid=" + cid, { method: "POST", headers: { "Content-Type": blob.type || "application/octet-stream" }, body: blob }); }
  catch (e) { throw new Error(NO_REACH); }
  const j = await r.json();
  if (locked(r, j)) throw new Error("The app is locked. Enter your PIN.");
  if (!r.ok) throw new Error(j.error || r.statusText);
  return pollJob(j.job);
}

// Start a background job on the laptop, then poll for its result. Network errors (the phone paused the page,
// brief signal loss) are retried quietly; only a real answer from the server ends the wait.
export async function runJob(path, payload) {
  const cid = Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
  for (let i = 0; ; i++) {
    try { await api(path, { ...payload, cid }); break; }
    catch (e) { if (i >= 20) throw new Error("Can't reach the laptop. Check Tailscale, then try again."); await sleep(1500); }
  }
  const t0 = Date.now();
  while (Date.now() - t0 < 15 * 60 * 1000) {
    await sleep(1500);
    let j;
    try { j = await api("/api/chatjob/" + cid); } catch (e) { continue; }
    if (j.status === "done") return j.reply;
    if (j.status === "error") throw new Error(j.error);
  }
  throw new Error("This is taking too long. Check back later.");
}
