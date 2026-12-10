// The private chat has no button anywhere: typing exactly this phrase as a whole message opens it.
// The message is not sent or saved. Capitals and a final . or ! don't matter.
const PHRASE = "i need to vent";
export const opensPrivate = t => String(t || "").trim().toLowerCase().replace(/[.!\s]+$/, "").replace(/\s+/g, " ") === PHRASE;
