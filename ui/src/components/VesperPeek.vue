<script setup>
// Little sister's cameo: about once a day she peeks in from the left edge of Nox's home screen, Nox gives her a look,
// and she ducks out again. No words, only sound effects. Tapping her shoos her away. Switch: Settings > Nox.
import { onBeforeUnmount, onMounted, ref } from "vue";
import { useMeet } from "../stores/meet";
import { cameo, sfx } from "../lib/vesper";

const meet = useMeet();
const stage = ref("");            // "" (not here), "wait", "peek", "in", "bye"
let steps = [], watcher = null, first = null;
const at = (ms, fn) => steps.push(setTimeout(fn, ms));
const clear = () => { steps.forEach(clearTimeout); steps = []; };
const look = on => document.body.classList.toggle("vesper-here", on);

function play() {
  clear();
  look(false);
  stage.value = "wait";
  at(60, () => { stage.value = "peek"; sfx("peek"); });
  at(1100, () => { stage.value = "in"; });
  at(2200, () => { look(true); sfx("hmph"); });
  at(4400, leave);
}
function leave() {
  clear();
  stage.value = "bye";
  sfx("bye");
  at(700, () => { stage.value = ""; look(false); });
}

// Her daily visit waits for a quiet moment: app in view, not typing, not talking, not recording a meeting.
function maybeVisit() {
  const today = new Date().toDateString();
  if (!cameo.on || stage.value || localStorage.getItem("nox.cameoDay") === today) return;
  if (document.visibilityState !== "visible" || meet.busy()) return;
  // (the message box can have the cursor while empty, so only half-written text counts as typing)
  if (document.querySelector(".talk, dialog[open]") || document.activeElement?.value) return;
  localStorage.setItem("nox.cameoDay", today);
  play();
}

onMounted(() => {
  if (cameo.preview) { cameo.preview = false; at(500, play); }    // "Show me now" in Settings
  first = setTimeout(maybeVisit, 8000);
  watcher = setInterval(maybeVisit, 30000);
});
onBeforeUnmount(() => { clear(); clearTimeout(first); clearInterval(watcher); look(false); });
</script>

<template>
  <button v-if="stage" class="peek" :class="stage" type="button" aria-label="Shoo the little owl away" @click="leave">
    <svg viewBox="4 0 24 30" width="104" height="130" aria-hidden="true">
      <path class="body" d="M5.5 3.5L11 7.7L21 7.7L26.5 3.5L26.5 14.7C26.5 22.3 21.9 28.5 16 28.5C10.1 28.5 5.5 22.3 5.5 14.7Z"/>
      <path class="moon" d="M16.9 1.2C14.6 1.1 12.9 2.7 12.9 4.7C12.9 6.7 14.6 8.3 16.9 8.2C15.6 7.5 14.9 6.2 14.9 4.7C14.9 3.2 15.6 1.9 16.9 1.2Z"/>
      <circle cx="11.5" cy="14" r="4.4" fill="#f4fbff"/><circle cx="20.5" cy="14" r="4.4" fill="#f4fbff"/>
      <circle cx="11.9" cy="14.3" r="2.4" fill="#12344d"/><circle cx="20.1" cy="14.3" r="2.4" fill="#12344d"/>
      <circle cx="12.8" cy="13.3" r=".85" fill="#fff"/><circle cx="21" cy="13.3" r=".85" fill="#fff"/>
      <circle cx="11.1" cy="15.4" r=".4" fill="#fff"/><circle cx="19.3" cy="15.4" r=".4" fill="#fff"/>
      <path fill="none" stroke="#12344d" stroke-width=".8" stroke-linecap="round" d="M7.7 11.7L6.3 10.6M8.7 10.5L7.8 9.1M24.3 11.7L25.7 10.6M23.3 10.5L24.2 9.1"/>
      <ellipse cx="8.8" cy="19.6" rx="1.5" ry=".9" fill="#f59bb0"/><ellipse cx="23.2" cy="19.6" rx="1.5" ry=".9" fill="#f59bb0"/>
      <path fill="#f6b04a" d="M14.4 18.6L17.6 18.6L16 21.6Z"/>
      <path fill="none" stroke="#f4fbff" stroke-width="1.2" stroke-linecap="round" d="M12.5 25.2L13.7 23.8L14.9 25.2M17.1 25.2L18.3 23.8L19.5 25.2"/>
    </svg>
  </button>
</template>

<style scoped>
.peek { position: fixed; left: 0; bottom: calc(160px + env(safe-area-inset-bottom)); z-index: 31; padding: 0; border: 0; background: none; cursor: pointer;
  transform-origin: 50% 90%; transform: translateX(-130%) rotate(24deg); transition: transform .45s cubic-bezier(.3, 1.5, .6, 1); }
.peek.peek { transform: translateX(-52%) rotate(24deg); }
.peek.in { transform: translateX(-12%) rotate(20deg); }
.peek.bye { transform: translateX(-140%) rotate(24deg); transition: transform .5s cubic-bezier(.5, -.4, .9, .6); }
svg { display: block; overflow: visible; }
.body { fill: #45a8dc; }
.moon { fill: #e8a200; }
@media (prefers-color-scheme: dark) { :root:not([data-theme=light]) .body { fill: #7cc7ee; } :root:not([data-theme=light]) .moon { fill: #ffe08a; } }
:root[data-theme=dark] .body { fill: #7cc7ee; }
:root[data-theme=dark] .moon { fill: #ffe08a; }
@media (prefers-reduced-motion: reduce) { .peek, .peek.bye { transition: none; } }
</style>
