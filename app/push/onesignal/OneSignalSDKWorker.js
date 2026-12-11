importScripts("https://cdn.onesignal.com/sdks/web/v16/OneSignalSDK.sw.js");

// Red badge on the app icon: the number of {{CLUB}} alerts still sitting in the phone's notifications,
// like Messages. Opening the app clears them (and the badge). A stored count is kept only as a fallback
// for phones that can't list their notifications.
const BADGE = '{{SLUG}}-badge';
const COUNT = '/badge-count';   // full path: a bare name would be read relative to this folder, not the app's
async function updateBadge() {
  if (!self.navigator.setAppBadge) return;
  let n = 0;
  try {
    const c = await caches.open(BADGE);
    const r = await c.match(COUNT);
    n = (r ? Number(await r.text()) || 0 : 0) + 1;
    await c.put(COUNT, new Response(String(n)));
  } catch (e) {}
  try {
    await new Promise(r => setTimeout(r, 1500));   // let OneSignal show the alert first
    const shown = (await self.registration.getNotifications()).length;
    if (shown) n = shown;
  } catch (e) {}
  try { await self.navigator.setAppBadge(Math.max(1, n)); } catch (e) {}
}
self.addEventListener('push', e => e.waitUntil(Promise.all([updateBadge(), report(e)])));
// tell the club's server that an alert reached this phone, and whether it was shown: so a lost alert can be traced
async function report(e) {
  let data = ''; try { data = e.data ? e.data.text().slice(0, 600) : '(empty)'; } catch (err) { data = 'unreadable: ' + err; }
  await new Promise(r => setTimeout(r, 3000));
  let shown = -1; try { shown = (await self.registration.getNotifications()).length; } catch (err) {}
  try {
    await fetch('/api/pushlog', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ data, shown, perm: (self.Notification && Notification.permission) || '', scope: self.registration.scope }) });
  } catch (err) {}
}
