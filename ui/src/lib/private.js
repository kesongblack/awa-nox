// The private chat has no button anywhere: typing one of its phrases as a whole message opens it. The message is not sent or saved.
// The phrases are in a file on the laptop (private-phrases.txt in the data folder).
import { api } from "../api";

// Capitals, punctuation, curly or straight apostrophes and a leading "Nox" make no difference.
const plain = s => String(s || "").toLowerCase().replace(/['’‘]/g, "").replace(/[^\p{L}\p{N}]+/gu, " ").trim().replace(/^(?:(?:hey|hi|ok|okay) )?nox /, "");
export const matches = (text, phrases) => { const t = plain(text); return !!t && phrases.some(p => plain(p) === t); };

let known = [];
export async function opensPrivate(text) {
  if (String(text || "").length > 200) return false;
  try { known = (await api("/api/venting/phrases")).phrases; } catch (e) { /* keep the last list read */ }
  return matches(text, known);
}
