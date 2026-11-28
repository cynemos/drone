// CYNEPROD service worker: offline field use (checklist, flight entry).
// Pages: network first, cached copy when offline. Static assets: cache first.
const VERSION = "cyneprod-v5";
const OFFLINE_HTML = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Hors ligne</title><body style="background:#060a13;color:#e6edf7;font-family:system-ui;padding:2rem">
<h1 style="color:#22d3ee">CYNEPROD · hors ligne</h1><p>Cette page n'a pas été ouverte avec du réseau.
Ouvre la mission avant de partir sur le terrain (bouton « Préparer hors ligne »).</p></body>`;

self.addEventListener("install", (e) => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(
  caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
    .then(() => self.clients.claim())
));

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/media/") || url.pathname.startsWith("/admin/") || url.pathname.includes("/pdf")) return;
  if (url.pathname.startsWith("/static/")) {
    event.respondWith(caches.open(VERSION).then((c) => c.match(req).then((hit) => hit || fetch(req).then((res) => {
      if (res.ok) c.put(req, res.clone());
      return res;
    }))));
    return;
  }
  event.respondWith(fetch(req).then((res) => {
    if (res.ok && (res.headers.get("content-type") || "").includes("text/html")) {
      const copy = res.clone();
      caches.open(VERSION).then((c) => c.put(req.url, copy));
    }
    return res;
  }).catch(() => caches.open(VERSION).then((c) => c.match(req.url)).then((hit) =>
    hit || new Response(OFFLINE_HTML, { headers: { "Content-Type": "text/html; charset=utf-8" } }))));
});
