<script setup>
import { onMounted, ref } from "vue";
import { useApp } from "../stores/app";
import { useUi } from "../stores/ui";
import { api } from "../api";

// The cloud gate's preview: exactly what would leave the laptop. Approve it, or stay local.
const app = useApp();
const ui = useUi();
const dlg = ref(null);
const pv = ui.cloudPreview.pv;
const showText = ref(false);
const allow = ref(false);       // "don't ask again for a while": saved only when this one is approved
const minutes = ref(60);
let answered = false;

onMounted(() => dlg.value.showModal());
function finish(ok) { if (answered) return; answered = true; dlg.value && dlg.value.close(); ui.answerCloud(ok); }
async function send() {
  if (allow.value) { try { await api("/api/settings/set", { cloud_auto_minutes: minutes.value }); await app.loadSettings(); } catch (e) { /* this one still sends; it will ask again next time */ } }
  finish(true);
}
// A blocked request can often be fixed by marking the topic cloud-allowed.
async function allowTopic() {
  await app.setTopicLabel(app.chatTopic, "cloud-allowed");
  finish(false);
}
const labelPill = l => l === "cloud-allowed" ? "☁ cloud-allowed" : "🔒 local-only";
</script>

<template>
  <dialog ref="dlg" class="hist" @cancel.prevent="finish(false)" @close="finish(false)">
    <b>{{ pv.blocked ? "This can't be sent to the cloud" : "Send this to the cloud?" }}</b>
    <div class="meta" style="margin:6px 0 10px">Route: {{ pv.route.name }} · model {{ pv.route.model }}, effort {{ pv.route.effort }}</div>

    <div v-if="pv.blocked" class="err" style="padding:0 0 8px">
      <div v-for="r in pv.reasons" :key="r">🚫 {{ r }}</div>
      <div class="meta" style="margin-top:6px">Nothing was sent. Change the label, or ask the local model instead.</div>
    </div>

    <div class="lbl" style="margin-top:0">What this includes</div>
    <div v-for="(i, n) in pv.items" :key="n" class="hrow" style="padding:6px 4px">
      <div style="flex:1;min-width:0">
        <span :style="{ opacity: i.sent ? 1 : .55 }">{{ i.sent ? "✔" : "✖" }} {{ i.kind }} “{{ i.name }}”</span>
        <div class="meta">{{ i.sent ? labelPill(i.label) : "left out: " + (i.why || i.label) }}</div>
      </div>
    </div>
    <div class="meta" style="padding:6px 4px">✔ your message{{ pv.items.length ? "" : " only" }}</div>

    <div v-if="pv.warnings.length" class="err" style="margin:8px 0">⚠ This text seems to contain {{ pv.warnings.join(", ") }}. Check it before sending.</div>

    <button class="mini" style="margin:8px 0" @click="showText = !showText">{{ showText ? "Hide" : "Show" }} the exact text that will be sent ({{ pv.chars }} characters)</button>
    <pre v-if="showText" style="white-space:pre-wrap;word-break:break-word;max-height:38vh;overflow:auto;font:0.75rem/1.4 ui-monospace,monospace;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:8px;margin:0 0 10px">{{ pv.text }}</pre>

    <div class="meta" style="margin-bottom:10px">A copy of exactly what is sent, and when, is kept in the cloud log on your laptop.</div>

    <template v-if="pv.blocked">
      <button v-if="ui.cloudPreview.pv.items.some(i => i.kind.startsWith('topic') && i.label !== 'cloud-allowed')" class="ghost w-full mb-1.5" @click="allowTopic">Mark “{{ app.chatTopic }}” as cloud-allowed…</button>
      <button class="pri w-full" @click="finish(false)">OK, keep it local</button>
    </template>
    <template v-else>
      <label v-if="!pv.warnings.length" class="meta" style="display:flex;gap:8px;align-items:center;margin:0 0 10px">
        <input v-model="allow" type="checkbox" style="width:20px;height:20px;flex:none" />
        <span>Don't ask again for</span>
        <select v-model.number="minutes" aria-label="For how long" style="width:auto" @change="allow = true">
          <option :value="15">15 minutes</option>
          <option :value="60">1 hour</option>
          <option :value="480">8 hours</option>
        </select>
      </label>
      <button class="pri w-full mb-1.5" @click="send">Yes, send to the cloud</button>
      <button class="ghost w-full" @click="finish(false)">No, keep it local</button>
    </template>
  </dialog>
</template>
