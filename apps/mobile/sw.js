// CACHE and PRECACHE are injected from the production asset list by Vite.
self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(PRECACHE)));
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((key) => key.startsWith("inventory-") && key !== CACHE)
      .map((key) => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin ||
      url.pathname.startsWith("/api/")) return;
  if (request.mode === "navigate") {
    // Keep HTML and hashed assets from the same release while this worker is active.
    event.respondWith(caches.open(CACHE).then(async (cache) => await cache.match("/") ?? fetch(request)));
  } else if (PRECACHE.includes(url.pathname)) {
    event.respondWith(caches.open(CACHE).then(async (cache) => await cache.match(request) ?? fetch(request)));
  }
});
