import { notify, ask } from "../lib/dialogs";
import { defineStore } from "pinia";
import { computed, ref, watch } from "vue";
import { api, runJob } from "../api";
import { speak, stopSpeaking } from "../lib/tts";
import { useApp } from "./app";
import { useUi } from "./ui";

// Chats live in memory and are loaded from the server once per conversation. Sending never blocks: messages are
// queued per conversation and sent one at a time, so replies stay in order, you can keep typing, and switching
// screens does not lose a pending reply. Each topic has several conversations: "general" plus one per sub-task
// or any you start yourself.
export const useChat = defineStore("chat", () => {
  const app = useApp();
  const ui = useUi();
  const chats = ref({}), queue = ref({}), busy = ref({}), convs = ref({});
  let savedConv = {};
  try { savedConv = JSON.parse(sessionStorage.getItem("awa.conv") || "{}") || {}; } catch (e) { /* start fresh */ }
  const conv = ref(savedConv);            // which conversation is open in each topic (kept across a refresh, like the screen)
  watch(conv, v => { try { sessionStorage.setItem("awa.conv", JSON.stringify(v)); } catch (e) { /* not important */ } }, { deep: true });

  const curConv = topic => conv.value[topic] || "general";
  const ckey = (topic, c) => topic + "|" + (c || curConv(topic));
  const current = computed(() => (app.chatTopic ? chats.value[ckey(app.chatTopic)] : null) || []);
  const currentConvs = computed(() => convs.value[app.chatTopic] || [{ id: "general", title: "General" }]);
  const currentTitle = computed(() => (currentConvs.value.find(c => c.id === curConv(app.chatTopic)) || currentConvs.value[0]).title);

  async function loadConvs(topic) {
    try { convs.value[topic] = (await api("/api/convs?topic=" + encodeURIComponent(topic))).convs; }
    catch (e) { convs.value[topic] = convs.value[topic] || [{ id: "general", title: "General" }]; }
    if (!convs.value[topic].some(c => c.id === curConv(topic))) conv.value[topic] = "general";
    return convs.value[topic];
  }

  const mapMsgs = ms => ms.map(x =>
    x.doc ? { role: x.role, content: x.content, kind: "doc", state: "saved", name: x.doc.name, label: x.doc.label }
    : x.file ? { role: x.role, content: x.content, kind: "doc", state: "saved", name: x.file.name, path: x.file.path }
    : { role: x.role, content: x.content, repo: x.repo, via: x.via });
  const fetchMsgs = async (topic, c) => mapMsgs((await api("/api/chat/" + encodeURIComponent(topic) + "?conv=" + encodeURIComponent(c || curConv(topic)))).messages);

  async function loadChat(topic, c) {
    const key = ckey(topic, c);
    if (chats.value[key]) return;
    try { chats.value[key] = await fetchMsgs(topic, c); } catch (e) { chats.value[key] = []; }
    resumePending(topic, c || curConv(topic), key);
  }

  // After a refresh: a reply that is still being written on the laptop shows as "waiting" again, and appears when it is done.
  async function resumePending(topic, c, key) {
    let jobs = [];
    try { jobs = (await api("/api/chat/pending?topic=" + encodeURIComponent(topic) + "&conv=" + encodeURIComponent(c))).jobs; } catch (e) { return; }
    for (const cid of jobs) {
      const list = chats.value[key];
      if (!list) return;
      list.push({ role: "assistant", content: "", pending: true });
      const slot = list[list.length - 1];
      (async () => {
        for (let i = 0; i < 600; i++) {
          await new Promise(r => setTimeout(r, 1500));
          let j; try { j = await api("/api/chatjob/" + cid); } catch (e) { continue; }
          if (j.status === "done" || j.status === "error") break;
        }
        try { const fresh = await fetchMsgs(topic, c); const cur = chats.value[key]; if (cur) { cur.splice(cur.indexOf(slot) >= 0 ? cur.indexOf(slot) : cur.length, 1); cur.splice(0, cur.length, ...fresh); } }
        catch (e) { slot.pending = false; slot.content = "The reply is ready: reopen the chat to see it."; }
      })();
    }
  }

  async function pump(key) {
    if (busy.value[key]) return;
    busy.value[key] = true;
    while (queue.value[key] && queue.value[key].length) {
      const job = queue.value[key].shift();
      const [topic] = key.split("|");
      const slot = job.slot;
      // With Cloud on, the request was previewed and approved already: the server re-checks the labels and the previewed text.
      const cloudRun = job.cloud ? () => runJob("/api/cloud/send", { action: job.cloud.action, hash: job.cloud.hash, approved: true }) : null;
      if (cloudRun && job.doc && !job.doc.ask) {
        try { slot.result = await cloudRun(); slot.state = "review"; } catch (e) { slot.content = e.message; slot.state = "error"; }
      } else if (job.doc && job.doc.vision) {   // "describe this picture": the local vision model (never the cloud)
        try { slot.content = await runJob("/api/image/ask", { topic, conv: job.conv, path: job.doc.path, question: job.text }); }
        catch (e) { slot.content = e.message; slot.error = true; }
      } else if (cloudRun) {
        try { slot.content = await cloudRun(); } catch (e) { slot.content = e.message; slot.error = true; }
      } else if (job.doc && job.doc.ask) {   // a question about a file: answered in the chat, nothing is changed
        try {
          slot.content = job.doc.repo
            ? await runJob("/api/repo/ask", { topic, conv: job.conv, path: job.doc.path, question: job.text, model: job.model || app.model })
            : job.doc.path
            ? await runJob("/api/file/ask", { topic, conv: job.conv, path: job.doc.path, pages: job.doc.pages || "", question: job.text, model: job.model || app.model })
            : await runJob("/api/doc/ask", { topic, conv: job.conv, name: job.doc.name, question: job.text, model: job.model || app.model });
        } catch (e) { slot.content = e.message; slot.error = true; }
      } else if (job.doc) {
        try {
          slot.result = job.doc.path
            ? await runJob("/api/file/propose", { topic, path: job.doc.path, instruction: job.text, model: job.model || app.model })
            : await runJob("/api/doc/propose", { topic, name: job.doc.name, instruction: job.text, model: job.model || app.model });
          slot.state = "review";
        } catch (e) { slot.content = e.message; slot.state = "error"; }
      } else {
        try { slot.content = await runJob("/api/chat", { topic, conv: job.conv, text: job.text, model: job.model || app.model }); }
        catch (e) { slot.content = e.message; slot.error = true; }
      }
      slot.pending = false;
      if (job.speak && !slot.error && typeof slot.content === "string" && slot.content) readAloud(slot.content);
    }
    busy.value[key] = false;
  }

  // What the cloud gate is asked about: the same request, described for the server.
  function buildAction(topic, c, text, doc) {
    const base = { topic, conv: c, model: app.model };
    if (!doc) return { type: "chat", text, ...base };
    if (doc.repo) return { type: "ask_repo", path: doc.path, question: text, ...base };
    if (doc.ask) return doc.path ? { type: "ask_file", path: doc.path, pages: doc.pages || "", question: text, ...base } : { type: "ask_doc", name: doc.name, question: text, ...base };
    return doc.path ? { type: "propose_file", path: doc.path, instruction: text, ...base } : { type: "propose_doc", name: doc.name, instruction: text, ...base };
  }

  // doc: undefined for a normal message, or { name, path? } for a document / file request.
  // Resolves false if you decline the cloud preview (nothing is sent or added to the chat in that case).
  async function sendChat(text, doc, opts) {
    const topic = app.chatTopic, c = curConv(topic), key = ckey(topic, c);
    let cloudInfo = null;
    if (app.cloudOn && !(doc && doc.vision)) {
      const action = buildAction(topic, c, text, doc);
      let pv;
      try { pv = await api("/api/cloud/preview", { action }); } catch (e) { notify(e.message); return false; }
      if (!(await ui.askCloud(pv))) return false;
      cloudInfo = { action, hash: pv.hash };
    }
    if (!chats.value[key]) chats.value[key] = [];
    const list = chats.value[key];  // the reactive array: entries pushed here are tracked
    list.push({ role: "user", content: doc ? (doc.repo ? "🗂 " : doc.vision ? "🖼 " : doc.path ? "📁 " : "📄 ") + doc.name + ": " + text : text });
    // (a question about a document or file is answered in the chat; only a change request becomes a review card)
    const via = cloudInfo ? { via: "cloud" } : {};
    list.push(doc && !doc.ask ? { role: "assistant", content: "", pending: true, kind: "doc", name: doc.name, path: doc.path, instruction: text, conv: c, ...via }
                              : { role: "assistant", content: "", pending: true, ...via, ...(doc && doc.repo ? { repo: { name: doc.name, path: doc.path, question: text } } : {}) });
    const slot = list[list.length - 1];
    if (!queue.value[key]) queue.value[key] = [];
    queue.value[key].push({ text, slot, model: app.model, doc, conv: c, cloud: cloudInfo, speak: !!(opts && opts.speak) });
    pump(key);
    // the first message in a new chat names it
    const meta = (convs.value[topic] || []).find(x => x.id === c);
    if (meta && meta.title === "New chat") { meta.title = text.slice(0, 40); api("/api/conv/rename", { topic, conv: c, title: meta.title }).catch(() => {}); }
    return true;
  }

  // The one cloud route: send a repository question to Claude Code. Only called after the approval dialog.
  function askClaudeCode(repo, question) {
    const topic = app.chatTopic, c = curConv(topic), key = ckey(topic, c);
    if (!chats.value[key]) chats.value[key] = [];
    const list = chats.value[key];
    list.push({ role: "user", content: "🗂 " + repo.name + ": ☁ (sent to Claude Code) " + question });
    list.push({ role: "assistant", content: "", pending: true, via: "claude-code" });
    const slot = list[list.length - 1];
    runJob("/api/repo/claude", { topic, conv: c, path: repo.path, question, approved: true })
      .then(r => { slot.content = r; }, e => { slot.content = e.message; slot.error = true; })
      .finally(() => { slot.pending = false; });
  }

  // Keep an assistant reply as a document (asks before replacing one with the same name). The chat gets a "Saved" card.
  async function saveReplyAsDoc(name, body) {
    const topic = app.chatTopic, c = curConv(topic);
    const docs = (await api("/api/docs?topic=" + encodeURIComponent(topic))).docs;
    const clean = name.trim();
    if (docs.some(d => d.name.toLowerCase() === clean.toLowerCase()) &&
        !await ask("A document called “" + clean + "” already exists. Replace it? Its previous text is kept as an earlier version.")) return false;
    const d = await api("/api/doc/save", { topic, name: clean, label: "local-only", body, chat_instruction: "Save the reply above as a document", conv: c });
    const list = chats.value[ckey(topic, c)];
    list.push({ role: "user", content: "📄 " + d.name + ": Save the reply above as a document" });
    list.push({ role: "assistant", content: "Saved “" + d.name + "” (" + d.label + ").", kind: "doc", state: "saved", name: d.name });
    return true;
  }

  // "/diagram Name: description": the local model describes the diagram, the laptop lays it out and writes a draw.io file, and it appears as a card.
  async function makeDiagram(name, description) {
    const topic = app.chatTopic, c = curConv(topic), key = ckey(topic, c);
    if (!chats.value[key]) chats.value[key] = [];
    const list = chats.value[key];
    list.push({ role: "user", content: "🧩 " + name + ": " + description });
    list.push({ role: "assistant", content: "", pending: true });
    const slot = list[list.length - 1];
    try {
      await app.ensureModels();
      const r = await runJob("/api/diagram/make", { topic, conv: c, name, description, model: app.model });
      Object.assign(slot, { pending: false, kind: "doc", state: "saved", name: r.name, path: r.path, content: r.summary });
    } catch (e) { slot.pending = false; slot.content = e.message; slot.error = true; }
  }

  // A finished meeting transcription: the server already saved the document, the 🎙 row and the chat note; mirror them here.
  function addMeetingNote(topic, c, title, name, seconds) {
    const key = ckey(topic, c);
    if (!chats.value[key]) return;   // not loaded yet: it will be read from the server when opened
    chats.value[key].push({ role: "user", content: "🎙 Meeting recording: " + title });
    chats.value[key].push({ role: "assistant", content: "Transcribed “" + name + "” (" + seconds + ").", kind: "doc", state: "saved", name, label: "local-only" });
  }

  // Reading replies aloud (local voice). `speaking` is the index-free text being read, so a button can show "stop".
  const speaking = ref("");
  async function readAloud(text) {
    if (speaking.value === text) { stopSpeaking(); speaking.value = ""; return; }
    speaking.value = text;
    try {
      const v = app.voice || (await app.loadVoice());
      await speak(text, { voice: v.voice, speed: v.speed });
    } catch (e) { notify(e.message); }
    if (speaking.value === text) speaking.value = "";
  }

  async function newChat(topic) {
    const j = await api("/api/conv/new", { topic, title: "New chat" });
    conv.value[topic] = j.conv.id; delete convs.value[topic];
    await loadConvs(topic); await loadChat(topic);
  }
  // A sub-task gets its own conversation (created on first use, reopened afterwards) that only sees that sub-task.
  async function chatAbout(tp, t) {
    try {
      const j = await api("/api/conv/new", { topic: tp.name, title: t.title, task_id: t.id });
      app.chatTopic = tp.name; conv.value[tp.name] = j.conv.id; delete convs.value[tp.name];
      app.goTab("chat");
    } catch (e) { notify(e.message); }
  }
  function switchConv(topic, id) { conv.value[topic] = id; loadChat(topic); }
  function forget(topic, id) { delete chats.value[ckey(topic, id)]; if (curConv(topic) === id) conv.value[topic] = "general"; }

  return { chats, conv, convs, current, currentConvs, currentTitle, curConv, ckey, loadConvs, loadChat, sendChat, saveReplyAsDoc, makeDiagram, askClaudeCode, addMeetingNote, speaking, readAloud, newChat, chatAbout, switchConv, forget };
});
