<script setup>
import { notify } from "../lib/dialogs";
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useApp } from "../stores/app";
import { useChat } from "../stores/chat";
import { useUi } from "../stores/ui";
import Composer from "../components/Composer.vue";
import DocCard from "../components/DocCard.vue";
import TopicScope from "../components/TopicScope.vue";

const app = useApp();
const chat = useChat();
const ui = useUi();

// Load the conversations of the chosen topic, then the open conversation.
watch(() => [app.chatTopic, chat.conv[app.chatTopic]], async () => {
  const topic = app.chatTopic;
  if (!topic) return;
  await chat.loadConvs(topic);
  await chat.loadChat(topic);
}, { immediate: true });

// Keep the newest message in view.
// Open at the newest message, and STAY there while the page finishes loading (pictures, cards and the conversation list settle after the first
// scroll). Staying pinned stops as soon as you scroll yourself.
let pinUntil = 0, userMoved = false, ro = null;
const atEnd = () => Math.max(document.body.scrollHeight, document.documentElement.scrollHeight);
const goEnd = () => window.scrollTo(0, atEnd());
function toBottom() {
  pinUntil = Date.now() + 4000; userMoved = false;
  nextTick(goEnd); setTimeout(goEnd, 150); setTimeout(goEnd, 600);
}
const mine = () => { userMoved = true; };
onMounted(() => {
  ro = new ResizeObserver(() => { if (!userMoved && Date.now() < pinUntil) goEnd(); });
  ro.observe(document.body);
  window.addEventListener("wheel", mine, { passive: true });
  window.addEventListener("touchmove", mine, { passive: true });
});
onBeforeUnmount(() => { if (ro) ro.disconnect(); window.removeEventListener("wheel", mine); window.removeEventListener("touchmove", mine); });
watch(() => [app.chatTopic, chat.conv[app.chatTopic], chat.current.length, chat.current.filter(m => m.pending).length, chat.current[chat.current.length - 1]?.state],
  toBottom, { immediate: true, flush: "post" });

// "Save as document" under an assistant reply: a small inline form with a suggested name.
const saving = ref(-1), saveName = ref(""), saveBusy = ref(false);
function suggestName(text) {
  const first = (text.split("\n").find(l => l.replace(/[#*\-\s>]/g, "")) || "Reply").replace(/^\s*(?:\d+[.)]|[-*•])\s*/, "").replace(/[#*_`>\-]/g, " ").replace(/\s+/g, " ").trim();
  const words = first.split(" ").slice(0, 6).join(" ").replace(/[.:,;!?]+$/, "");
  return words.length > 40 ? words.slice(0, 40).trim() : words;
}
function startSave(i, x) { saving.value = i; saveName.value = suggestName(x.content); }
async function doSave(x) {
  if (!saveName.value.trim()) return;
  saveBusy.value = true;
  try { if (await chat.saveReplyAsDoc(saveName.value, x.content)) saving.value = -1; }
  catch (e) { notify(e.message); }
  finally { saveBusy.value = false; }
}

const firstPending = () => chat.current.findIndex(x => x.role === "assistant" && x.pending);
// A user message is "pending" until its reply arrives: the first one is "waiting for reply", the rest are "queued".
function tag(i) {
  const next = chat.current[i + 1];
  if (!(next && next.role === "assistant" && next.pending)) return "";
  return i + 1 === firstPending() ? "⏳ waiting for reply" : "🕓 queued";
}
</script>

<template>
  <div v-if="!app.topics.length" class="empty">Create a topic in the Tracker first.</div>
  <template v-else>
    <div class="chathead">
      <TopicScope v-if="app.layout === 'nox'" />
      <select v-else v-model="app.chatTopic" style="width:100%">
        <option v-for="t in app.topics" :key="t.name" :value="t.name">{{ t.name }} ({{ t.label }})</option>
      </select>
      <div class="ctl">
        <button class="convbtn" title="Chat history" @click="ui.openHistory(app.chatTopic)">💬 {{ chat.currentTitle }}  ▾</button>
        <button class="mini" @click="chat.newChat(app.chatTopic)">+ New chat</button>
      </div>
    </div>

    <div id="chatbox" class="chatbox">
      <template v-for="(x, i) in chat.current" :key="i">
        <div v-if="x.role === 'user'" class="msg user" :class="{ unsent: tag(i) }">
          {{ x.content }}
          <div v-if="tag(i)" class="tag">{{ tag(i) }}</div>
        </div>
        <template v-else-if="x.pending">
          <div v-if="i === firstPending()" class="msg assistant pending">{{ x.kind === "doc" ? "…drafting “" + x.name + "”" : "…thinking" }}</div>
        </template>
        <DocCard v-else-if="x.kind === 'doc'" :x="x" :topic="app.chatTopic" />
        <template v-else>
          <div class="msg" :class="x.error ? 'err' : 'assistant'">{{ x.content }}<div v-if="x.via === 'cloud' || x.via === 'claude-code'" class="tag">{{ x.via === "cloud" ? "☁ answered by Claude (cloud)" : "☁ answered by Claude Code" }}</div></div>
          <div v-if="!x.error && x.content" class="savebar">
            <button v-if="x.repo && saving !== i" class="mini" style="margin-right:6px" title="Sends the question and the files Claude Code reads to Anthropic, after you approve"
                    @click="ui.claude = { repo: x.repo }">☁ Ask Claude Code instead</button>
            <button v-if="saving !== i" class="mini" style="margin-right:6px" title="Read aloud with the voice on this laptop" @click="chat.readAloud(x.content)">{{ chat.speaking === x.content ? "⏹ Stop" : "🔊 Read aloud" }}</button>
            <button v-if="saving !== i" class="mini" @click="startSave(i, x)">📄 Save as document</button>
            <form v-else class="flex gap-1.5 items-center" @submit.prevent="doSave(x)">
              <input v-model="saveName" class="dname" placeholder="Document name" style="flex:1;min-width:0" />
              <button class="pri" :disabled="saveBusy">Save</button>
              <button type="button" class="ghost" @click="saving = -1">✕</button>
            </form>
          </div>
        </template>
      </template>
      <div v-if="!chat.current.length" class="empty">No messages yet. Everything here stays on this laptop.</div>
    </div>

    <Composer />
  </template>
</template>
