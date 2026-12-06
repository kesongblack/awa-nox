// Which way QuickNox sends a typed message (same order as QuickNox.vue send()).
import { cardFromHistory, wantsActions, wantsTask } from "../ui/src/lib/taskintent.js";
const [text, histJson] = process.argv.slice(2);
const hist = JSON.parse(histJson || "[]");
cardFromHistory(hist);
const prev = [...hist].reverse().find(m => m.role === "assistant");
console.log(wantsActions(text) ? "actions" : wantsTask(text, prev ? prev.content : "") ? "tasks" : "chat");
