import { watch } from "vue";

// Screens are rebuilt each time you open them, and each one asks the laptop for its data again. Over a phone connection that wait showed an empty
// screen for a few seconds (Kris, 3 Dec: "I thought Settings was wiped out"). remember() shows what the screen had last time straight away;
// the fresh data replaces it when it arrives. Kept in memory only, so a reload starts clean.
const store = {};
export function remember(key, r, keep = () => true) {
  if (key in store) r.value = store[key];
  watch(r, v => { if (v !== null && v !== undefined && keep(v)) store[key] = v; }, { deep: true });
  return r;
}
