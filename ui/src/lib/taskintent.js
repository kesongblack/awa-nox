// Does a message to Nox ask for a task to be created? (The same words the laptop checks for, so the app only asks the laptop when it is likely.)
const INTENT = /\b(add|create|make|put|set\s*up|log|track|save|note|schedule)\b[^.?!\n]{0,50}\b(task|tasks|to-?do|to-?dos|reminder|reminders|tracker)\b|\bremind\s+me\s+(to|about)\b|\b(add|put)\b[^.?!\n]{0,40}\b(to|in|on|into)\s+(my\s+|the\s+)?(tracker|list|to-?do)\b|\bnew\s+task\b/i;
const AFFIRM = /^\W*(yes|yeah|yep|yup|sure|ok|okay|please do|please|go ahead|do it|add it|add them|confirm|that works|sounds good|alright)\b/i;
const MENTIONS = /\b(task|tasks|tracker|to-?do|remind)\b/i;

// The user's own routing words (Settings > Nox > Routing words; the laptop's routing.py does the same): ADD sends a message to a route, BLOCK keeps it
// from one; BLOCK beats ADD and both beat the built-in words below. "*" stands for a few words ("move * to Friday"); whole words only.
let custom = {};
export function setRouting(phrases) { custom = phrases || {}; }
const esc = w => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
export function phraseRegex(phrase) {
  const parts = String(phrase).trim().split(/\s+/).map(tok => tok === "*" ? ".{0,40}?" : esc(tok));
  return new RegExp("(?<![\\w])" + parts.join("\\s+") + "(?![\\w])", "i");
}
export function routeOverride(route, text) {     // true / false / null (the user's phrases say nothing)
  const d = custom[route] || {};
  const hit = list => (list || []).some(p => { try { return phraseRegex(p).test(text); } catch (e) { return false; } });
  if (hit(d.block)) return false;
  if (hit(d.add)) return true;
  return null;
}
export function wantsTask(text, lastAssistant = "") {
  const t = (text || "").trim();
  if (!t || aboutMe(t)) return false;
  const o = routeOverride("task", t);
  if (o !== null) return o;
  return INTENT.test(t) || (AFFIRM.test(t) && MENTIONS.test(lastAssistant || ""));
}
// Spoken answers to "shall I add it?" in the Talk screen.
export const isYes = t => /^\W*(yes|yeah|yep|yup|sure|ok|okay|please|go ahead|do it|add it|add them|confirm|that works|sounds good)\b/i.test(t || "");
export const isNo = t => /^\W*(no|nope|nah|don'?t|do not|cancel|never mind|nevermind|skip it|not now)\b/i.test(t || "");

// Does a message ask Nox to move/rename/trash files in the Files folder, or to change, complete or reorder existing tasks? (Same idea as noxactions.py: the app only
// asks the laptop when it is likely; the laptop checks again.)
const FV = String.raw`(move|rename|organi[sz]e|sort|tidy|clean\s*up|file|put|trash|bin|delete|get\s+rid\s+of|remove|group|rearrange|re-?name)`;
const FN = String.raw`(file|files|folder|folders|document|documents|pdf|pdfs|photo|photos|picture|pictures|download|downloads|drop|invoice|invoices|report|reports|spreadsheet|spreadsheets)`;
const TV = String.raw`(mark|tick|check\s+off|complete|finish|close|reschedule|postpone|push\s+back|move|change|update|set|rename|reorder|re-?order|prioriti[sz]e|put|bump|rearrange|sort|start|begin)`;
const TN = String.raw`(task|tasks|to-?do|to-?dos|tracker|list|priority|due\s+date|deadline)`;
const FILENAME = String.raw`[\w\-]+\.(?:docx?|xlsx?|pptx?|pdf|txt|md|csv|png|jpe?g|gif|zip|mp3|m4a|wav|webm|drawio)\b`;
const ACTIONS = new RegExp([
  String.raw`\b(move|rename|re-?name|trash|bin|delete|remove|get\s+rid\s+of|put|file)\b[^.?!\n]{0,80}` + FILENAME,
  String.raw`\b(trash|organi[sz]e|tidy|sort)\b[^.?!\n]{0,40}\b(my\s+)?(files?|folders?|drop|downloads?)\b`,
  String.raw`\b` + FV + String.raw`\b[^.?!\n]{0,80}\b` + FN + String.raw`\b`,
  String.raw`\b` + FN + String.raw`\b[^.?!\n]{0,60}\b(into|to|in)\s+(a\s+|the\s+)?(new\s+)?(folder|trash)\b`,
  String.raw`\b(mark|tick|check\s+off)\b[^.?!\n]{0,60}\b(done|complete|completed|finished)\b`,
  String.raw`\b(complete|finish|close)\b[^.?!\n]{0,40}\b(task|tasks)\b`,
  String.raw`\b(reschedule|postpone|push\s+back|bump)\b`,
  String.raw`\b` + TV + String.raw`\b[^.?!\n]{0,60}\b` + TN + String.raw`\b[^.?!\n]{0,60}\b(to|as|from|by|above|below|before|after|top|first|last|bottom|done|doing|waiting|high|medium|low)\b`,
  String.raw`\b(archive|unarchive|restore|rename|create|make|add|new|trash|delete|remove|label|mark|set|change)\b[^.?!\n]{0,50}\btopics?\b`,
  String.raw`\b(archive|unarchive)\b`,
  String.raw`\b(copy|duplicate|clone|copies)\b[^.?!\n]{0,40}\b(task|tasks)\b`,
  String.raw`\b(organi[sz]e|tidy|clean\s*up|sort\s+out)\b[^.?!\n]{0,40}\b(tasks?|tracker)\b`,
  String.raw`\b(make|set|change|turn)\b[^.?!\n]{0,50}\b(repeat|repeating|recurring|weekly|daily|monthly|depend|dependency|group|estimate|compliance|type|kind)\b`,
  String.raw`\b(move|put|add|place|transfer|shift|assign)\b[^.?!\n]{0,80}\b(to|into|under|in)\s+(the\s+)?[^.?!\n]{0,40}\bgroups?\b`,
  String.raw`\b(wait|waits|waiting)\s+(on|for)\b|\bdepends?\s+on\b|\bprerequisite\b|\bblocked\s+by\b`,
  String.raw`\b(move|transfer|put)\b[^.?!\n]{0,60}\b(task|tasks)\b[^.?!\n]{0,40}\b(to|into|under)\b[^.?!\n]{0,30}\btopic\b`,
  String.raw`\bre-?order\b|\bput\b[^.?!\n]{0,40}\b(at\s+the\s+(top|bottom|end)|first|last|above|below|before|after)\b[^.?!\n]{0,40}\b(task|tasks|list)\b`,
  String.raw`\b(revise|extend|update|change|move|adjust|shift|fix|correct|edit|set)\b[^.?!\n]{0,60}\b(deadlines?|due(\s+dates?)?)\b`,
  String.raw`\b(extension|extended|extend)\b[^.?!\n]{0,80}\b(until|till|to|by)\b`,
  String.raw`\bcan\s+you\s+(revise|update|extend|edit|fix|correct)\s+(it|them|those|these|that)\b`,
  String.raw`\b(reviv\w*|restore|bring\w*\s+(\w+\s+){0,3}back|un-?hide|un-?archive)\b[^.?!\n]{0,60}\b(tasks?|archived|hidden)\b`,
  String.raw`\b(transfer|move|put|place|add)\b[^.?!\n]{0,80}\bgroups?\b`,
  String.raw`\b(trash|bin|delete|remove|get\s+rid\s+of|throw\s+away|discard)\b[^.?!\n]{0,60}\b(tasks?|topics?)\b`,
  String.raw`\b(tasks?|topics?)\b[^.?!\n]{0,40}\b(in|into|to)\s+(the\s+)?(trash|bin)\b`,
  // "How about moving that Finalize presentation feature into a new task named Features?" (3 Dec: "moving" matched nothing and "new task" sent
  // it to the Add card). Kris calls a group a "task" and a task a "sub-task".
  String.raw`\b(mov(e|es|ed|ing)|transfer\w*|relocat\w*|shift\w*|plac(e|es|ed|ing)|put(s|ting)?)\b[^.?!\n]{0,80}\b(to|into|under|in)\s+(a\s+|an\s+|the\s+|its\s+own\s+)?(new\s+|separate\s+|different\s+)?(sub-?tasks?|tasks?|groups?|headings?|sections?)\b`,
  String.raw`\b(mov(e|es|ed|ing)|transfer\w*|relocat\w*|shift\w*|plac(e|es|ed|ing)|put(s|ting)?)\b[^.?!\n]{0,80}\b(into|under)\s+(the\s+)?[^.?!\n]{1,40}?\s(task|group|heading|section)\b`,   // "under the Weekly Monitoring task"
].join("|"), "i");
const QUESTION = /^(how\s+(much|many|do|does|can)|what|which|why|when|where|who)\b/i;
// "Wait, you created a task? Not update them?" asks about what Nox did: not a request.
export const aboutMe = text => /^\W*((wait|so|hm+|huh|oh|hold\s+on)\W+)*(you|did\s+you|didn'?t\s+you|why\s+did\s+you|have\s+you|you'?ve|you\s+just)\b[\s\S]*\?\s*$/i.test((text || "").trim());
// The last change card in this app window: "proposed" (waiting), "declined", "done" or "none" (no card could be built). A follow-up to a card
// that is still waiting or was declined ("I only need the Ozamiz CPS memo", "show the card again") goes back to the card, never to the chat model,
// which can't see cards and once claimed a declined change was made. (Same words as noxledger.py on the laptop, which checks again.)
const card = { state: "", t: 0 };
export function noteCard(state) { card.state = state; card.t = Date.now(); }
export function cardFromHistory(msgs) {     // after a reload: the laptop's "(Tracker card)" lines say what happened
  const m = [...(msgs || [])].slice(-8).reverse().find(x => x.role === "assistant" && x.card && /^\(Tracker card\)/.test(x.content || ""));
  if (!m) return;
  const b = m.content.replace(/^\(Tracker card\)\s*/, "");
  noteCard(/^Proposed/.test(b) ? "proposed" : /^Declined/.test(b) ? "declined" : /^(Done|Partly)/.test(b) ? "done" : "none");
}
// A typed answer to the card that is on screen (Kris, 3 Dec: "I don't mind using the chat as a signal to accept"). Only these plain words count, and
// only in the typed chat (Talk keeps the button: speech is misheard). Decided here in code, never by the model.
const YES = /^\W*(yes|yep|yup|yeah|go|go\s+ahead|go\s+for\s+it|do\s+it|accept|accept\s+(it|them|all)|apply\s+(it|them)|confirm|confirmed|proceed|approve|approved|sure|ok|okay|let'?s\s+go|ship\s+it)(\s+(please|now|nox))?\W*$/i;
const NO = /^\W*(no|nope|nah|cancel|cancel\s+it|decline|decline\s+it|don'?t|do\s+not|never\s*mind|discard\s+it|scrap\s+it|forget\s+it)(\s+(please|nox))?\W*$/i;
export const cardAnswer = text => YES.test(text || "") ? "yes" : NO.test(text || "") ? "no" : "";
let liveCard = "";                   // the newest card on screen still waiting for an answer (typed chat only)
export const setLiveCard = id => { liveCard = id || ""; };
export const liveCardId = () => liveCard;
const FOLLOW = new RegExp([
  String.raw`\b(only|just|instead|remain|remains|stay|stays|keep|unchanged|leave|except|not\s+the|exclude|rather|correction)\b`,
  String.raw`\b(show|bring|give|put|send|display|pop)\b[^.?!\n]{0,40}\b(again|card|prompt|list|changes?|accept)\b`,
  String.raw`\b(redo|retry|try\s+again|one\s+more\s+time|again)\b`,
  String.raw`\b(accept|approve|confirm)\b[^.?!\n]{0,30}\b(it|them|changes?|card|this|that)\b`,
  // corrections of where something is: "No, it's not in the Regional IT Center. It should still be under PDMS"
  String.raw`\bnot\s+(in|under|on)\b|\bshould\s+(still\s+)?(be|stay)\b|\b(it'?s|it\s+is|its)\s+(still\s+)?(in|under|on)\b|\bwrong\s+(topic|group|task|place|one)\b|\bstill\s+under\b`,
].join("|"), "i");
const SMALL = /^\W*(thanks|thank\s+you|ty|ok(ay)?|cool|nice|great|lol|haha|good|perfect|got\s+it|alright)\W*$/i;
export const followsCard = text => ["proposed", "declined", "none"].includes(card.state) && Date.now() - card.t < 2 * 3600e3 && !SMALL.test((text || "").trim()) && FOLLOW.test(text || "");
export const wantsActions = text => {
  const t = (text || "").trim().replace(/^(nox|hey nox|ok nox)[,:]?\s+/i, "");
  if (aboutMe(t)) return false;
  const o = routeOverride("action", t);
  if (o !== null) return o;
  if (followsCard(t)) return true;
  return !QUESTION.test(t) && ACTIONS.test(t);
};

// Could an ordinary message (no trigger words) hold a to-do? A cheap check so the laptop is only asked when it is likely (the laptop checks again, and its model decides).
const SKIP_START = /^\W*(how|what|which|why|when|where|who|whose|is|are|was|were|do|does|did|can|could|would|should|will|hello|hi|hey|thanks|thank you|ok|okay|yes|no|nope|sure)\b/i;
const COMMIT = new RegExp([
  String.raw`\bi\s+(need|have|got|must|should|ought|want|plan|promised|am\s+going|'?m\s+going|will|'?ll|gotta)\s+(to\s+)?`,
  String.raw`\b(need|have|got)\s+to\b|\bdon'?t\s+(let\s+me\s+)?forget|\bdo\s+not\s+forget|\bremember\s+to|\bmake\s+sure\s+(i|we|to)\b`,
  String.raw`\bdeadline|\bdue\s+(on|by|tomorrow|today|next|this)|\bby\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|tonight|next|end\s+of)`,
  String.raw`\baction\s+items?|\bfollow[\s-]?up|\bto-?do\b|\btodo\b|\bmust\s+be\s+(done|sent|finished|ready)|\bneeds?\s+to\s+be`,
  String.raw`\bhave\s+to\s+(call|send|email|write|finish|prepare|submit|review|book|pay|check|fix|update|schedule)\b`,
].join("|"), "i");
export function looksActionable(text) {
  const t = (text || "").trim();
  if (t.length < 15 || t.length > 6000) return false;
  if (SKIP_START.test(t) && t.length < 200) return false;
  return COMMIT.test(t);
}
