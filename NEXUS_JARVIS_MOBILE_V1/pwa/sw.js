const SHELL = ["./index.html", "./app.css", "./app.js", "./manifest.webmanifest", "./icon-180.png", "./icon-512.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open("jarvis-mobile-v1").then((cache) => cache.addAll(SHELL)));
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.search || url.pathname.includes("8765") || url.pathname.toLowerCase().includes("vault")) return;
  if (url.pathname.endsWith("synthetic_feed.json")) return;
  event.respondWith(fetch(event.request).catch(() => caches.match(event.request)));
});
