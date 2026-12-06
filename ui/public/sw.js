// Minimal service worker: makes the page installable. Data is never cached (always live from the laptop).
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => {});
