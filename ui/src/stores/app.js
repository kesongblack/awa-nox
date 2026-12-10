import { notify, ask } from "../lib/dialogs";
import { syncTheme } from "../lib/theme";
import { defineStore } from "pinia";
import { computed, ref, watch } from "vue";
import { api } from "../api";
import { setRouting } from "../lib/taskintent";

// App-wide state: topics and tasks, which screen is showing, settings and models.
export const useApp = defineStore("app", () => {
  const topics = ref([]);                // active topics (what Today, Tracker and Chat show)
  const archivedTopics = ref([]);        // archived ones (shown only in the Tracker, under "Archived")
  const trash = ref([]);
  function setTopics(list) { topics.value = list.filter(t => !t.archived); archivedTopics.value = list.filter(t => t.archived); }
  const status = ref([]), priority = ref([]), kind = ref([]);
  // TEMPORARY layout switch (per device): "classic" = the four tabs (Today, Tracker, Chat, Files); "nox" = Nox's chat is the home screen and everything else
  // is in the menu. Kept only while the two are being compared; the one that is not chosen will be removed afterwards.
  const layout = ref(localStorage.getItem("awa.layout") === "nox" ? "nox" : "classic");
  const topTab = () => layout.value === "nox" ? "home" : "today";   // the screen "back" ends on
  function setLayout(v) { layout.value = v === "nox" ? "nox" : "classic"; localStorage.setItem("awa.layout", layout.value); docOpen.value = null; docMode.value = null; editor.value = null; tab.value = topTab(); settingsBack.value = topTab(); }
  const tab = ref(layout.value === "nox" ? "home" : "today");               // home (Nox layout) | today | tracker | chat | files | docs | settings | search
  const searchQ = ref("");               // what was last searched for (kept so "Back" from a result returns to the same results)
  const chatTopic = ref(null);
  const fStatus = ref(""), fPri = ref(""), fKind = ref("");
  const hideDone = ref(localStorage.getItem("awa.hideDone") === "1");   // Tracker: leave finished tasks out of the lists
  watch(hideDone, v => localStorage.setItem("awa.hideDone", v ? "1" : "0"));
  const open = ref({});                  // which topic cards are expanded
  const settings = ref(null);
  const models = ref(null), cloud = ref({ available: false });
  const model = ref(localStorage.getItem("awa.model") || "");
  // document / file screens (opened from a chat card or a task's Doc link)
  const docOpen = ref(null);             // { topic, name } for an AWA document, { path } for a file
  const editor = ref(null);              // { path, back } while the full editor (ONLYOFFICE) is open on a file
  const editOnOpen = ref(false);         // open the next document straight into "Edit text" (used right after a transcript is ready)
  const docMode = ref(null);             // { kind: "review", ... } while reviewing a change from the document screen
  const docBack = ref("chat");
  const settingsBack = ref(layout.value === "nox" ? "home" : "today");
  const settingsPage = ref("");          // "" = the Settings home list; otherwise one category page (see SettingsView PAGES)
  const cloudOn = ref(false);            // the Cloud switch: off = Local (default), on = every send is previewed and approved first
  const claudeStatus = ref(null);
  const locked = ref(false);             // the laptop wants the PIN
  const hasPasskey = ref(false), passkeyReady = ref(false);
  const idleMinutes = ref(15), idleChoices = ref([]);   // auto-lock: minutes without use before the PIN is asked again (0 = never)
  const pinSet = ref(true);              // (true until we know, so the "set a PIN" reminder never flashes)

  // Refresh (or the browser reloading the page) keeps you where you were: the screen, the open topic, document and search.
  // It is remembered for this browser tab only (sessionStorage), so a new tab or a new visit starts at Today.
  const NAV_KEY = "awa.nav";
  try {
    const s = JSON.parse(sessionStorage.getItem(NAV_KEY) || "null");
    if (s) {
      if (["today", "tracker", "chat", "files", "docs", "settings", "search", "home"].includes(s.tab) && (s.tab !== "home" || layout.value === "nox") && (s.tab !== "today" || layout.value === "classic")) tab.value = s.tab;
      chatTopic.value = s.chatTopic || null; docOpen.value = s.docOpen || null; docBack.value = s.docBack || "chat";
      settingsBack.value = s.settingsBack || topTab(); settingsPage.value = s.settingsPage || ""; searchQ.value = s.searchQ || ""; open.value = s.open || {};
    }
  } catch (e) { /* a bad saved value just means starting at Today */ }
  watch([tab, chatTopic, docOpen, docBack, settingsBack, settingsPage, searchQ, open], () => {
    try { sessionStorage.setItem(NAV_KEY, JSON.stringify({ tab: tab.value, chatTopic: chatTopic.value, docOpen: docOpen.value, docBack: docBack.value, settingsBack: settingsBack.value, settingsPage: settingsPage.value, searchQ: searchQ.value, open: open.value })); } catch (e) { /* storage full or blocked: not important */ }
  }, { deep: true });

  async function checkAuth() {
    try { const s = await api("/api/auth/status"); syncTheme(s.theme, s.authed); pinSet.value = s.pin_set; hasPasskey.value = !!s.has_passkey; passkeyReady.value = !!s.passkey_ready; locked.value = s.pin_set && !s.authed; if (s.idle_choices) { idleMinutes.value = s.idle_minutes; idleChoices.value = s.idle_choices; } } catch (e) { /* offline: the next call will show the problem */ }
  }
  async function load() {
    const j = await api("/api/topics");
    setTopics(j.topics); status.value = j.status; priority.value = j.priority; kind.value = j.kind;
    if (!chatTopic.value || !j.topics.some(t => t.name === chatTopic.value)) chatTopic.value = (j.topics[0] || {}).name || null;
    api("/api/nox/routing").then(r => setRouting(r.phrases)).catch(() => {});   // your own routing words, so the app guesses the same way as the laptop
  }

  // Run a change on the topics/tasks and show the topic list the server returns.
  async function runTopics(fn) {
    try { const j = await fn(); setTopics(j.topics); if (j.trash) trash.value = j.trash; } catch (e) { notify(e.message); }
  }

  const lit = computed(() => (tab.value === "editor" || tab.value === "drawio") ? (editor.value && editor.value.back) || "chat" : tab.value === "docs" ? docBack.value || "chat"
    : tab.value === "settings" ? (settingsBack.value === "docs" ? "chat" : settingsBack.value) : tab.value);
  const title = computed(() => ({ home: "Nox", today: "Today", tracker: "Tracker", docs: "Document", chat: layout.value === "nox" ? "Nox" : "Chat", files: "Files", editor: "Editor", drawio: "Drawing", settings: "Settings", search: "Search", venting: "Private" })[tab.value]);

  function setTab(t) { tab.value = t; }
  function goTab(t) { docOpen.value = null; docMode.value = null; tab.value = t; }
  // openSettings("nox") opens straight on a category page (deep link); with no page it opens the Settings home list.
  function openSettings(page) { settingsBack.value = tab.value === "settings" ? settingsBack.value || "tracker" : tab.value; settingsPage.value = typeof page === "string" ? page : ""; tab.value = "settings"; }
  function leaveSettings() { tab.value = settingsBack.value === "docs" ? "chat" : settingsBack.value || topTab(); }
  function openDocFromTask(topic, name, back) { docBack.value = back || "tracker"; docOpen.value = { topic, name: String(name).replace(/\.md$/i, "") }; docMode.value = null; tab.value = "docs"; }
  function openDocFromChat(topic, name) { docBack.value = "chat"; docOpen.value = { topic, name }; docMode.value = null; tab.value = "docs"; }
  // A meeting's Word copy or recording opens as the meeting itself (player, timestamps, speakers), the same screen as everywhere else.
  async function meetingOf(path) {
    try { return (await api("/api/file/meeting?path=" + encodeURIComponent(path))).doc; } catch (e) { return null; }
  }
  async function openFile(path, back) {
    const m = await meetingOf(path);
    if (m) return openDocFromTask(m.topic, m.name, back || "chat");
    docBack.value = back || "chat"; docOpen.value = { path }; docMode.value = null; tab.value = "docs";
  }
  // Tapping a recording: a meeting's recording opens the meeting; any other recording is left to the caller (it downloads).
  async function openRecording(path, back, otherwise) {
    const m = await meetingOf(path);
    if (m) openDocFromTask(m.topic, m.name, back); else otherwise();
  }
  function openEditor(path, back) { editor.value = { path, back: back || "chat" }; tab.value = /\.drawio$/i.test(path) ? "drawio" : "editor"; }
  function leaveEditor() { const b = editor.value ? editor.value.back : "chat"; editor.value = null; tab.value = b; }
  // The phone's Back button: one step back inside the app (see lib/backnav.js). Returns false at the top level (Today).
  const trail = [];                       // the main screens visited before this one
  let goingBack = false;
  watch(tab, (n, o) => {
    if (goingBack || !o || o === n || !["home", "today", "tracker", "chat", "files", "search"].includes(o)) return;
    trail.push(o); if (trail.length > 12) trail.shift();
  });
  function navBack() {
    if (locked.value) return false;
    const t = tab.value;
    if (t === "docs") {
      if (docMode.value) { const fc = docMode.value.fromChat; docMode.value = null; if (fc) { docOpen.value = null; tab.value = "chat"; } return true; }
      leaveDoc(); return true;
    }
    if (t === "settings") { if (settingsPage.value) settingsPage.value = ""; else leaveSettings(); return true; }
    if (t === "editor" || t === "drawio") { leaveEditor(); return true; }
    goingBack = true;
    try {
      while (trail.length) { const p = trail.pop(); if (p !== t) { tab.value = p; return true; } }
      if (t !== topTab()) { tab.value = topTab(); return true; }
    } finally { Promise.resolve().then(() => { goingBack = false; }); }
    return false;
  }
  function leaveDoc() { docOpen.value = null; docMode.value = null; tab.value = docBack.value || "chat"; }

  async function ensureModels() {
    if (!models.value) {
      try { const j = await api("/api/models"); models.value = j.models; cloud.value = j.cloud; }
      catch (e) { models.value = []; cloud.value = { available: false }; }
    }
    if (!model.value || !models.value.some(x => x.id === model.value)) model.value = (models.value[0] || {}).id || "";
  }
  // The Cloud switch and the Claude models in the model list share these.
  async function turnCloud(on) {
    if (!on) { cloudOn.value = false; return ""; }
    const st = await checkClaude();
    if (!st.installed) return "Claude Code isn't installed in Ubuntu, so the cloud route isn't available.";
    if (!st.logged_in) return "Claude isn't signed in in Ubuntu. Run `claude auth login` in an Ubuntu terminal first.";
    cloudOn.value = true;
    return "Cloud is on. Before anything is sent you'll see exactly what would leave, and approve it.";
  }
  async function pickClaude(id) {
    const msg = await turnCloud(true);
    if (cloudOn.value) {
      try { await api("/api/settings/set", { claude_model: id }); await loadSettings(); } catch (e) { return e.message; }
    }
    return msg;
  }
  function pickModel(id) { model.value = id; localStorage.setItem("awa.model", id); }

  async function loadSettings() { settings.value = await api("/api/settings"); return settings.value; }
  async function checkClaude() {
    try { claudeStatus.value = await api("/api/claude/status"); } catch (e) { claudeStatus.value = { installed: false, logged_in: false }; }
    return claudeStatus.value;
  }
  // Speech: is Whisper ready, which voice is chosen. Refreshed whenever the composer or Settings needs it.
  const voice = ref(null);
  const voiceMode = ref(localStorage.getItem("awa.voiceMode") === "1");   // talk and listen: voice messages send themselves and replies are read aloud
  async function loadVoice() {
    try { voice.value = await api("/api/stt/status"); } catch (e) { voice.value = { available: false, tts: false }; }
    return voice.value;
  }
  function setVoiceMode(on) { voiceMode.value = on; localStorage.setItem("awa.voiceMode", on ? "1" : "0"); }
  // Change a topic's label (local-only <-> cloud-allowed). Making it cloud-allowed asks first.
  async function setTopicLabel(name, label) {
    if (label === "cloud-allowed" && !await ask("Mark “" + name + "” as cloud-allowed?\n\nIt only allows sending from this topic to the cloud. Nothing is ever sent without a preview that you approve each time.")) return;
    try { setTopics((await api("/api/topic/label", { name, label })).topics); } catch (e) { notify(e.message); }
  }

  return { topics, archivedTopics, trash, setTopics, status, priority, kind, tab, chatTopic, fStatus, fPri, fKind, hideDone, open, settings, models, cloud, model, layout, setLayout, docOpen, docMode, docBack, settingsBack, settingsPage, cloudOn, turnCloud, pickClaude, claudeStatus, checkClaude, setTopicLabel, voice, voiceMode, loadVoice, setVoiceMode, locked, pinSet, checkAuth, idleMinutes, idleChoices, hasPasskey, passkeyReady, searchQ,
    navBack, editor, openEditor, leaveEditor, editOnOpen, lit, title, load, runTopics, setTab, goTab, openSettings, leaveSettings, openDocFromTask, openDocFromChat, openFile, openRecording, leaveDoc,
    ensureModels, pickModel, loadSettings };
});
