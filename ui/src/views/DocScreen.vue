<script setup>
import { watchEffect } from "vue";
import { useApp } from "../stores/app";
import DocView from "./DocView.vue";
import FileView from "./FileView.vue";
import ReviewView from "./ReviewView.vue";

// Documents are created and changed from the chat (+ menu or /doc). This screen only opens when you follow a link:
// a chat card or a task's Doc field. "Back" returns to wherever you came from.
const app = useApp();
watchEffect(() => { if (app.tab === "docs" && !app.docOpen && !(app.docMode && app.docMode.kind === "review")) app.setTab(app.docBack || "chat"); });
</script>

<template>
  <ReviewView v-if="app.docMode && app.docMode.kind === 'review'" />
  <FileView v-else-if="app.docOpen && app.docOpen.path" :key="app.docOpen.path" />
  <DocView v-else-if="app.docOpen" :key="app.docOpen.topic + '/' + app.docOpen.name" />
</template>
