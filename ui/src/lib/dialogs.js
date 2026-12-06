import { reactive } from "vue";
// In-app replacements for the browser's alert / confirm / prompt boxes. `notify` shows a message, `ask` resolves true/false, `askText` resolves the typed text (or null).
// They are shown by <DialogHost>, mounted once in App.vue.
export const dlgState = reactive({ items: [] });
let seq = 0;
function push(item) { return new Promise(resolve => { dlgState.items.push({ id: ++seq, resolve, ...item }); }); }
export const notify = (message, opts = {}) => { push({ kind: "alert", message: String(message), title: opts.title || "" }); };
export const ask = (message, opts = {}) => push({ kind: "confirm", message: String(message), ok: opts.ok || "OK", danger: !!opts.danger, title: opts.title || "" });
export const askText = (message, value = "", opts = {}) => push({ kind: "prompt", message: String(message), value, ok: opts.ok || "OK", title: opts.title || "" });
export function answer(item, v) { const i = dlgState.items.indexOf(item); if (i >= 0) dlgState.items.splice(i, 1); item.resolve(v); }

// A short, non-blocking message at the bottom of the screen (for example "Press back again to exit").
export const toastState = reactive({ text: "", id: 0 });
let toastTimer = null;
export function toast(text, ms = 2500) {
  toastState.text = String(text); toastState.id++;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toastState.text = ""; }, ms);
}
