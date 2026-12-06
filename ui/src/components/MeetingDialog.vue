<script setup>
import { ask } from "../lib/dialogs";
import NoxListening from "./NoxListening.vue";
import { onMounted, ref, computed, watch, nextTick } from "vue";
import { useApp } from "../stores/app";
import { useMeet } from "../stores/meet";
import { useUi } from "../stores/ui";
import { micSupported } from "../lib/recorder";

// Record a meeting (or upload a recording). Everything is transcribed on this laptop; nothing goes to the cloud.
const app = useApp();
const meet = useMeet();
const ui = useUi();
const dlg = ref(null), fileIn = ref(null), liveBox = ref(null);
const title = ref(meet.phase === "idle" ? "" : meet.title);
const lang = ref(meet.language || "");
const nspk = ref(0);
const mic = micSupported();
watch(() => [meet.liveText, meet.liveDraft], () => nextTick(() => { if (liveBox.value) liveBox.value.scrollTop = liveBox.value.scrollHeight; }));

onMounted(async () => {
  dlg.value.showModal();
  const v = app.voice || (await app.loadVoice());
  if (!meet.language && v && v.language) lang.value = v.language;
});
const ready = computed(() => !app.voice || app.voice.available);
const close = () => { ui.meeting = false; };
async function closeClick() {
  if (meet.phase === "recording" && !await ask("Stop and throw away this recording?")) return;
  if (meet.phase === "recording") meet.cancelRecording();
  meet.reset();
  dlg.value.close();
}
function picked(e) {
  const f = e.target.files && e.target.files[0];
  e.target.value = "";
  if (f) meet.uploadAudio(f, title.value, lang.value, nspk.value);
}
function editWords() {
  const name = meet.docName, topic = app.chatTopic;
  app.editOnOpen = true; meet.reset(); dlg.value.close(); app.openDocFromChat(topic, name);
}
const pct = computed(() => meet.prog.total ? Math.min(100, Math.round(meet.prog.done / meet.prog.total * 100)) : 0);
</script>

<template>
  <dialog ref="dlg" class="hist" @close="close" @cancel.prevent="closeClick">
    <b>🎙 Meeting</b>
    <div class="meta" style="margin:4px 0 10px">For “{{ app.chatTopic }}”. The recording is transcribed on this laptop with Whisper and saved as a local-only document with a 🎙 row in the task list. Nothing is sent to the cloud.</div>

    <template v-if="meet.phase === 'idle'">
      <div v-if="!ready" class="err" style="margin-bottom:8px">Speech-to-text isn't ready on the laptop (the Whisper model is missing).</div>
      <input v-model="title" placeholder="Meeting name, e.g. Weekly review" style="width:100%;margin-bottom:8px" />
      <label class="meta" style="display:block;margin-bottom:10px">Language
        <select v-model="lang" style="width:100%;margin-top:4px">
          <option value="">Detect (English or Tagalog)</option>
          <option value="en">English</option>
          <option value="tl">Tagalog</option>
            <option value="any">Detect (any language)</option>
        </select>
      </label>
      <label class="meta" style="display:block;margin-bottom:10px">How many people will speak?
        <input v-model.number="nspk" type="number" min="0" max="20" step="1" inputmode="numeric" style="width:100%;margin-top:4px" />
        <span>0 means not sure (the laptop works it out). 1 means just one voice, so no speaker labels. Knowing the number makes “Speaker 1, Speaker 2…” labels more accurate; they are added after the transcript is ready.</span>
      </label>
      <button class="pri w-full mb-1.5" :disabled="!ready || !mic" @click="meet.start(title, lang, nspk)">⏺ Start recording</button>
      <div v-if="!mic" class="meta" style="margin-bottom:6px">Recording needs the secure (https) address and microphone permission. You can still upload a recording.</div>
      <button class="ghost w-full" :disabled="!ready" @click="fileIn.click()">⬆ Upload an audio file…</button>
      <input ref="fileIn" type="file" accept="audio/*,video/mp4,video/webm,.m4a,.mp3,.wav,.ogg,.opus,.flac,.aac,.webm,.mp4" style="display:none" @change="picked" />
    </template>

    <template v-else-if="meet.phase === 'recording'">
      <div style="color:var(--ink);margin:4px 0 6px"><NoxListening :size="56" /></div>
      <div class="recbox"><span class="recdot"></span> <b>Recording</b> <span class="tm">{{ meet.fmt(meet.seconds) }}</span></div>
      <div class="meta" style="margin:6px 0 10px">“{{ meet.title }}”. It is sent to the laptop every few seconds, so a dropped signal loses very little. Keep this screen open; it stays awake while recording.</div>
      <div v-if="meet.liveText || meet.liveDraft" ref="liveBox" class="livebox">{{ meet.liveText }} <span class="draft">{{ meet.liveDraft }}</span></div>
      <div v-else class="meta" style="margin-bottom:10px">The transcript appears here a few seconds behind the meeting.</div>
      <div v-if="meet.liveNote" class="meta" style="margin-bottom:8px">{{ meet.liveNote }}</div>
      <button class="pri w-full" @click="meet.stop()">⏹ Stop and transcribe</button>
    </template>

    <template v-else-if="meet.phase === 'sending'">
      <div class="empty">Sending the recording to the laptop…</div>
    </template>

    <template v-else-if="meet.phase === 'working'">
      <b style="font-weight:600">{{ meet.prog.state === "queued" ? "Waiting for the laptop…" : "Transcribing on the laptop…" }}</b>
      <div class="bar"><div :style="{ width: pct + '%' }"></div></div>
      <div class="meta">{{ meet.prog.total ? meet.fmt(meet.prog.done) + " of " + meet.fmt(meet.prog.total) : "Starting…" }}</div>
      <div v-if="meet.prog.tail" class="meta" style="margin-top:6px;font-style:italic">…{{ meet.prog.tail }}</div>
      <div class="meta" style="margin-top:8px">You can close this and keep working; the transcript will appear in the topic when it is done.</div>
    </template>

    <template v-else-if="meet.phase === 'done'">
      <div style="margin-bottom:10px">✅ {{ meet.msg }}</div>
      <button v-if="meet.docName" class="pri w-full mb-1.5" @click="editWords">✎ Edit the words</button>
      <div v-if="meet.docName" class="meta" style="margin:0 0 8px">Fix names or mistakes yourself. The time and speaker of each paragraph stay as they are, and you can play the recording while you edit.</div>
      <button class="ghost w-full mb-1.5" @click="meet.reset(); dlg.close()">Done</button>
    </template>

    <template v-else>
      <div class="err" style="margin-bottom:10px">{{ meet.msg }}</div>
      <button class="pri w-full" @click="meet.reset()">Try again</button>
    </template>

    <div style="margin-top:12px;text-align:right"><button class="ghost" @click="closeClick">{{ meet.phase === "working" ? "Close (keeps going)" : "Close" }}</button></div>
  </dialog>
</template>
