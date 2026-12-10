<script setup>
// The send icon (an arrow up), shared by the main chat composer and the Nox panel.
defineProps({ size: { type: Number, default: 20 } });
</script>

<template>
  <svg viewBox="0 0 24 24" :width="size" :height="size" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="display:block"><path d="M12 19V5M5.5 11.5 12 5l6.5 6.5"/></svg>
</template>
