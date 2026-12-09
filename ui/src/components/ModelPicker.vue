<script setup>
import { computed, onMounted } from "vue";
import { useApp } from "../stores/app";

// One list for both: the models on the laptop, and the Claude models (picking one turns Cloud on).
const app = useApp();
const emit = defineEmits(["say"]);
const claude = computed(() => (app.settings && app.settings.claude_models) || []);
const value = computed(() => app.cloudOn && app.settings ? "claude:" + app.settings.claude_model : app.model);
onMounted(() => { app.ensureModels(); if (!app.settings) app.loadSettings().catch(() => {}); });
async function pick(e) {
  const el = e.target, v = el.value;
  if (!v.startsWith("claude:")) { app.cloudOn = false; app.pickModel(v); return; }
  const msg = await app.pickClaude(v.slice(7));
  if (!app.cloudOn) el.value = value.value;      // Claude isn't available: the list goes back to what is really in use
  if (msg) emit("say", msg);
}
</script>

<template>
  <select class="msel" aria-label="Model" :value="value" @change="pick">
    <optgroup label="On this laptop">
      <option v-for="m in app.models || []" :key="m.id" :value="m.id">{{ m.label }}</option>
    </optgroup>
    <optgroup v-if="claude.length" label="Claude (cloud)">
      <option v-for="m in claude" :key="m.id" :value="'claude:' + m.id">☁ {{ m.label }}</option>
    </optgroup>
  </select>
</template>
