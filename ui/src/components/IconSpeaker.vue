<script setup>
// Voice mode: a speaker, with sound waves when replies are read aloud.
defineProps({ on: Boolean });
</script>

<template>
  <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="display:block">
    <path d="M11 5 6 9H3v6h3l5 4z"/>
    <path v-if="on" d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13"/>
    <path v-else d="m16 9.5 5 5m0-5-5 5"/>
  </svg>
</template>
