<script setup>
import { computed, onMounted, ref } from "vue";
import { api } from "../api";
import { useWorkspaces } from "../stores/workspace";

// All: a read-only look across every workspace. Nothing can be edited here; "Open" switches to the row's own workspace. Local only: nothing here is sent anywhere.
const wsx = useWorkspaces();
const d = ref(null), err = ref("");
const by = computed(() => Object.fromEntries(((d.value && d.value.workspaces) || []).map(w => [w.id, w])));
onMounted(async () => { try { d.value = await api("/api/all"); } catch (e) { err.value = e.message; } });
const open = id => wsx.openIn(id);
</script>

<template>
  <div class="ventbadge" role="note">👁 Read-only. Pick a workspace to change anything. Nothing here is sent to the cloud.</div>
  <div v-if="err" class="err">{{ err }}</div>
  <div v-if="!d" class="meta">Loading…</div>
  <template v-else>
    <h3 class="sh">Open tasks</h3>
    <div v-if="!d.tasks.length" class="meta">Nothing open.</div>
    <div v-for="t in d.tasks" :key="t.ws + t.id" class="topic" style="padding:9px 12px;margin-bottom:6px;display:flex;gap:8px;align-items:center;flex-wrap:wrap">
      <span class="pill" :title="by[t.ws] && by[t.ws].name"><span class="wsdot" :style="{ background: by[t.ws] && by[t.ws].color }"></span>{{ by[t.ws] ? by[t.ws].name : t.ws }}</span>
      <span style="flex:1;min-width:10em"><b style="font-weight:600">{{ t.title }}</b> <span class="meta" style="margin:0">{{ t.topic }} · {{ t.status }}<span v-if="t.due"> · due {{ t.due }}</span></span></span>
      <button class="mini" @click="open(t.ws)">Open in its workspace</button>
    </div>
    <h3 class="sh">Newest documents</h3>
    <div v-if="!d.docs.length" class="meta">None yet.</div>
    <div v-for="x in d.docs" :key="x.ws + x.topic + x.name" class="topic" style="padding:9px 12px;margin-bottom:6px;display:flex;gap:8px;align-items:center;flex-wrap:wrap">
      <span class="pill"><span class="wsdot" :style="{ background: by[x.ws] && by[x.ws].color }"></span>{{ by[x.ws] ? by[x.ws].name : x.ws }}</span>
      <span style="flex:1;min-width:10em">{{ x.name }} <span class="meta" style="margin:0">{{ x.topic }}</span></span>
      <button class="mini" @click="open(x.ws)">Open in its workspace</button>
    </div>
  </template>
</template>
