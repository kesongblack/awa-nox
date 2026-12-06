<script setup>
import { onMounted, ref } from "vue";
import { api } from "../api";
import { useChat } from "../stores/chat";
import { useUi } from "../stores/ui";

// The approval step for the one thing that leaves the laptop: asking Claude Code about a repository.
const chat = useChat();
const ui = useUi();
const dlg = ref(null);
const repo = ui.claude.repo;
const question = ref(repo.question);
const st = ref(null);

onMounted(async () => {
  dlg.value.showModal();
  try { st.value = await api("/api/claude/status"); } catch (e) { st.value = { installed: false, logged_in: false }; }
});
const close = () => { ui.claude = null; };
function send() {
  if (!question.value.trim()) return;
  chat.askClaudeCode(repo, question.value.trim());
  close();
}
</script>

<template>
  <dialog ref="dlg" class="hist" @close="close" @cancel="close">
    <b>Ask Claude Code about “{{ repo.name }}”?</b>
    <div class="meta" style="margin:8px 0">Claude Code runs on your laptop in that folder, using your own Claude account. <b>It sends your question, and whatever files it decides to read, to Anthropic.</b> It can only read: it can't change files, run commands or browse, and common secret files (.env, keys, credentials) are blocked. Each use is recorded in a log on the laptop.</div>

    <label class="lbl" style="margin-top:6px">Question to send (add the error message or details if it helps)</label>
    <textarea v-model="question" rows="4" style="width:100%"></textarea>

    <div v-if="st && !st.installed" class="err">Claude Code isn't installed in Ubuntu.</div>
    <div v-else-if="st && !st.logged_in" class="err">Claude Code isn't signed in in Ubuntu. Open an Ubuntu terminal, run <code>claude</code>, sign in, then try again.</div>

    <button class="pri w-full mt-2 mb-1.5" :disabled="!st || !st.installed || !st.logged_in || !question.trim()" @click="send">Yes, send to Claude Code</button>
    <button class="ghost w-full" @click="dlg.close()">No, keep it local</button>
  </dialog>
</template>
