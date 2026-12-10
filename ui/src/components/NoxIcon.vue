<script setup>
// Nox's icon: an owl with half-closed, unimpressed eyes, a star and a gold monocle. Her colours are the --nox-* ones in style.css (light and dark).
// A screen can recolour parts with --owl-body / --owl-eye / --owl-pupil / --owl-beak (the light lock screen does).
// blink: her lids close fully now and then (used on the Talk screen); off unless asked, and never for people who ask their device for less motion.
defineProps({ size: { type: Number, default: 30 }, blink: { type: Boolean, default: false } });
</script>

<template>
  <svg :width="size" :height="size" viewBox="0 0 32 32" aria-hidden="true">
    <!-- body, head and the two ear tufts -->
    <path fill="var(--owl-body, var(--nox-body))" d="M5.5 3.5l5.5 4.2h10l5.5-4.2v11.2c0 7.6-4.6 13.8-10.5 13.8S5.5 22.3 5.5 14.7z"/>
    <!-- eyes, with heavy lids pulled halfway down -->
    <circle cx="11.5" cy="14" r="4.4" fill="var(--owl-eye, var(--nox-eye))"/>
    <circle cx="20.5" cy="14" r="4.4" fill="var(--owl-eye, var(--nox-eye))"/>
    <circle class="nox-pup" cx="11.5" cy="15.2" r="1.7" fill="var(--owl-pupil, var(--nox-pupil))"/>
    <circle class="nox-pup" cx="20.5" cy="15.2" r="1.7" fill="var(--owl-pupil, var(--nox-pupil))"/>
    <path :class="{ lid: blink }" fill="var(--owl-body, var(--nox-body))" d="M7 13.9a4.5 4.5 0 0 1 9 0z"/>
    <path :class="{ lid: blink }" fill="var(--owl-body, var(--nox-body))" d="M16 13.9a4.5 4.5 0 0 1 9 0z"/>
    <!-- beak and chest feathers -->
    <path fill="var(--owl-beak, var(--nox-beak))" d="M14.4 18.6h3.2L16 21.6z"/>
    <path fill="none" stroke="var(--owl-eye, var(--nox-eye))" stroke-width="1.2" stroke-linecap="round" d="M12.5 25.2l1.2-1.4 1.2 1.4M17.1 25.2l1.2-1.4 1.2 1.4"/>
    <!-- her star and gold monocle -->
    <path fill="var(--nox-gold)" d="M16 1L17 3.6L19.6 4.6L17 5.6L16 8.2L15 5.6L12.4 4.6L15 3.6Z"/><g fill="none" stroke="var(--nox-gold)"><circle cx="20.5" cy="14.6" r="4.5" stroke-width=".85"/><path stroke-width=".55" stroke-linecap="round" d="M24.2 17.2C26.6 19.8 26 23.4 22.8 25.4"/></g><circle cx="22.6" cy="25.5" r=".65" fill="var(--nox-gold)"/>
    <!-- the intellectual glint -->
    <path fill="none" stroke="#fff" stroke-width=".65" stroke-linecap="round" d="M17.6 13.4C17.8 12.4 18.4 11.6 19.3 11.2"/><path class="spark" fill="#fff" stroke="var(--nox-gold)" stroke-width=".45" stroke-linejoin="round" d="M24.4 7.4L25.2 9.9L27.7 10.7L25.2 11.5L24.4 14L23.6 11.5L21.1 10.7L23.6 9.9Z"/>
  </svg>
</template>

<style scoped>
/* the half-closed lid grows down over the whole eye for a moment: one blink, a pause, then now and then a quick double blink */
.lid { transform-box: fill-box; transform-origin: 50% 0; animation: noxblink 6.5s infinite; }
@keyframes noxblink { 0%, 44%, 50%, 88%, 92.5%, 97%, 100% { transform: scaleY(1); } 47% { transform: scaleY(2); } 90% { transform: scaleY(2); } 95% { transform: scaleY(2); } }
/* the glint twinkles now and then */
.spark { transform-box: fill-box; transform-origin: center; animation: noxglint 5s ease-in-out infinite; }
@keyframes noxglint { 0%, 80%, 100% { transform: scale(1) rotate(0); } 87% { transform: scale(1.35) rotate(25deg); } 94% { transform: scale(.7) rotate(40deg); } }
@media (prefers-reduced-motion: reduce) { .lid, .spark { animation: none; } }
</style>
