// "Remember this": a button on Nox's replies. It opens a draft the person edits; nothing is saved without their tap on Save.
import { reactive } from "vue";
export const remember = reactive({ open: false, user: "", reply: "", correction: "", topic: "" });
export function openRemember(user, reply, topic = "", correction = "") { Object.assign(remember, { open: true, user, reply, correction, topic }); }
