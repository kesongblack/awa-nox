// The private chat has no button anywhere: typing one of its phrases as a whole message opens it. The message is not sent or saved.
// The phrases are in a file on the laptop (private-phrases.txt in the data folder).
import { api } from "../api";

// Capitals, punctuation, curly or straight apostrophes and stretched letters ("limitttt") make no difference.
const plain = s => String(s || "").toLowerCase().replace(/['’‘]/g, "").replace(/(\p{L})\1+/gu, "$1").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
// Little words that may surround a phrase ("oh, but I really think ... though"). Anything else means it is an ordinary message.
const FILLER = new Set("nox hey hi ok okay oh ah ugh hmm huh man but and so just really actually honestly seriously think i feel like now already again today tonight rn though tho lol kinda totally haha hahaha hehe huhu uy pls bro bestie na po".split(" ").map(plain));
export const matches = (text, phrases) => {
  const words = plain(text).split(" ");
  return phrases.some(p => {
    const want = plain(p).replace(/^nox /, "").split(" ");
    if (!want[0]) return false;
    return words.some((_, i) => want.every((w, j) => words[i + j] === w) && words.every((w, k) => (k >= i && k < i + want.length) || FILLER.has(w)));
  });
};

// The story chat is its own app on the same laptop (its own port, PIN and storage); Nox only knows how to open it.
const storyUrl = () => (location.hostname === "localhost" ? "http://localhost:8798/" : `https://${location.hostname}:8450/`);
export const openStoryChat = () => location.assign(storyUrl());

let known = [], story = [];
// "private", "story", or "" for an ordinary message.
export async function secretPhrase(text) {
  if (String(text || "").length > 200) return "";
  try {
    const r = await api("/api/venting/phrases");
    known = r.phrases; story = r.story || [];
  } catch (e) { /* keep the last lists read */ }
  return matches(text, known) ? "private" : matches(text, story) ? "story" : "";
}
