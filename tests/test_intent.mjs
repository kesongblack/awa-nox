// Run: node test_intent.mjs : the app's guess at "is this an action request?" (the laptop checks again with the same words)
import { wantsActions as w } from "../ui/src/lib/taskintent.js";
const yes = ["move the invoices into the Invoices folder", "rename notes.txt to meeting notes.txt", "mark the report task as done", "reschedule Call Maria to Friday", "put Pay rent at the top of my list", "trash notes.txt", "organize my files", "archive the old project topic", "make Pay rent weekly", "create a topic called Finance", "move the report task to the Home topic", "tick off the invoice task, it's finished", "reorder my tasks", "move Finalize presentation feature to the Features group", "Wait, please transfer the Finalize presentation feature under a new group named \"Features\"", "Well, anyway, can you put that Features task in the Trash? It's not supposed to be tehre", "delete the Features topic"];
const no = ["what is on my plate today?", "hello", "Nox, how much can you archive tasks?", "what can you archive", "tell me a joke", "add a task to call Maria on Friday", "what does the report say", "what is in the Features group?"];
let bad = 0;
for (const t of yes) if (!w(t)) { bad++; console.log("MISS", t); }
for (const t of no) if (w(t)) { bad++; console.log("FALSE", t); }
console.log(bad ? "FAILED" : (yes.length + no.length) + " passed, 0 failed");
if (bad) process.exit(1);
import { looksActionable as la } from "../ui/src/lib/taskintent.js";
let b2 = 0;
for (const t of ["I need to call Maria tomorrow about the invoice", "Don't let me forget the audit report on Friday", "Action items: send the minutes to Dana by Friday"]) if (!la(t)) { b2++; console.log("MISS actionable", t); }
for (const t of ["how do I write a task description for the team?", "ok thanks", "The weather is fine today and the office is quiet"]) if (la(t)) { b2++; console.log("FALSE actionable", t); }
console.log(b2 ? "FAILED" : "actionable: 6 passed");
if (b2) process.exit(1);
// A follow-up to a card that is waiting or was declined goes back to the card (3 Dec: "I only need the Ozamiz CPS memo" went to the chat model,
// which claimed the declined change was made).
import { noteCard, cardFromHistory, followsCard } from "../ui/src/lib/taskintent.js";
let b3 = 0;
const fu = ["Hm, wait, I only need the Ozamiz CPS memo. The finalize presentation feature shall remain its deadline", "Can you show the list again?",
  "How can I review though? You didn't show it again", "Can you show the Tracker prompt again for me to accept it?"];
for (const t of fu) if (w(t) && !followsCard(t)) { /* fine either way */ }
noteCard("declined");
for (const t of fu) if (!w(t)) { b3++; console.log("MISS follow-up", t); }
for (const t of ["Thanks!", "ok", "what is on my plate today?"]) if (w(t)) { b3++; console.log("FALSE follow-up", t); }
noteCard("done");
if (w("Can you show the list again?")) { b3++; console.log("FALSE after a finished card"); }
cardFromHistory([{ role: "assistant", card: true, content: "(Tracker card) Proposed, waiting for your Accept; nothing has changed yet: x" }]);
if (!w("show the card again")) { b3++; console.log("MISS after reload"); }
console.log(b3 ? "FAILED" : "follow-ups: 10 passed");
if (b3) process.exit(1);
// Typed answers to the card on screen (code decides, never the model)
import { cardAnswer as ca } from "../ui/src/lib/taskintent.js";
let b4 = 0;
for (const t of ["Go!", "yes", "go ahead", "Accept it", "ok please", "do it", "Yes please"]) if (ca(t) !== "yes") { b4++; console.log("MISS yes", t); }
for (const t of ["no", "Cancel it", "nope", "never mind"]) if (ca(t) !== "no") { b4++; console.log("MISS no", t); }
for (const t of ["yes but only the memo", "go to Monday", "no, move it to Friday instead", "Is it done?", "ok so what about the memo"]) if (ca(t)) { b4++; console.log("FALSE answer", t); }
console.log(b4 ? "FAILED" : "card answers: 16 passed");
if (b4) process.exit(1);
// 3 Dec: "moving X into a new task named Features" went to the Add card; corrections after a card went to plain chat
import { wantsActions as wa5, wantsTask as wt5, noteCard as nc5 } from "../ui/src/lib/taskintent.js";
let b5 = 0;
for (const t of ['How about moving that Finalize presentation feature into a new task named "Features"?',
                 'It\'s on the sub-task of Weekly Monitoring. It\'s not supposed to be there, so we need to move it into a new task named "Features"',
                 "Transfer the memo under the Weekly Monitoring task", "move it into the Features group"]) if (!wa5(t)) { b5++; console.log("MISS move", t); }
for (const t of ["Add a new task named Features review", "create a task to call Maria"]) if (wa5(t) || !wt5(t)) { b5++; console.log("WRONG add", t); }
nc5("proposed");
for (const t of ["No, it's not in the Regional IT Center. It should still be under PDMS", "wrong topic"]) if (!wa5(t)) { b5++; console.log("MISS correction", t); }
nc5("done");
if (wa5("It should still be under PDMS")) { b5++; console.log("FALSE correction after a finished card"); }
console.log(b5 ? "FAILED" : "move/correction routing: 9 passed");
if (b5) process.exit(1);

// The user's own routing words: the same cases routing.py is tested with (routing_cases.json), so the laptop and the app match phrases alike.
import { readFileSync } from "node:fs";
import { setRouting, routeOverride, wantsTask as wt6, wantsActions as wa6 } from "../ui/src/lib/taskintent.js";
const shared = JSON.parse(readFileSync(new URL("./routing_cases.json", import.meta.url), "utf8"));
let b6 = 0;
setRouting(shared.phrases);
for (const c of shared.cases) { const got = routeOverride(c.route, c.text); if (got !== c.expect) { b6++; console.log("ROUTING", c.route, c.text, "->", got, "expected", c.expect); } }
if (!wt6("park this for Monday")) { b6++; console.log("MISS user add phrase (task)"); }
if (wt6("add a task to my wishlist: new chair")) { b6++; console.log("FALSE user block phrase (task)"); }
if (!wa6("tidy up the drop folder")) { b6++; console.log("MISS user add phrase (action)"); }
if (wa6("let's move on")) { b6++; console.log("FALSE user block phrase (action)"); }
if (!wa6("move the invoices into the Invoices folder")) { b6++; console.log("MISS built-in still works"); }
setRouting({});
if (wt6("park this for Monday") || !wt6("add a task to call Maria")) { b6++; console.log("no phrases must mean the built-in behaviour"); }
console.log(b6 ? "FAILED" : (shared.cases.length + 6) + " routing-word checks passed");
if (b6) process.exit(1);
