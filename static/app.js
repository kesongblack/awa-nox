"use strict";
const $ = (s, r = document) => r.querySelector(s);
const el = (t, props = {}, ...kids) => {
  const e = Object.assign(document.createElement(t), props);
  kids.flat().forEach(k => e.append(k));
  return e;
};
const state = { topics: [], status: [], priority: [], kind: [], tab: "tracker", chatTopic: null, fStatus: "", fPri: "", open: {} };

async function api(path, body) {
  const opts = body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  let r;
  try { r = await fetch(path, opts); }
  catch (e) {
    // A phone that just resumed the page often fails the first request. Reads are safe to retry once.
    if (body) throw new Error("Couldn't reach the laptop. Check your connection and try again.");
    await new Promise(res => setTimeout(res, 1000));
    try { r = await fetch(path, opts); } catch (e2) { throw new Error("Couldn't reach the laptop. Check your connection and try again."); }
  }
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
async function load() {
  const j = await api("/api/topics");
  Object.assign(state, { topics: j.topics, status: j.status, priority: j.priority, kind: j.kind });
  if (!state.chatTopic || !j.topics.some(t => t.name === state.chatTopic)) state.chatTopic = (j.topics[0] || {}).name || null;
  render();
}

function setTab(t) {
  state.tab = t;
  const lit = t === "docs" ? (state.docBack || "chat") : t === "settings" ? (state.settingsBack === "docs" ? "chat" : state.settingsBack) : t;  // a document or settings screen keeps the tab it was opened from lit
  for (const k of ["tracker", "chat"]) $("#tab-" + k).classList.toggle("on", lit === k);
  $("#title").textContent = { tracker: "Tracker", docs: "Document", chat: "Chat", settings: "Settings" }[t];
  render();
}
$("#gear").onclick = () => openSettings();
$("#tab-tracker").onclick = () => { state.docOpen = null; state.docMode = null; setTab("tracker"); };
$("#tab-chat").onclick = () => { state.docOpen = null; state.docMode = null; setTab("chat"); };

function render() {
  $("#lbl").style.display = "none";
  document.querySelector(".chatin")?.remove();
  // A fresh container per render: a slow earlier render (still waiting on the network) can then only write
  // into the old, detached one, so screens never end up mixed together.
  const m = el("main", { id: "main" });
  $("#main").replaceWith(m);
  if (state.tab === "tracker") renderTracker(m); else if (state.tab === "docs") renderDocs(m); else if (state.tab === "settings") renderSettings(m); else renderChat(m);
}

// ---------- tracker ----------
function renderTracker(m) {
  const sel = (opts, key, ph) => {
    const s = el("select", {}, el("option", { value: "", textContent: ph }), ...opts.filter(Boolean).map(o => el("option", { value: o, textContent: o })));
    s.value = state[key];
    s.onchange = () => { state[key] = s.value; render(); };
    return s;
  };
  m.append(el("div", { className: "filters" }, sel(state.status, "fStatus", "All statuses"), sel(state.priority, "fPri", "All priorities")));
  if (!state.topics.length) m.append(el("div", { className: "empty", textContent: "No topics yet. Add one below." }));
  for (const tp of state.topics) {
    const tasks = tp.tasks.filter(t => (!state.fStatus || t.status === state.fStatus) && (!state.fPri || t.priority === state.fPri));
    const d = el("details", { className: "topic", open: state.open[tp.name] !== false });
    d.ontoggle = () => { state.open[tp.name] = d.open; };
    const left = tp.tasks.filter(t => t.status !== "done").length;
    d.append(el("summary", {}, tp.name, el("span", { className: "pill local", textContent: tp.label }), el("span", { className: "n", textContent: left + " open" })));
    for (const t of tasks) d.append(taskRow(tp, t));
    const inp = el("input", { placeholder: "Add a sub-task…", enterKeyHint: "done" });
    const add = async () => {
      if (!inp.value.trim()) return;
      await run(() => api("/api/task", { topic: tp.name, task: { title: inp.value.trim(), status: "todo" } }));
    };
    inp.onkeydown = e => { if (e.key === "Enter") add(); };
    d.append(el("div", { className: "add" }, inp, el("button", { className: "pri", textContent: "Add", onclick: add })));
    m.append(d);
  }
  const nt = el("input", { placeholder: "New topic name…", enterKeyHint: "done" });
  const addTopic = () => nt.value.trim() && run(() => api("/api/topic", { name: nt.value.trim() }));
  nt.onkeydown = e => { if (e.key === "Enter") addTopic(); };
  m.append(el("div", { className: "add", style: "border:0;padding:4px 0" }, nt, el("button", { className: "ghost", textContent: "+ Topic", onclick: addTopic })));
}

function taskRow(tp, t) {
  const cb = el("input", { type: "checkbox", checked: t.status === "done" });
  cb.onchange = () => run(() => api("/api/task", { topic: tp.name, task: { ...t, status: cb.checked ? "done" : "todo" } }));
  const meta = el("div", { className: "meta" });
  if (t.priority) meta.append(el("span", { className: "p-" + t.priority, textContent: t.priority }));
  if (t.status !== "todo" && t.status !== "done") meta.append(el("span", { textContent: t.status }));
  if (t.estimate) meta.append(el("span", { textContent: t.estimate }));
  if (t.due) meta.append(el("span", { textContent: "due " + t.due }));
  if (t.repeat) meta.append(el("span", { textContent: "↻ " + t.repeat }));
  if (t.doc) meta.append(el("a", { textContent: "📄 " + t.doc, href: "#", style: "color:var(--accent)", onclick: e => { e.preventDefault(); if (isPathLike(t.doc)) openFile(t.doc, "tracker"); else openDocFromTask(tp.name, t.doc); } }));
  const acts = el("div", { className: "acts" },
    el("button", { className: "mini", textContent: "💬 Chat", onclick: () => chatAbout(tp, t) }),
    el("button", { className: "mini", textContent: "✎ Edit", onclick: () => editTask(tp, t) }),
    el("button", { className: "mini del", textContent: "🗑 Delete", onclick: () => deleteTask(tp, t) }));
  const body = el("div", { className: "t" }, el("b", { textContent: t.title }), meta, acts);
  return el("div", { className: "task" + (t.status === "done" ? " done" : "") }, cb, body);
}

function deleteTask(tp, t) {
  if (!confirm('Delete "' + t.title + '"?')) return;
  run(() => api("/api/task/delete", { topic: tp.name, id: t.id }));
}

// A sub-task gets its own conversation (created on first use, reopened afterwards) that only sees that sub-task.
async function chatAbout(tp, t) {
  try {
    const j = await api("/api/conv/new", { topic: tp.name, title: t.title, task_id: t.id });
    state.chatTopic = tp.name; state.conv[tp.name] = j.conv.id; delete state.convs[tp.name];
    setTab("chat");
  } catch (e) { alert(e.message); }
}

// Chat history window: all conversations of a topic.
async function openHistory(topic) {
  const convs = await loadConvs(topic);
  const dlg2 = el("dialog", { className: "hist" });
  const close = () => { dlg2.close(); dlg2.remove(); };
  dlg2.addEventListener("cancel", () => dlg2.remove());
  const body = el("div", {});
  const paint = list => {
    body.replaceChildren(...list.slice().sort((a, b) => (b.last || "").localeCompare(a.last || "")).map(c => {
      const when = c.last ? new Date(c.last).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
      const row = el("div", { className: "hrow" + (c.id === curConv(topic) ? " cur" : "") },
        el("div", { className: "hmain", onclick: () => { state.conv[topic] = c.id; close(); render(); } },
          el("b", { textContent: c.title }),
          el("div", { className: "meta", textContent: [c.task_id ? "sub-task chat" : "", (c.count || 0) + " messages", when].filter(Boolean).join(" · ") })));
      if (c.id !== "general") {
        row.append(el("button", { className: "mini", textContent: "✎", title: "Rename", onclick: async () => {
          const t = prompt("Rename this chat", c.title); if (!t) return;
          try { paint((await api("/api/conv/rename", { topic, conv: c.id, title: t })).convs); state.convs[topic] = null; } catch (e) { alert(e.message); }
        } }), el("button", { className: "mini del", textContent: "🗑", title: "Delete (kept in a trash folder)", onclick: async () => {
          if (!confirm('Delete the chat "' + c.title + '"? It is moved to a trash folder on the laptop.')) return;
          try {
            paint((await api("/api/conv/delete", { topic, conv: c.id })).convs);
            delete state.chats[ckey(topic, c.id)]; if (curConv(topic) === c.id) state.conv[topic] = "general";
          } catch (e) { alert(e.message); }
        } }));
      }
      return row;
    }));
  };
  paint(convs);
  dlg2.append(el("b", { textContent: "Chats in " + topic }), body, el("div", { style: "margin-top:12px;text-align:right" }, el("button", { className: "ghost", textContent: "Close", onclick: () => { close(); render(); } })));
  document.body.append(dlg2);
  dlg2.showModal();
}

async function run(fn) {
  try { const j = await fn(); state.topics = j.topics; render(); }
  catch (e) { alert(e.message); }
}

const dlg = $("#dlg"), form = $("#form");
function fillSel(name, opts) {
  const s = form.elements[name];
  s.replaceChildren(...opts.map(o => el("option", { value: o, textContent: o || "—" })));
}
function editTask(tp, t) {
  fillSel("status", state.status); fillSel("priority", state.priority); fillSel("kind", state.kind);
  for (const k of ["title", "status", "priority", "due", "estimate", "kind", "repeat", "doc", "notes"]) form.elements[k].value = t[k] || "";
  dlg.dataset.topic = tp.name; dlg.dataset.id = t.id;
  dlg.showModal();
}
$("#cancel").onclick = () => dlg.close();
$("#del").onclick = async () => {
  if (!confirm("Delete this sub-task?")) return;
  dlg.close();
  run(() => api("/api/task/delete", { topic: dlg.dataset.topic, id: dlg.dataset.id }));
};
form.onsubmit = () => {
  const tp = state.topics.find(x => x.name === dlg.dataset.topic);
  const old = tp.tasks.find(x => x.id === dlg.dataset.id);
  const t = { ...old };
  for (const k of ["title", "status", "priority", "due", "estimate", "kind", "repeat", "doc", "notes"]) t[k] = form.elements[k].value;
  run(() => api("/api/task", { topic: tp.name, task: t }));
};

// ---------- chat ----------
// Chats live in memory (state.chats) and are loaded from the server once per topic.
// Sending never blocks: messages are queued per topic and sent one at a time, so replies
// stay in order, you can keep typing, and switching tabs does not lose a pending reply.
state.chats = {}; state.queue = {}; state.busy = {}; state.conv = {}; state.convs = {};

// Each topic has several conversations: "general" plus one per sub-task or any you start yourself.
const curConv = topic => state.conv[topic] || "general";
const ckey = (topic, conv) => topic + "|" + (conv || curConv(topic));

async function loadConvs(topic) {
  try { state.convs[topic] = (await api("/api/convs?topic=" + encodeURIComponent(topic))).convs; } catch (e) { state.convs[topic] = state.convs[topic] || [{ id: "general", title: "General" }]; }
  return state.convs[topic];
}

async function loadChat(topic, conv) {
  const key = ckey(topic, conv);
  if (state.chats[key]) return;
  try {
    state.chats[key] = (await api("/api/chat/" + encodeURIComponent(topic) + "?conv=" + encodeURIComponent(conv || curConv(topic)))).messages.map(x =>
      x.doc ? { role: x.role, content: x.content, kind: "doc", state: "saved", name: x.doc.name, label: x.doc.label }
      : x.file ? { role: x.role, content: x.content, kind: "doc", state: "saved", name: x.file.name, path: x.file.path }
            : { role: x.role, content: x.content });
  } catch (e) { state.chats[key] = []; }
}

// A document card in the chat: review the assistant's proposal here, then Accept (saves, keeps the old
// version) or Reject. After saving it becomes a link to the document.
function docCard(x, topic) {
  const card = el("div", { className: "msg assistant doccard" });
  if (x.state === "saved") {
    card.append(el("div", { textContent: x.content || "Saved “" + x.name + "”." }));
    if (x.note) card.append(el("div", { className: "meta", textContent: x.note, style: "word-break:break-all" }));
    card.append(el("button", { className: "mini", textContent: "📄 Open " + x.name, style: "margin-top:8px", onclick: () => x.path ? openFile(x.path, "chat") : openDocFromChat(topic, x.name) }));
  } else if (x.state === "rejected") {
    card.append(el("div", { className: "meta", textContent: "Discarded the proposed “" + x.name + "”. Nothing was saved." }));
  } else if (x.state === "error") {
    card.className = "msg err"; card.textContent = x.content;
  } else if (x.state === "review") {
    const { before, after } = x.result;
    const ops = before ? lineDiff(before, after) : null;
    const lines = ops ? ops.map(o => ({ t: o.t, s: o.s })) : after.split("\n").map(s => ({ t: "add", s }));
    const changed = ops ? ops.some(o => o.t !== "same") : true;
    const head = el("div", { style: "font-weight:600" }, (x.path ? "📁 " : "📄 ") + x.name, el("span", { className: "meta", textContent: before ? "  proposed change" : "  new document" }));
    const view = el("div", { className: "diff", style: "margin-top:8px" });
    const full = !!x.showAll;
    // For a change, hide long stretches of unchanged lines so the edit itself stays easy to see.
    const shown = full || !ops ? lines : lines.filter((l, i) => l.t !== "same" || lines.slice(Math.max(0, i - 1), i + 2).some(n => n.t !== "same"));
    shown.forEach(l => view.append(el("div", { className: "dl " + (ops ? l.t : "plain"), textContent: (ops ? (l.t === "add" ? "+ " : l.t === "del" ? "− " : "  ") : "") + l.s })));
    if (!changed) view.prepend(el("div", { className: "meta", style: "padding:4px 12px", textContent: "The assistant proposed no changes." }));
    const noteEl = x.result.note ? el("div", { className: "meta", textContent: x.result.note, style: "margin-top:6px" }) : "";
    const more = ops && shown.length < lines.length ? el("button", { className: "mini", textContent: "Show the whole document", style: "margin-top:6px", onclick: () => { x.showAll = true; paintChat(); } }) : "";
    const accept = el("button", { className: "pri", textContent: "Accept and save", onclick: async () => {
      accept.disabled = true;
      try {
        if (x.path) {
          // An existing file on the laptop: choose overwrite or a new copy (unless the request said "replace").
          const settings = state.settings || await loadSettings().catch(() => ({ ask_overwrite: true }));
          const explicit = /\b(replace|overwrite)\b/i.test(x.instruction || "");
          const needMode = settings.ask_overwrite && !explicit;
          const office = /\.(docx|xlsx|pptx)$/i.test(x.name);
          const hasFormulas = ((x.result.formula_cells) || []).length > 0;
          let choice = { mode: "overwrite", mark: undefined, allow_formulas: false };
          // Ask when there is something to decide: where to save, whether to show the changes (Office files), formulas.
          if (needMode || office || hasFormulas) choice = await askSave(x, needMode);
          if (!choice) { accept.disabled = false; return; }
          const r = await api("/api/file/save", { path: x.path, plan: x.result.plan, sha: x.result.sha, mode: choice.mode, mark: choice.mark, allow_formulas: choice.allow_formulas, topic, conv: x.conv, chat_instruction: x.instruction });
          x.state = "saved"; x.path = r.path; x.name = r.name;
          x.content = r.mode === "overwrite" ? "Changed “" + r.name + "”." : "Saved a changed copy: “" + r.name + "”.";
          x.note = (r.backup ? "Previous version kept at " + r.backup : "The original was not touched.") + (r.marked ? { word: " Changes are shown as tracked changes in Word.", excel: " Changed cells are highlighted with a was → now note.", ppt: " Changed slides have a was → now comment." }[r.engine] || "" : "");
        } else {
          const d = await api("/api/doc/save", { topic, name: x.name, label: "local-only", body: after, chat_instruction: x.instruction, conv: x.conv });
          x.state = "saved"; x.name = d.name; x.content = "Saved “" + d.name + "” (" + d.label + ").";
        }
      } catch (e) { alert(e.message); accept.disabled = false; return; }
      paintChat();
    } });
    card.append(head, view, noteEl, more, el("div", { style: "display:flex;gap:8px;margin-top:10px" },
      el("button", { className: "ghost", textContent: "Reject", onclick: () => { x.state = "rejected"; paintChat(); } }), el("span", { style: "flex:1" }), accept));
  }
  return card;
}

function paintChat() {
  const box = $("#chatbox");
  if (!box || state.tab !== "chat") return;
  const msgs = state.chats[ckey(state.chatTopic)] || [];
  // A message stays "pending" (dimmed, with a tag) until its reply arrives. The first unanswered one
  // shows "waiting for reply"; the rest show "queued" and are sent one at a time, in order.
  const firstPending = msgs.findIndex(x => x.role === "assistant" && x.pending);
  const nodes = [];
  msgs.forEach((x, i) => {
    if (x.role === "user") {
      const slot = msgs[i + 1];
      const pend = slot && slot.role === "assistant" && slot.pending;
      const tag = pend ? (i + 1 === firstPending ? "⏳ waiting for reply" : "🕓 queued") : "";
      nodes.push(el("div", { className: "msg user" + (pend ? " unsent" : "") }, x.content, tag ? el("div", { className: "tag", textContent: tag }) : ""));
    } else if (x.pending) {
      if (msgs.indexOf(x) === firstPending) nodes.push(el("div", { className: "msg assistant pending", textContent: x.kind === "doc" ? "…drafting “" + x.name + "”" : "…thinking" }));
    } else if (x.kind === "doc") {
      nodes.push(docCard(x, state.chatTopic));
    } else {
      nodes.push(el("div", { className: "msg " + (x.error ? "err" : "assistant"), textContent: x.content }));
    }
  });
  box.replaceChildren(...nodes);
  if (!msgs.length) box.append(el("div", { className: "empty", textContent: "No messages yet. Everything here stays on this laptop." }));
  window.scrollTo(0, document.body.scrollHeight);
}

const sleep = ms => new Promise(r => setTimeout(r, ms));

// Start the job on the laptop, then poll. Network errors (phone paused the page, brief signal loss)
// are retried quietly; only a real answer from the server ends the wait.
async function runJob(path, payload) {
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

const askAndWait = (topic, text, model) => runJob("/api/chat", { topic, text, model: model || state.model });

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible") return;
  if (state.tab === "tracker") load().catch(() => {}); else paintChat();
});

async function pump(key) {
  if (state.busy[key]) return;
  state.busy[key] = true;
  while (state.queue[key] && state.queue[key].length) {
    const job = state.queue[key].shift();
    const [topic] = key.split("|");
    if (job.doc) {
      try {
        job.slot.result = job.doc.path
          ? await runJob("/api/file/propose", { topic, path: job.doc.path, instruction: job.text, model: job.model || state.model })
          : await runJob("/api/doc/propose", { topic, name: job.doc.name, instruction: job.text, model: job.model || state.model });
        job.slot.state = "review";
      }
      catch (e) { job.slot.content = e.message; job.slot.state = "error"; }
    } else {
      try { job.slot.content = await runJob("/api/chat", { topic, conv: job.conv, text: job.text, model: job.model || state.model }); }
      catch (e) { job.slot.content = e.message; job.slot.error = true; }
    }
    job.slot.pending = false;
    if (ckey(state.chatTopic) === key) paintChat();
  }
  state.busy[key] = false;
}

function sendChat(text, doc) {
  const topic = state.chatTopic, conv = curConv(topic), key = ckey(topic, conv);
  const list = state.chats[key] = state.chats[key] || [];
  list.push({ role: "user", content: doc ? (doc.path ? "📁 " : "📄 ") + doc.name + ": " + text : text });
  const slot = doc ? { role: "assistant", content: "", pending: true, kind: "doc", name: doc.name, path: doc.path, instruction: text, conv } : { role: "assistant", content: "", pending: true };
  list.push(slot);
  (state.queue[key] = state.queue[key] || []).push({ text, slot, model: state.model, doc, conv });
  paintChat();
  pump(key);
  // a first message in a new chat names it
  const meta = (state.convs[topic] || []).find(c => c.id === conv);
  if (meta && /^(New chat)$/.test(meta.title)) { meta.title = text.slice(0, 40); api("/api/conv/rename", { topic, conv, title: meta.title }).catch(() => {}); }
}

async function renderChat(m) {
  if (!state.topics.length) { m.append(el("div", { className: "empty", textContent: "Create a topic in the Tracker first." })); return; }
  m.className = "chatpage";
  const sel = el("select", { style: "width:100%" }, ...state.topics.map(t => el("option", { value: t.name, textContent: t.name + " (" + t.label + ")" })));
  sel.value = state.chatTopic;
  sel.onchange = () => { state.chatTopic = sel.value; state.prefill = ""; render(); };
  // Controls sit above the conversation (not inside it): where it runs (Local / Cloud) and which model.
  if (!state.models) {
    try { const j = await api("/api/models"); state.models = j.models; state.cloud = j.cloud; } catch (e) { state.models = []; state.cloud = { available: false }; }
  }
  if (!state.model || !state.models.some(x => x.id === state.model)) state.model = localStorage.getItem("awa.model") || (state.models[0] || {}).id;
  // The run-location (Local / Cloud) and model controls live in the message box, in a row under the text field.
  const hint = el("div", { className: "hint", style: "display:none" });
  const cloudOn = !!(state.cloud && state.cloud.available);
  const localBtn = el("button", { className: "on", textContent: "Local", title: "Runs on this laptop only" });
  const cloudBtn = el("button", { textContent: "Cloud", className: cloudOn ? "" : "off", title: (state.cloud && state.cloud.why) || "" });
  cloudBtn.onclick = () => {
    if (!cloudOn) { hint.textContent = "Cloud isn't set up yet. It needs the approval gate first, so everything stays local for now."; hint.style.display = ""; setTimeout(() => { hint.style.display = "none"; }, 4000); }
  };
  const seg = el("div", { className: "seg" }, localBtn, cloudBtn);
  const msel = el("select", { className: "msel" }, ...state.models.map(x => el("option", { value: x.id, textContent: x.label })));
  msel.value = state.model;
  msel.onchange = () => { state.model = msel.value; localStorage.setItem("awa.model", state.model); };
  // Conversation row: which chat of this topic you're in, the history window, and a new chat.
  const convs = await loadConvs(state.chatTopic);
  if (!convs.some(c => c.id === curConv(state.chatTopic))) state.conv[state.chatTopic] = "general";
  const cur = convs.find(c => c.id === curConv(state.chatTopic)) || convs[0];
  const convBtn = el("button", { className: "convbtn", textContent: "💬 " + cur.title + "  ▾", title: "Chat history", onclick: () => openHistory(state.chatTopic) });
  const newBtn = el("button", { className: "mini", textContent: "+ New chat", onclick: async () => {
    try { const j = await api("/api/conv/new", { topic: state.chatTopic, title: "New chat" }); state.conv[state.chatTopic] = j.conv.id; delete state.convs[state.chatTopic]; render(); } catch (e) { alert(e.message); }
  } });
  m.append(el("div", { className: "chathead" }, sel, el("div", { className: "ctl" }, convBtn, newBtn)), el("div", { id: "chatbox", className: "chatbox" }));
  const ta = el("textarea", { placeholder: "Message (stays on this laptop)…", rows: 1 });
  // "+" menu: start a document request. The same thing works by typing  /doc Name: what it should say
  let docOn = false, known = [], fileT = null;
  const say = t => { hint.textContent = t; hint.style.display = ""; setTimeout(() => { hint.style.display = "none"; }, 4000); };
  const nameIn = el("input", { placeholder: "Document name", className: "dname" });
  nameIn.setAttribute("list", "docnames");  // `list` is read-only as a property, so it has to be set as an attribute
  const names = el("datalist", { id: "docnames" });
  const note = el("span", { className: "meta" });
  const icon = el("span", { textContent: "📄" });
  const fileLbl = el("span", { className: "fname", style: "display:none" });
  const chip = el("div", { className: "chip", style: "display:none" }, icon, nameIn, fileLbl, note,
    el("button", { className: "mini", textContent: "✕", title: "Cancel", onclick: () => setDoc(false) }), names);
  nameIn.oninput = () => { note.textContent = nameIn.value.trim() && known.some(n => n.toLowerCase() === nameIn.value.trim().toLowerCase()) ? "existing: will propose a change" : nameIn.value.trim() ? "new" : ""; };
  async function setDoc(on) {
    docOn = on; fileT = null; chip.style.display = on ? "" : "none"; menu.style.display = "none";
    icon.textContent = "📄"; nameIn.style.display = ""; fileLbl.style.display = "none";
    ta.placeholder = on ? "What should it say, or what should change?" : "Message (stays on this laptop)…";
    if (on) {
      nameIn.focus();
      try { known = (await api("/api/docs?topic=" + encodeURIComponent(state.chatTopic))).docs.map(d => d.name); names.replaceChildren(...known.map(n => el("option", { value: n }))); } catch (e) {}
    } else nameIn.value = "";
  }
  // A file that already exists in one of your allowed folders: the next message says what to change in it.
  function setFile(f) {
    docOn = true; fileT = f; chip.style.display = ""; menu.style.display = "none";
    icon.textContent = "📁"; nameIn.style.display = "none"; fileLbl.style.display = ""; fileLbl.textContent = f.name; note.textContent = "will propose a change";
    ta.placeholder = "What should change in this file?"; ta.focus();
  }
  const menu = el("div", { className: "menu", style: "display:none" },
    el("button", { textContent: "📄  Document: write or change one", onclick: () => setDoc(true) }),
    el("button", { textContent: "📁  File from my folders…", onclick: () => { menu.style.display = "none"; openPicker(setFile); } }),
    el("div", { className: "hint", textContent: "Shortcut: /doc Name: what it should say" }));
  const plus = el("button", { className: "plus", textContent: "+", title: "Add", onclick: () => { menu.style.display = menu.style.display === "none" ? "" : "none"; } });
  ta.addEventListener("focus", () => { menu.style.display = "none"; });
  const send = () => {
    menu.style.display = "none";
    const text = ta.value.trim(); if (!text) return;
    const m = text.match(/^\/doc\s+([^:\n]+?)\s*:\s*([\s\S]+)$/i);
    if (m) { ta.value = ""; sendChat(m[2].trim(), { name: m[1].trim() }); return; }
    if (/^\/doc\b/i.test(text)) { say("Use: /doc Name: what it should say"); return; }
    if (docOn && fileT) { const f = fileT; ta.value = ""; sendChat(text, { name: f.name, path: f.path }); setDoc(false); return; }
    if (docOn) {
      const name = nameIn.value.trim();
      if (!name) { say("Give the document a name first."); nameIn.focus(); return; }
      ta.value = ""; sendChat(text, { name }); setDoc(false); return;
    }
    ta.value = ""; sendChat(text); ta.focus();
  };
  const bar = el("div", { className: "chatin" }, menu, hint, chip, ta, el("div", { className: "crow" }, plus, seg, msel, el("button", { className: "go", textContent: "↑", title: "Send", onclick: send })));
  // Phones/tablets: Enter inserts a newline, the Send button sends. Desktop: Enter sends, Shift+Enter inserts a newline.
  const touch = matchMedia("(pointer: coarse)").matches;
  ta.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey && !touch) { e.preventDefault(); send(); } };
  const grow = () => { ta.style.height = "44px"; ta.style.height = Math.min(ta.scrollHeight, 150) + "px"; };
  ta.oninput = grow;
  bar.querySelector(".go").onclick = () => { send(); grow(); };
  if (!m.isConnected) return;  // another screen was opened while this one was loading
  document.body.append(bar);
  if (state.prefill) { ta.value = state.prefill; state.prefill = ""; ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); }
  const topic = state.chatTopic;
  await loadChat(topic);
  if (state.chatTopic === topic) paintChat();
}

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
load();
