"use strict";
// Documents tab: list, read, and change documents with the assistant (never silently).
// The assistant only ever PROPOSES a full new version. You review before/after, then Accept or Reject.
// Every Accept keeps the previous copy, so any change can be undone from "Earlier versions".

async function ensureModels() {
  if (state.models) return;
  try { const j = await api("/api/models"); state.models = j.models; state.cloud = j.cloud; } catch (e) { state.models = []; state.cloud = { available: false }; }
}

function modelPicker() {
  const sel = el("select", {}, ...(state.models || []).map(x => el("option", { value: x.id, textContent: x.label })));
  if (!state.model || !(state.models || []).some(x => x.id === state.model)) state.model = localStorage.getItem("awa.model") || ((state.models || [])[0] || {}).id;
  sel.value = state.model;
  sel.onchange = () => { state.model = sel.value; localStorage.setItem("awa.model", state.model); };
  return sel;
}

function labelPill(l) { return el("span", { className: "pill" + (l === "local-only" ? " local" : ""), textContent: l }); }
function backBtn(fn, text) { return el("button", { className: "ghost", textContent: "← " + (text || "Back"), onclick: fn, style: "margin-bottom:10px" }); }

// Documents are created and changed from the chat (+ menu or /doc). This screen only opens when you follow a link:
// a chat card or a task's Doc field. "Back" returns to wherever you came from.
function leaveDoc() { state.docOpen = null; state.docMode = null; setTab(state.docBack || "chat"); }

function openDocFromTask(topic, name) {
  state.docBack = "tracker"; state.docTopic = topic; state.docOpen = { topic, name: String(name).replace(/\.md$/i, "") }; state.docMode = null;
  setTab("docs");
}
function openDocFromChat(topic, name) {
  state.docBack = "chat"; state.docTopic = topic; state.docOpen = { topic, name }; state.docMode = null;
  setTab("docs");
}

function renderDocs(m) {
  if (state.docMode && state.docMode.kind === "review") return renderReview(m);
  if (state.docOpen && state.docOpen.path) return renderFileView(m);
  if (state.docOpen) return renderDocView(m);
  setTab(state.docBack || "chat");
}

// ---------- read one ----------
async function renderDocView(m) {
  const { topic, name } = state.docOpen;
  m.append(backBtn(leaveDoc, state.docBack === "tracker" ? "Tracker" : "Chat"));
  let d;
  try { d = await api("/api/doc?topic=" + encodeURIComponent(topic) + "&name=" + encodeURIComponent(name)); }
  catch (e) { m.append(el("div", { className: "err", textContent: e.message === "document not found" ? 'There is no document called "' + name + '" in ' + topic + " yet." : e.message })); return; }
  await ensureModels();
  const lab = el("select", {}, ...["local-only", "cloud-allowed"].map(l => el("option", { value: l, textContent: l })));
  lab.value = d.label;
  lab.onchange = async () => {
    if (lab.value === "cloud-allowed" && !confirm("Mark this document as cloud-allowed? Nothing is sent anywhere yet. It only allows sending later, after you approve each send.")) { lab.value = d.label; return; }
    try { d = await api("/api/doc/label", { topic, name, label: lab.value }); } catch (e) { alert(e.message); }
  };
  m.append(el("div", { style: "display:flex;gap:8px;align-items:center;margin-bottom:8px" }, el("b", { textContent: d.name, style: "flex:1;font-size:18px;word-break:break-word" }), lab));
  m.append(el("div", { className: "docbody", textContent: d.body || "(empty)" }));
  const ins = el("textarea", { rows: 3, placeholder: 'Ask for a change, e.g. "Make the second paragraph shorter". You will see before and after first.', style: "width:100%" });
  m.append(el("label", { textContent: "Change this document with the assistant", className: "lbl" }), ins, el("div", { className: "ctl" }, modelPicker(),
    el("button", { className: "pri", textContent: "Propose change", onclick: () => {
      if (!ins.value.trim()) return;
      state.docMode = { kind: "review", topic, name, label: d.label, instruction: ins.value.trim(), isNew: false };
      render();
    } })));
  if (d.versions.length) {
    const vs = el("select", { style: "flex:1;min-width:0" }, ...d.versions.slice().reverse().map(v => el("option", { value: v, textContent: fmtVersion(v) })));
    m.append(el("label", { textContent: "Earlier versions (kept automatically)", className: "lbl" }), el("div", { className: "ctl" }, vs,
      el("button", { className: "ghost", textContent: "Restore", onclick: async () => {
        if (!confirm("Restore the version from " + fmtVersion(vs.value) + "? The current text is kept as an earlier version.")) return;
        try { await api("/api/doc/restore", { topic, name, version: vs.value }); render(); } catch (e) { alert(e.message); }
      } })));
  }
  m.append(el("a", { href: "/api/doc/download?topic=" + encodeURIComponent(topic) + "&name=" + encodeURIComponent(name), className: "ghost dl", textContent: "⬇ Download a copy (.md)", style: "margin-top:16px" }));
  m.append(el("button", { className: "ghost", textContent: "🗑 Delete document", style: "color:var(--hi);margin-top:12px;display:block", onclick: async () => {
    if (!confirm('Delete "' + d.name + '"? It is moved to a trash folder on the laptop, not erased.')) return;
    try { await api("/api/doc/delete", { topic, name }); leaveDoc(); } catch (e) { alert(e.message); }
  } }));
}
function fmtVersion(v) { return v.slice(6, 8) + "/" + v.slice(4, 6) + " " + v.slice(9, 11) + ":" + v.slice(11, 13); }

// ---------- review (before / after) ----------
function lineDiff(a, b) {
  const x = a.split("\n"), y = b.split("\n");
  if (x.length * y.length > 400000) return null;
  const dp = Array.from({ length: x.length + 1 }, () => new Int32Array(y.length + 1));
  for (let i = x.length - 1; i >= 0; i--) for (let j = y.length - 1; j >= 0; j--) dp[i][j] = x[i] === y[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const out = []; let i = 0, j = 0;
  while (i < x.length && j < y.length) {
    if (x[i] === y[j]) { out.push({ t: "same", s: x[i] }); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) out.push({ t: "del", s: x[i++] });
    else out.push({ t: "add", s: y[j++] });
  }
  while (i < x.length) out.push({ t: "del", s: x[i++] });
  while (j < y.length) out.push({ t: "add", s: y[j++] });
  return out;
}

async function renderReview(m) {
  const r = state.docMode;
  const cancel = () => { state.docMode = null; render(); };
  m.append(backBtn(cancel, "Back to document"));
  m.append(el("div", { style: "font-weight:600;margin-bottom:6px", textContent: r.name }), el("div", { className: "meta", textContent: "Instruction: " + r.instruction, style: "margin-bottom:10px" }));
  const box = el("div", {}, el("div", { className: "empty", textContent: "…the assistant is " + (r.isNew ? "drafting" : "preparing the change") + ". You can leave this screen; nothing is saved until you accept." }));
  m.append(box);
  if (!r.result && !r.running) {
    r.running = runJob("/api/doc/propose", { topic: r.topic, name: r.name, instruction: r.instruction, model: state.model })
      .then(res => { r.result = res; }, e => { r.error = e.message; })
      .finally(() => { r.running = null; if (state.docMode === r) render(); });
  }
  if (r.running) return;
  if (r.error) { box.replaceChildren(el("div", { className: "err", textContent: r.error }), el("button", { className: "ghost", textContent: "Try again", onclick: () => { r.error = null; render(); } })); return; }
  const { before, after } = r.result;
  const ops = before ? lineDiff(before, after) : null;
  const view = el("div", { className: "diff" });
  if (ops) {
    ops.forEach(o => view.append(el("div", { className: "dl " + o.t, textContent: (o.t === "add" ? "+ " : o.t === "del" ? "− " : "  ") + o.s })));
    if (ops.every(o => o.t === "same")) view.prepend(el("div", { className: "meta", textContent: "The assistant proposed no changes." }));
  } else view.append(el("div", { className: "dl add", textContent: after }));
  const accept = el("button", { className: "pri", textContent: "Accept and save", onclick: async () => {
    accept.disabled = true;
    try {
      await api("/api/doc/save", { topic: r.topic, name: r.name, label: r.label, body: after });
      state.docOpen = { topic: r.topic, name: r.name }; state.docMode = null; state.docTopic = r.topic; render();
    } catch (e) { alert(e.message); accept.disabled = false; }
  } });
  box.replaceChildren(
    el("div", { className: "meta", textContent: before ? "Green lines are added, red lines are removed." : "This is the proposed text. Nothing is saved yet." }), view,
    el("div", { style: "display:flex;gap:8px;margin-top:14px" }, el("button", { className: "ghost", textContent: "Reject", onclick: cancel }), el("span", { style: "flex:1" }), accept));
}
