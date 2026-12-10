<script setup>
import { onBeforeUnmount, onMounted, ref } from "vue";
import { useApp } from "./stores/app";
import TodayView from "./views/TodayView.vue";
import TrackerView from "./views/TrackerView.vue";
import ChatView from "./views/ChatView.vue";
import DocScreen from "./views/DocScreen.vue";
import SettingsView from "./views/SettingsView.vue";
import SaveDialog from "./components/SaveDialog.vue";
import PickerDialog from "./components/PickerDialog.vue";
import DrawioView from "./views/DrawioView.vue";
import EditorView from "./views/EditorView.vue";
import FilesView from "./views/FilesView.vue";
import DialogHost from "./components/DialogHost.vue";
import GitHubDialog from "./components/GitHubDialog.vue";
import GoogleDialog from "./components/GoogleDialog.vue";
import HistoryDialog from "./components/HistoryDialog.vue";
import MeetingDialog from "./components/MeetingDialog.vue";
import JobDialog from "./components/JobDialog.vue";
import LockScreen from "./components/LockScreen.vue";
import SearchView from "./views/SearchView.vue";
import VentingView from "./views/VentingView.vue";
import AllView from "./views/AllView.vue";
import RememberDialog from "./components/RememberDialog.vue";
import { remember } from "./lib/remember";
import ClaudeCodeDialog from "./components/ClaudeCodeDialog.vue";
import CloudPreviewDialog from "./components/CloudPreviewDialog.vue";
import QuickNox from "./components/QuickNox.vue";
import VesperPeek from "./components/VesperPeek.vue";
import { useMeet } from "./stores/meet";
import { useWorkspaces } from "./stores/workspace";
import { askText, notify } from "./lib/dialogs";
import { useUi } from "./stores/ui";
import { installBack, onHint, registerBack } from "./lib/backnav";
import { toast } from "./lib/dialogs";

const app = useApp();
const ui = useUi();
const meet = useMeet();
const wsx = useWorkspaces();
const wsOpen = ref(false);
const addWorkspace = async () => {
  wsOpen.value = false;
  const name = await askText("Name of the new workspace", "", { ok: "Create", title: "New workspace" });
  if (!name || !name.trim()) return;
  try { const j = await wsx.create(name.trim()); const w = j.workspaces.find(x => x.name.toLowerCase() === name.trim().toLowerCase()); if (w) wsx.switchTo(w.id); }
  catch (e) { notify(e.message); }
};
const menuOpen = ref(false);          // the burger menu (Nox-first layout)
const go = t => { menuOpen.value = false; app.goTab(t); };
const goHistory = () => { menuOpen.value = false; ui.noxHistory = true; app.goTab("home"); };   // saved Nox conversations, on the Nox screen
const goSettings = () => { menuOpen.value = false; app.openSettings(); };
const lockNow = async () => {   // sign this device out: the lock screen asks for the PIN again
  await fetch("/api/auth/logout", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => {});
  if (meet.busy()) { app.locked = true; return; }   // a recording or transcription is running: lock the screen WITHOUT reloading, so it keeps going
  location.reload();
};
const reload = () => location.reload();   // always loads the newest version of the app from the laptop

// Coming back to the app (a phone resumes a paused page): refresh the task list.
const onVisible = async () => {
  if (document.visibilityState !== "visible") return;
  await app.checkAuth();            // coming back after a while: if the auto-lock time has passed, the PIN screen shows at once
  if (!app.locked && (app.tab === "tracker" || app.tab === "today")) app.load().catch(() => {});
};
let lockTimer = null;
const onLocked = () => { app.locked = true; };
// Back closes the open pop-up first (the same ones the X or Cancel would close).
const unBack = registerBack(5, () => {
  if (menuOpen.value) { menuOpen.value = false; return true; }
  if (ui.save) { ui.answerSave(null); return true; }
  if (ui.cloudPreview) { ui.answerCloud(false); return true; }
  for (const k of ["picker", "github", "history", "jobEdit", "claude"]) if (ui[k]) { ui[k] = null; return true; }
  if (ui.meeting) { ui.meeting = false; return true; }
  return false;
});
onMounted(async () => {
  onHint(toast);
  installBack(() => app.navBack());
  window.addEventListener("awa-locked", onLocked);
  await app.checkAuth();
  if (!app.locked) {
    await wsx.load().catch(e => console.error(e));     // which workspace this device works in (the header is already set on every request)
    app.load().catch(e => console.error(e));
    if (wsx.migration && !wsx.migration.seen) { notify(wsx.migration.message, { title: "Nox now has workspaces" }); wsx.seen().catch(() => {}); }
  }
  document.addEventListener("visibilitychange", onVisible);
  lockTimer = setInterval(() => { if (app.pinSet && !app.locked) app.checkAuth(); }, 60000);   // a page left open locks itself at the auto-lock time
});
onBeforeUnmount(() => { unBack(); clearInterval(lockTimer); document.removeEventListener("visibilitychange", onVisible); window.removeEventListener("awa-locked", onLocked); });
</script>

<template>
  <LockScreen v-if="app.locked" />
  <header v-else>
    <h1>
      <!-- Nox-first: away from the home screen, the title is the way back to Nox -->
      <button v-if="app.layout === 'nox' && app.tab !== 'home'" class="homebtn" aria-label="Back to Nox" @click="app.goTab('home')"><span aria-hidden="true">‹ </span>{{ app.title }}</button>
      <template v-else>{{ app.title }}</template>
    </h1>
    <span v-if="app.tab === 'venting'" class="flex-1"></span>
    <button v-if="wsx.current && app.tab !== 'venting'" class="wschip" :title="'Workspace: ' + (wsx.all ? 'All' : wsx.current.name)" :aria-label="'Workspace: ' + (wsx.all ? 'All' : wsx.current.name) + '. Tap to switch.'" :aria-expanded="wsOpen" @click="wsOpen = !wsOpen">
      <span class="wsdot" :style="{ background: wsx.all ? '#888' : wsx.current.color }"></span>{{ wsx.all ? "All" : wsx.current.name }} <span aria-hidden="true">▾</span>
    </button>
    <button class="hbtn" title="Refresh" aria-label="Refresh the app" @click="reload">
      <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/></svg>
    </button>
    <template v-if="app.layout === 'classic'">
    <button class="hbtn" title="Search" aria-label="Search everything" @click="app.goTab('search')">
      <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/></svg>
    </button>
    <button class="hbtn" title="Settings" aria-label="Settings" @click="app.openSettings()">
      <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
    </button>
    <button v-if="app.pinSet" class="hbtn" title="Lock the app" aria-label="Lock the app" @click="lockNow">
      <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>
    </button>
    </template>
    <button v-else class="hbtn" title="Menu" aria-label="Menu" :aria-expanded="menuOpen" @click="menuOpen = !menuOpen">
      <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><line x1="4" y1="7" x2="20" y2="7"/><line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="17" x2="20" y2="17"/></svg>
    </button>
  </header>

  <template v-if="!app.locked && wsOpen">
    <div class="menudim" @click="wsOpen = false"></div>
    <div class="appmenu wsmenu" role="menu">
      <button v-for="w in wsx.list" :key="w.id" role="menuitemradio" :aria-checked="!wsx.all && w.id === wsx.active" @click="wsOpen = false; wsx.switchTo(w.id)">
        <span class="wsdot" :style="{ background: w.color }"></span>{{ w.name }}<span v-if="!wsx.all && w.id === wsx.active"> ✓</span>
      </button>
      <button v-if="wsx.several" role="menuitemradio" :aria-checked="wsx.all" @click="wsOpen = false; wsx.showAll()"><span class="wsdot" style="background:#888"></span>All (read-only)<span v-if="wsx.all"> ✓</span></button>
      <hr />
      <button role="menuitem" @click="addWorkspace">+ New workspace</button>
    </div>
  </template>

  <template v-if="!app.locked && app.layout === 'nox' && menuOpen">
    <div class="menudim" @click="menuOpen = false"></div>
    <div class="appmenu" role="menu">
      <button role="menuitem" @click="go('tracker')">Tracker</button>
      <button role="menuitem" @click="goHistory">History</button>
      <button role="menuitem" @click="go('files')">Files</button>
      <hr />
      <button role="menuitem" @click="goSettings">Settings</button>
      <button v-if="app.pinSet" role="menuitem" @click="menuOpen = false; lockNow()">Lock</button>
    </div>
  </template>

  <main v-if="!app.locked" :class="{ chatpage: app.tab === 'chat' && !wsx.all, noxchat: app.tab === 'chat' && !wsx.all && app.layout === 'nox' }">
    <AllView v-if="wsx.all && ['home', 'today', 'tracker', 'chat', 'files', 'docs'].includes(app.tab)" />
    <QuickNox v-else-if="app.tab === 'home'" home />
    <SearchView v-else-if="app.tab === 'search'" />
    <VentingView v-else-if="app.tab === 'venting'" />
    <TodayView v-else-if="app.tab === 'today'" />
    <TrackerView v-else-if="app.tab === 'tracker'" />
    <ChatView v-else-if="app.tab === 'chat'" />
    <FilesView v-else-if="app.tab === 'files'" />
    <EditorView v-else-if="app.tab === 'editor' && app.editor" :key="app.editor.path" />
    <DrawioView v-else-if="app.tab === 'drawio' && app.editor" :key="app.editor.path" />
    <DocScreen v-else-if="app.tab === 'docs'" />
    <SettingsView v-else-if="app.tab === 'settings'" />
  </main>

  <nav v-if="!app.locked && app.layout === 'classic'">
    <button :class="{ on: app.lit === 'today' }" @click="app.goTab('today')">Today</button>
    <button :class="{ on: app.lit === 'tracker' }" @click="app.goTab('tracker')">Tracker</button>
    <button :class="{ on: app.lit === 'chat' }" @click="app.goTab('chat')">Chat</button>
    <button :class="{ on: app.lit === 'files' }" @click="app.goTab('files')">Files</button>
  </nav>

  <QuickNox v-if="!app.locked && app.layout === 'classic' && !wsx.all" />
  <VesperPeek v-if="!app.locked && app.layout === 'nox' && app.tab === 'home' && !wsx.all" />

  <template v-if="!app.locked">   <!-- nothing from the app shows over the lock screen (a recording keeps going in the background) -->
  <SaveDialog v-if="ui.save" />
  <PickerDialog v-if="ui.picker" />
  <GitHubDialog v-if="ui.github" />
  <GoogleDialog v-if="ui.google" />
  <RememberDialog v-if="remember.open" />
  <DialogHost />
  <HistoryDialog v-if="ui.history" />
  <MeetingDialog v-if="ui.meeting" />
  <JobDialog v-if="ui.jobEdit" />
  <ClaudeCodeDialog v-if="ui.claude" />
  <CloudPreviewDialog v-if="ui.cloudPreview" />
  </template>
</template>
