// {{APP_NAME}} app: always try the network first so updates show straight away,
// and fall back to the last saved copy when there's no signal.
const CACHE = '{{SLUG}}-{{BUILD}}';
const SHELL = ['./', 'manifest.webmanifest', 'icons/icon-192.png', 'icons/icon-512.png'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  e.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k !== CACHE && k !== '{{SLUG}}-badge').map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET' || new URL(req.url).origin !== location.origin) return;
  const nav = req.mode === 'navigate', key = nav ? './' : req;
  // a page load is fetched by its address: some phones (iPhone Safari) refuse to copy a page-load request with
  // new options, which used to drop straight to the saved copy and kept people on an old version of the app
  e.respondWith(
    fetch(nav ? req.url : req, nav ? { cache: 'no-cache', credentials: 'same-origin' } : { cache: 'no-cache' })
      .then(res => {
        if (res.ok) { const copy = res.clone(); caches.open(CACHE).then(c => c.put(key, copy)); }
        return res;
      })
      .catch(() => caches.match(key))
  );
});
