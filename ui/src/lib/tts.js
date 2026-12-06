// Reads text aloud with the local Kokoro voice (through the app's server). Nothing leaves the laptop.
let audio = null, playing = false, token = 0;

// Make text pleasant to hear: drop markdown, links, code, emoji and the "Based on:" footer.
export function speakable(text) {
  return String(text || "")
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/\n\nBased on:[\s\S]*$/, "")
    .replace(/^☁ Claude Code:\s*/i, "")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/https?:\/\/\S+/g, " ")
    .replace(/[#*_`>|~]/g, " ")
    .replace(/^\s*[-•]\s+/gm, "")
    .replace(/\p{Extended_Pictographic}/gu, " ")
    .replace(/[ \t]+/g, " ")
    .replace(/\n{2,}/g, ". ")
    .replace(/\n/g, " ")
    .trim();
}

function sentences(text, max = 320) {
  const parts = text.match(/[^.!?]+[.!?]*\s*/g) || [text];
  const out = []; let cur = "";
  for (const p of parts) {
    if ((cur + p).length > max && cur) { out.push(cur.trim()); cur = ""; }
    cur += p;
  }
  if (cur.trim()) out.push(cur.trim());
  return out;
}

export function isSpeaking() { return playing; }
export function stopSpeaking() { token++; playing = false; if (audio) { audio.pause(); audio = null; } }

// Speaks the text one chunk at a time (the first chunk starts quickly). Resolves when finished or stopped.
export async function speak(text, { voice, speed } = {}) {
  stopSpeaking();
  const my = ++token;
  const chunks = sentences(speakable(text));
  if (!chunks.length) return;
  playing = true;
  const fetchChunk = async c => {
    const r = await fetch("/api/tts", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: c, voice, speed }) });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || "The voice service didn't answer.");
    return URL.createObjectURL(await r.blob());
  };
  let next = fetchChunk(chunks[0]);
  for (let i = 0; i < chunks.length; i++) {
    const url = await next;
    if (my !== token) { URL.revokeObjectURL(url); return; }
    if (i + 1 < chunks.length) next = fetchChunk(chunks[i + 1]);   // fetch the next one while this one plays
    await new Promise((resolve, reject) => {
      audio = new Audio(url);
      audio.onended = () => { URL.revokeObjectURL(url); resolve(); };
      audio.onerror = () => { URL.revokeObjectURL(url); reject(new Error("Couldn't play the audio.")); };
      audio.play().catch(reject);
    });
    if (my !== token) return;
  }
  if (my === token) playing = false;
}
