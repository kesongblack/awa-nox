// Passkeys in the browser: the phone or laptop asks for your fingerprint, face or screen lock.
import { api } from "../api";

const b64u = buf => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const unb64u = s => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(s.length / 4) * 4, "=")), c => c.charCodeAt(0)).buffer;

export const passkeySupported = () => !!(window.PublicKeyCredential && navigator.credentials && window.isSecureContext);

function friendly(e) {
  if (e && e.name === "NotAllowedError") return "That was cancelled or timed out. Try again.";
  if (e && e.name === "InvalidStateError") return "This device already has a passkey for the app.";
  if (e && e.name === "SecurityError") return "Passkeys only work on the secure (https) address.";
  if (e && e.name === "NotSupportedError") return "This device can't make this kind of passkey.";
  return (e && e.message) || "The passkey step failed.";
}

// Add a passkey on this device (you must be signed in; the server checks that and the PIN is the backup).
export async function addPasskey(name) {
  let o;
  try { o = await api("/api/auth/passkey/register/begin", {}); } catch (e) { throw e; }
  let cred;
  try {
    cred = await navigator.credentials.create({ publicKey: {
      ...o, challenge: unb64u(o.challenge), user: { ...o.user, id: unb64u(o.user.id) },
      excludeCredentials: (o.excludeCredentials || []).map(c => ({ ...c, id: unb64u(c.id) })),
    } });
  } catch (e) { throw new Error(friendly(e)); }
  return api("/api/auth/passkey/register/finish", {
    id: b64u(cred.rawId), name, clientDataJSON: b64u(cred.response.clientDataJSON), attestationObject: b64u(cred.response.attestationObject),
  });
}

// Sign in with a passkey (used on the lock screen). Resolves when the laptop has accepted it.
export async function signInWithPasskey() {
  const r = await fetch("/api/auth/passkey/login/begin", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  const o = await r.json();
  if (!r.ok) throw new Error(o.error || "Couldn't start the passkey sign-in.");
  let cred;
  try {
    cred = await navigator.credentials.get({ publicKey: {
      challenge: unb64u(o.challenge), rpId: o.rpId, timeout: o.timeout, userVerification: o.userVerification,
      allowCredentials: o.allowCredentials.map(c => ({ ...c, id: unb64u(c.id) })),
    } });
  } catch (e) { throw new Error(friendly(e)); }
  const f = await fetch("/api/auth/passkey/login/finish", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
    id: b64u(cred.rawId), clientDataJSON: b64u(cred.response.clientDataJSON), authenticatorData: b64u(cred.response.authenticatorData), signature: b64u(cred.response.signature),
  }) });
  const j = await f.json();
  if (!f.ok) throw new Error(j.error || "The passkey wasn't accepted.");
  return true;
}
