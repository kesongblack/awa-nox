<script setup>
import { useApp } from "../stores/app";

// Nox-first layout: what this chat is about. "Everything" is Nox's own chat; a topic opens that topic's conversations on the same screen.
const app = useApp();
function pick(e) {
  const v = e.target.value;
  if (!v) { app.goTab("home"); return; }
  app.chatTopic = v;
  app.goTab("chat");
}
</script>

<template>
  <select class="scope" aria-label="Topic" :value="app.tab === 'chat' ? app.chatTopic : ''" @change="pick">
    <option value="">Everything (Nox)</option>
    <option v-for="t in app.topics" :key="t.name" :value="t.name">{{ t.name }} ({{ t.label }})</option>
  </select>
</template>
