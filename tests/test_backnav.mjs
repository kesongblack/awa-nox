// Tests for the Back button logic (no phone needed). Run: node test_backnav.mjs
import { registerBack, stepBack, onHint, _reset, _setNav } from "../ui/src/lib/backnav.js";

let ok = 0, fail = 0;
const check = (name, cond) => { if (cond) { ok++; console.log("PASS", name); } else { fail++; console.log("FAIL", name); } };

let hints = [];
_reset(); onHint(m => hints.push(m));
let screen = ["today", "chat", "docs"];                       // a trail: the current screen is the last
_setNav(() => (screen.length > 1 ? (screen.pop(), true) : false));

// 1. an open pop-up closes before anything else
let popup = true, menu = true;
const offPopup = registerBack(5, () => (popup ? (popup = false, true) : false));
const offMenu = registerBack(8, () => (menu ? (menu = false, true) : false));
check("Back closes the pop-up first", stepBack(1000) === "handled" && !popup && menu && screen.length === 3);
check("then the menu", stepBack(2000) === "handled" && !menu && screen.length === 3);
check("then it goes back a screen", stepBack(3000) === "handled" && screen.length === 2);
check("and another screen", stepBack(4000) === "handled" && screen.length === 1);
check("no hint was shown while there was somewhere to go", hints.length === 0);

// 2. at the top level: hint first, exit on the second Back within 2.5 s
check("top level: the first Back only shows the hint", stepBack(10000) === "handled" && hints.length === 1 && /again to exit/i.test(hints[0]));
check("the second Back within 2.5 s exits", stepBack(11500) === "exit");
_reset(); onHint(m => hints.push(m)); hints = [];
check("a second Back after 2.5 s starts over", stepBack(20000) === "handled" && stepBack(23000) === "handled" && hints.length === 2 && stepBack(24000) === "exit");

// 3. handlers: priority order, removal, and a broken handler never traps you
_reset(); const order = [];
registerBack(20, () => (order.push("late"), false));
registerBack(5, () => (order.push("early"), false));
const off = registerBack(10, () => (order.push("mid"), true));
stepBack(1);
check("handlers run lowest priority number first and stop at the first that handles it", order.join() === "early,mid");
off();
order.length = 0; stepBack(100000);
check("a removed handler is no longer asked", order.join() === "early,late");
_reset();
registerBack(1, () => { throw new Error("boom"); });
let reached = false;
registerBack(2, () => (reached = true));
check("a handler that throws is skipped", stepBack(5) === "handled" && reached);

console.log("\n" + ok + " passed, " + fail + " failed");
process.exit(fail ? 1 : 0);
