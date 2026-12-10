<script setup>
import { onMounted, ref } from "vue";
import { passkeySupported, signInWithPasskey } from "../lib/passkey";
import NoxIcon from "./NoxIcon.vue";
import NoxListening from "./NoxListening.vue";
import { useApp } from "../stores/app";
import { useMeet } from "../stores/meet";

// Shown when the laptop asks for the PIN. Nothing from the app is loaded behind it.
const pin = ref(""), err = ref(""), busy = ref(false), box = ref(null);
const hasPasskey = ref(false), pkBusy = ref(false);
const app = useApp(), meet = useMeet();
// After the PIN: normally a fresh reload. But a recording or transcription in progress lives in this page, so then just open up.
async function opened() {
  if (!meet.busy()) { location.reload(); return; }
  await app.checkAuth();
  if (!app.locked) app.load().catch(() => {});
}
onMounted(async () => {
  try { hasPasskey.value = (await (await fetch("/api/auth/status")).json()).has_passkey && passkeySupported(); } catch (e) { /* PIN only */ }
  if (!hasPasskey.value && box.value) box.value.focus();
});
async function usePasskey() {
  pkBusy.value = true; err.value = "";
  try { await signInWithPasskey(); await opened(); return; }
  catch (e) { err.value = e.message; }
  pkBusy.value = false;
}
async function unlock() {
  if (!pin.value || busy.value) return;
  busy.value = true; err.value = "";
  try {
    const r = await fetch("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pin: pin.value }) });
    const j = await r.json();
    if (r.ok) { await opened(); return; }
    err.value = r.status === 429 ? j.error : "That PIN isn't right.";
    pin.value = "";
  } catch (e) { err.value = "Couldn't reach the laptop. Check your connection."; }
  busy.value = false;
}
</script>

<template>
  <div class="lock">
    <form @submit.prevent="unlock">
      <div style="color:var(--ink);display:flex;justify-content:center"><NoxListening v-if="meet.phase === 'recording'" :size="64" /><NoxIcon v-else :size="64" /></div>
      <h2 style="margin:6px 0 2px">Nox</h2>
      <div class="meta" style="margin-bottom:14px;justify-content:center">🔒 AI Work Assistant. Enter your PIN to open it.</div>
      <div v-if="meet.phase === 'recording'" class="recnote">🔴 Recording continues ({{ meet.fmt(meet.seconds) }})</div>
      <div v-else-if="meet.phase === 'sending'" class="recnote">Sending the recording to the laptop…</div>
      <div v-else-if="meet.phase === 'working'" class="recnote">A transcription is running on the laptop.</div>
      <button v-if="hasPasskey" type="button" class="pri w-full" style="margin-bottom:14px;padding:12px" :disabled="pkBusy" @click="usePasskey">🔑 Sign in with passkey</button>
      <div v-if="hasPasskey" class="meta" style="margin-bottom:8px;justify-content:center">or use your PIN</div>
      <input ref="box" v-model="pin" type="password" autocomplete="current-password" enterkeyhint="go" placeholder="PIN" style="width:100%;text-align:center;font-size:1.375rem;letter-spacing:4px" />
      <div v-if="err" class="err" style="margin-top:10px">{{ err }}</div>
      <button class="pri w-full" style="margin-top:12px;padding:12px" :disabled="busy || !pin">Unlock</button>
    </form>
  </div>
</template>

<style scoped>
.recnote { margin: -4px 0 14px; padding: 8px 10px; border-radius: 10px; text-align: center; font-size: 0.875rem; background: color-mix(in srgb, #e5484d 12%, transparent); }
</style>
