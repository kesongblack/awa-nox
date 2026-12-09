<script setup>
import { useApp } from "../stores/app";

// Off = Local (stays on this laptop). On = Cloud: every send is previewed and needs your approval.
const app = useApp();
const emit = defineEmits(["say"]);
async function flip() { const msg = await app.turnCloud(!app.cloudOn); if (msg) emit("say", msg); }
</script>

<template>
  <button type="button" class="cloudsw" :class="{ on: app.cloudOn }" role="switch" :aria-checked="app.cloudOn"
          :aria-label="app.cloudOn ? 'Cloud is on' : 'Local only: cloud is off'" :title="app.cloudOn ? 'Cloud on' : 'Local only (cloud off)'" @click="flip">
    <span class="knob">
      <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="M19.4 10.04A7.5 7.5 0 0 0 5.1 8.6 5.5 5.5 0 0 0 6 19.5h12.5a4.5 4.5 0 0 0 .9-8.96z"/></svg>
    </span>
  </button>
</template>
