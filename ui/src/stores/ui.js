import { defineStore } from "pinia";
import { ref } from "vue";
import { useApp } from "./app";

// Which pop-up is showing. The save dialog is promise-based: `askSave(...)` resolves when the user answers.
export const useUi = defineStore("ui", () => {
  const save = ref(null);        // { x, needMode, resolve }
  const picker = ref(null);      // { onPick }
  const history = ref(null);     // { topic }
  const google = ref(false);     // the Google Drive / Docs / Sheets / Calendar dialog
  const github = ref(null);      // { onPick } while the "get a repository from GitHub" dialog is open
  const jobEdit = ref(null);     // { job } while the scheduled-job form is open (job: null = a new one)
  const meeting = ref(false);    // meeting recording / upload dialog
  const claude = ref(null);      // { repo } approval dialog for sending a repository question to Claude Code
  const chatIntent = ref(null);    // picked in Nox's + menu: what the topic's message box should open with (upload | doc | repo | slash)
  const noxHistory = ref(false);  // Nox-first menu "History": the Nox screen opens on its list of saved conversations
  const cloudPreview = ref(null); // { pv, resolve }: the cloud gate's preview-and-approve dialog

  // Shows exactly what would leave; resolves true only if the user approves it. While "send without asking" is running (a time limit, off by default)
  // it is approved straight away, except when it is blocked or the text looks like it holds a password or key.
  async function askCloud(pv) {
    if (!pv.blocked && !pv.warnings.length) {
      const app = useApp();
      try { if ((await app.loadSettings()).cloud_auto_left > 0) return true; } catch (e) { /* can't tell: ask */ }
    }
    return new Promise(resolve => { cloudPreview.value = { pv, resolve }; });
  }
  function answerCloud(ok) { const c = cloudPreview.value; cloudPreview.value = null; if (c) c.resolve(!!ok); }

  function askSave(x, needMode) {
    return new Promise(resolve => { save.value = { x, needMode, resolve }; });
  }
  function answerSave(v) { const s = save.value; save.value = null; if (s) s.resolve(v); }
  function openPicker(onPick, mode) { picker.value = { onPick, mode: mode || "file" }; }   // mode "dir": choose a folder
  function openHistory(topic) { history.value = { topic }; }
  function openGitHub(onPick) { github.value = { onPick }; }

  return { chatIntent, noxHistory, save, picker, history, github, google, openGitHub, jobEdit, meeting, claude, cloudPreview, askCloud, answerCloud, askSave, answerSave, openPicker, openHistory };
});
