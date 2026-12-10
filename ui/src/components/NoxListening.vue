<script setup>
// Nox listening: shown while a meeting is being recorded. The same owl as NoxIcon, but she tilts her head as she listens,
// blinks now and then (her usual half-closed lids close fully), glances to the side, and sound waves ripple in at both ears.
// Colours follow the current text colour, so it works in light and dark mode. No motion for people who ask their device for less.
defineProps({ size: { type: Number, default: 64 } });
const uid = "nl" + Math.random().toString(36).slice(2, 8);   // clip-path ids must be unique on the page
</script>

<template>
  <svg class="noxl" :width="size * 1.6" :height="size" viewBox="-10 0 52 32" role="img" aria-label="Nox is listening">
    <defs>
      <clipPath :id="uid + 'l'"><circle cx="11.5" cy="14" r="4.4"/></clipPath>
      <clipPath :id="uid + 'r'"><circle cx="20.5" cy="14" r="4.4"/></clipPath>
    </defs>
    <!-- sound waves coming in at both sides -->
    <g class="waves" fill="none" stroke="var(--accent)" stroke-width="1.3" stroke-linecap="round">
      <path class="w w1" d="M2.2 10.5q-1.6 3.5 0 7"/>
      <path class="w w2" d="M-1.3 8.5q-2.6 5.5 0 11"/>
      <path class="w w3" d="M-4.8 6.5q-3.6 7.5 0 15"/>
      <path class="w w1" d="M29.8 10.5q1.6 3.5 0 7"/>
      <path class="w w2" d="M33.3 8.5q2.6 5.5 0 11"/>
      <path class="w w3" d="M36.8 6.5q3.6 7.5 0 15"/>
    </g>
    <g class="owl">
      <path fill="var(--owl-body, var(--nox-body))" d="M5.5 3.5l5.5 4.2h10l5.5-4.2v11.2c0 7.6-4.6 13.8-10.5 13.8S5.5 22.3 5.5 14.7z"/>
      <circle cx="11.5" cy="14" r="4.4" fill="var(--owl-eye, var(--nox-eye))"/>
      <circle cx="20.5" cy="14" r="4.4" fill="var(--owl-eye, var(--nox-eye))"/>
      <g class="pupils">
        <circle cx="11.5" cy="15.2" r="1.7" fill="var(--owl-pupil, var(--nox-pupil))"/>
        <circle cx="20.5" cy="15.2" r="1.7" fill="var(--owl-pupil, var(--nox-pupil))"/>
      </g>
      <!-- the lids: half down as always, fully down for a blink -->
      <g :clip-path="'url(#' + uid + 'l)'"><rect class="lid" x="7" y="9.6" width="9" height="8.8" fill="var(--owl-body, var(--nox-body))"/></g>
      <g :clip-path="'url(#' + uid + 'r)'"><rect class="lid" x="16" y="9.6" width="9" height="8.8" fill="var(--owl-body, var(--nox-body))"/></g>
      <path fill="var(--owl-beak, var(--nox-beak))" d="M14.4 18.6h3.2L16 21.6z"/>
      <path fill="none" stroke="var(--owl-eye, var(--nox-eye))" stroke-width="1.2" stroke-linecap="round" d="M12.5 25.2l1.2-1.4 1.2 1.4M17.1 25.2l1.2-1.4 1.2 1.4"/>
    <!-- her star and gold monocle -->
    <path fill="var(--nox-gold)" d="M16 1L17 3.6L19.6 4.6L17 5.6L16 8.2L15 5.6L12.4 4.6L15 3.6Z"/><g fill="none" stroke="var(--nox-gold)"><circle cx="20.5" cy="14.6" r="4.5" stroke-width=".85"/><path stroke-width=".55" stroke-linecap="round" d="M24.2 17.2C26.6 19.8 26 23.4 22.8 25.4"/></g><circle cx="22.6" cy="25.5" r=".65" fill="var(--nox-gold)"/>
      <path fill="none" stroke="#fff" stroke-width=".65" stroke-linecap="round" d="M17.6 13.4C17.8 12.4 18.4 11.6 19.3 11.2"/><path fill="#fff" stroke="var(--nox-gold)" stroke-width=".45" stroke-linejoin="round" d="M24.4 7.4L25.2 9.9L27.7 10.7L25.2 11.5L24.4 14L23.6 11.5L21.1 10.7L23.6 9.9Z"/>
    </g>
  </svg>
</template>

<style scoped>
.noxl { display: block; margin: 0 auto; overflow: visible; }
.owl { transform-box: fill-box; transform-origin: 50% 90%; animation: tilt 5.2s ease-in-out infinite; }
.lid { transform-box: fill-box; transform-origin: 50% 0; transform: scaleY(.5); animation: blink 4.6s infinite; }
.pupils { animation: glance 7s ease-in-out infinite; }
.w { opacity: 0; animation: ripple 1.8s ease-out infinite; }
@keyframes tilt { 0%, 100% { transform: rotate(0); } 25% { transform: rotate(-7deg); } 55% { transform: rotate(0); } 75% { transform: rotate(5deg); } }
@keyframes blink { 0%, 90%, 100% { transform: scaleY(.5); } 94% { transform: scaleY(1); } }
@keyframes glance { 0%, 30%, 100% { transform: translateX(0); } 38%, 52% { transform: translateX(-.9px); } 62%, 76% { transform: translateX(.9px); } }
/* waves travel inward, toward her ears: the outer arc lights first */
@keyframes ripple { 0% { opacity: 0; } 30% { opacity: .9; } 100% { opacity: 0; } }
.w3 { animation-delay: 0s; } .w2 { animation-delay: .3s; } .w1 { animation-delay: .6s; }
@media (prefers-reduced-motion: reduce) {
  .owl, .lid, .pupils, .w { animation: none; }
  .w { opacity: .6; }
}
</style>
