<script setup>
// The send icon (a paper plane), shared by the main chat composer and the Nox panel.
defineProps({ size: { type: Number, default: 20 } });
</script>

<template>
  <svg viewBox="0 0 24 24" :width="size" :height="size" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="display:block;transform:translate(-1px,1.5px)"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>
</template>
