<script setup>
// Nox's icon: an owl with half-closed, unimpressed eyes. Drawn in the current text colour, so it works in light and dark mode.
// A screen can recolour parts with --owl-body / --owl-eye / --owl-pupil / --owl-beak (the light lock screen does).
// blink: her lids close fully now and then (used on the Talk screen); off unless asked, and never for people who ask their device for less motion.
defineProps({ size: { type: Number, default: 30 }, blink: { type: Boolean, default: false } });
</script>

<template>
  <svg :width="size" :height="size" viewBox="0 0 32 32" aria-hidden="true">
    <!-- body, head and the two ear tufts -->
    <path fill="var(--owl-body, currentColor)" d="M5.5 3.5l5.5 4.2h10l5.5-4.2v11.2c0 7.6-4.6 13.8-10.5 13.8S5.5 22.3 5.5 14.7z"/>
    <!-- eyes, with heavy lids pulled halfway down -->
    <circle cx="11.5" cy="14" r="4.4" fill="var(--owl-eye, var(--accent))"/>
    <circle cx="20.5" cy="14" r="4.4" fill="var(--owl-eye, var(--accent))"/>
    <circle cx="11.5" cy="15.2" r="1.7" fill="var(--owl-pupil, currentColor)"/>
    <circle cx="20.5" cy="15.2" r="1.7" fill="var(--owl-pupil, currentColor)"/>
    <path :class="{ lid: blink }" fill="var(--owl-body, currentColor)" d="M7 13.9a4.5 4.5 0 0 1 9 0z"/>
    <path :class="{ lid: blink }" fill="var(--owl-body, currentColor)" d="M16 13.9a4.5 4.5 0 0 1 9 0z"/>
    <!-- beak and chest feathers -->
    <path fill="var(--owl-beak, var(--accent))" d="M14.4 18.6h3.2L16 21.6z"/>
    <path fill="none" stroke="var(--owl-eye, var(--accent))" stroke-width="1.2" stroke-linecap="round" d="M12.5 25.2l1.2-1.4 1.2 1.4M17.1 25.2l1.2-1.4 1.2 1.4"/>
  </svg>
</template>

<style scoped>
/* the half-closed lid grows down over the whole eye for a moment: one blink, a pause, then now and then a quick double blink */
.lid { transform-box: fill-box; transform-origin: 50% 0; animation: noxblink 6.5s infinite; }
@keyframes noxblink { 0%, 44%, 50%, 88%, 92.5%, 97%, 100% { transform: scaleY(1); } 47% { transform: scaleY(2); } 90% { transform: scaleY(2); } 95% { transform: scaleY(2); } }
@media (prefers-reduced-motion: reduce) { .lid { animation: none; } }
</style>
