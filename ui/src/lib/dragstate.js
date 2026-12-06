import { reactive } from "vue";
// What is being dragged in the Tracker right now, and where it would land (shared by all rows so the row under the pointer can show a drop line).
export const drag = reactive({ id: "", over: "", pos: "" });
export const clearDrag = () => { drag.id = ""; drag.over = ""; drag.pos = ""; };
