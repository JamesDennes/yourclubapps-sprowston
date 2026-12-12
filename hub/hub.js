// YourClubApps results hub: one copy runs inside each club's Worker, under /api/ (same address as the app).
// Ported from the original club go-between; the club's details come from CLUB below, filled in by tools/build.py.
//   POST /api/subs     manager picks players; each gets the "match subs" alert (needs OneSignal)
//   GET  /api/score    the latest score sent from the touchline (public: score and opponent only)
//   POST /api/score    admin or manager sends a score update / half time / full time, with an optional alert
//   DELETE /api/score  clear it once the scheduled sync has turned it into the proper result
//   POST /api/result   admin or manager saves a full-time result with squad, scorers, assists, MOTM, Supporters' Player
//   POST /api/results  any club password: saved results not yet in the app (the app shows them straight away) + live scorers
//   DELETE /api/result admin only: remove a saved result once the scheduled sync has written it into the sheet and app
//   POST /api/test     admin only: a test alert
//   POST /api/device   any club password: a phone checks in (who it is, app on home screen?, alerts on?)
//   POST /api/devices  manager or admin: every phone that has checked in, for the Squad & alerts screen
//   POST /api/alert    manager or admin: send an alert to chosen players (by player ID, so every phone they've turned alerts on gets it)
//   POST /api/planning any club password: availability, plus (manager/admin) the plans and new players not yet in the CRM
//   POST /api/avail    any club password: a player's "can you play?" for one game (Y / M / N, with a note)
//   POST /api/plan     manager or admin: who starts and who's on the bench for one game, captain, keeper, confirmed
//   POST /api/player   manager or admin: add a player, or change a player's positions
//   POST /api/admin    manager or admin: fixture changes and password changes waiting for the sync (never the passwords)
//   POST /api/fixture  manager or admin: a fixture is postponed / cancelled / back on, or its kick-off or venue changes
//   POST /api/password manager or admin: a new password for players, supporters or manager, held until the sync
// Passwords: only their hashes are here (sha-256 of "yca:<slug>:" + password in capitals), built from the sheet's Access tab.
// Cloudflare settings: KV namespace bound as SCORES; secret ONESIGNAL_KEY only once the club has its own OneSignal app.
export const CLUB = {{HUB_CONFIG}};
const APP_ID = CLUB.onesignalAppId;
const ORIGIN = new URL(CLUB.site).origin;
const SITE = CLUB.site;
const NAME_RE = /^[A-Za-z][A-Za-z .'-]{0,39}$/;
const SQUAD_RE = /^[A-Za-z][A-Za-z .'-]{0,39}( \((C|GK|VC)\))*$/;
const OPP_RE = /^[A-Za-z0-9][A-Za-z0-9 .'()&-]{0,49}$/;
const cors = {
  'Access-Control-Allow-Origin': ORIGIN,
  'Access-Control-Allow-Methods': 'GET, POST, DELETE, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type',
};
const reply = (body, status = 200, extra = {}) =>
  new Response(JSON.stringify(body), { status, headers: { ...cors, 'Content-Type': 'application/json', ...extra } });

// the scheduled results runner sends the password in a header that the cloud proxy fills in, so it never appears in a command
const withKey = (req, body) => (body && typeof body === 'object' && !body.pw && req.headers.get('X-Club-Key') ? { ...body, pw: req.headers.get('X-Club-Key') } : body);

async function sha256(text) {
  const d = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(d)].map(b => b.toString(16).padStart(2, '0')).join('');
}
const asUuid = h => `${h.slice(0, 8)}-${h.slice(8, 12)}-5${h.slice(13, 16)}-8${h.slice(17, 20)}-${h.slice(20, 32)}`;
// 5 wrong passwords from one connection and it's locked out for 30 minutes (each wrong try restarts the clock)
const MAX_TRIES = 5, LOCK_SECS = 30 * 60;
const triesKey = env => 'tries:' + (env.IP || 'unknown');
async function lockedOut(env) {
  const t = env.SCORES ? await env.SCORES.get(triesKey(env), 'json').catch(() => null) : null;
  return !!(t && t.n >= MAX_TRIES);
}
async function who(pw, env) {
  pw = String(pw || '').trim();
  if (!pw) return '';
  const t = env.SCORES ? await env.SCORES.get(triesKey(env), 'json').catch(() => null) : null;
  if (t && t.n >= MAX_TRIES) return '';   // locked: even the right password is refused until the 30 minutes are up
  const h = await sha256(`yca:${CLUB.slug}:` + pw.toUpperCase());
  const role = Object.keys(CLUB.hashes).find(r => CLUB.hashes[r] === h) || '';
  if (env.SCORES) {
    if (!role) await env.SCORES.put(triesKey(env), JSON.stringify({ n: (t ? t.n : 0) + 1 }), { expirationTtl: LOCK_SECS });
    else if (t) await env.SCORES.delete(triesKey(env));
  }
  return role;
}
async function push(env, msg) {
  if (!APP_ID || !env.ONESIGNAL_KEY) return { errors: ['alerts not set up for this club'] };
  // new-style OneSignal keys use "Key", older REST keys "Basic": try the new one, then the old if the key is refused
  const send = scheme => fetch('https://api.onesignal.com/notifications', {
    method: 'POST',
    headers: { Authorization: scheme + ' ' + env.ONESIGNAL_KEY, 'Content-Type': 'application/json' },
    body: JSON.stringify({ app_id: APP_ID, target_channel: 'push', ...msg }),
  });
  let r = await send('Key');
  if (r.status === 401 || r.status === 403) r = await send('Basic');
  const j = await r.json().catch(() => ({}));
  return { ...j, status: r.status };
}

async function subs(body, env) {
  if ((await who(body.pw, env)) !== 'manager') return reply({ error: 'not allowed' }, 403);
  // each player is a list of names they might have saved, e.g. ["JJ Roe", "JJ"]; the first is how the app shows them
  const players = (Array.isArray(body.names) ? body.names : []).slice(0, 25)
    .map(p => [...new Set((Array.isArray(p) ? p : [p]).map(n => String(n).trim()))].filter(n => NAME_RE.test(n)).slice(0, 4))
    .filter(p => p.length);
  if (!players.length) return reply({ error: 'no players chosen' }, 400);
  const game = String(body.game || '').replace(/[^A-Za-z0-9 .'()-]/g, '').slice(0, 60).trim();
  const day = new Date().toISOString().slice(0, 10);
  const results = {};
  for (const aliases of players) {
    const name = aliases[0];
    const filters = aliases.flatMap((a, i) => [...(i ? [{ operator: 'OR' }] : []),
      { field: 'tag', key: 'name', relation: '=', value: a }, { field: 'tag', key: 'role', relation: '=', value: 'players' }]);
    const j = await push(env, {
      filters, headings: { en: 'Match subs 💷' },
      contents: { en: `Subs reminder: please pay your £4 match subs${game ? ' for ' + game : ''}. Thanks!` },
      url: SITE, name: `subs-chase-${day}`,
      idempotency_key: asUuid(await sha256(`${CLUB.slug}/subs-chase/${day}/${name.toLowerCase()}`)),   // one reminder per player per day
    });
    results[name] = j.id ? 'sent' : /not subscribed/i.test(JSON.stringify(j.errors || '')) ? 'no-alerts' : 'error';
  }
  return reply({ results });
}

async function score(req, env) {
  if (req.method === 'GET') {
    const s = await env.SCORES.get('score', 'json');
    return reply(s || {}, 200, { 'Cache-Control': 'no-store' });
  }
  let body;
  try { body = await req.json(); } catch { return reply({ error: 'bad request' }, 400); }
  body = withKey(req, body);
  if (!['admin', 'manager'].includes(await who(body.pw, env))) return reply({ error: 'not allowed' }, 403);
  if (req.method === 'DELETE') { await env.SCORES.delete('score'); await env.SCORES.delete('scorers'); return reply({ cleared: true }); }

  const us = Number(body.us), them = Number(body.them);
  const stage = ['live', 'ht', 'ft'].includes(body.stage) ? body.stage : '';
  const opponent = String(body.opponent || '').trim(), date = String(body.date || '');
  if (!Number.isInteger(us) || !Number.isInteger(them) || us < 0 || them < 0 || us > 30 || them > 30 || !stage
      || !OPP_RE.test(opponent) || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return reply({ error: 'check the score and game' }, 400);
  const homeAway = body.homeAway === 'A' ? 'A' : 'H';
  const s = { date, opponent, homeAway, us, them, stage, at: new Date().toISOString() };
  await env.SCORES.put('score', JSON.stringify(s));

  // The goals in order, for the live timeline under the score: { t: 'us' | 'them' | 'ht', name? }.
  // Every update tops the list up to the score (opposition goals first if both changed), a goal taken off the score
  // removes that side's latest goal, and half time is marked once. The club's latest goal can carry the scorer picked
  // with a score update (never at half or full time). Shown to club logins only (POST /results), never on GET /score;
  // the season stats still come from the full-time details.
  const kept = await env.SCORES.get('scorers', 'json');
  let ev = (kept && kept.date === date && Array.isArray(kept.events) ? kept.events : [])
    .filter(e => e && ['us', 'them', 'ht'].includes(e.t)).map(e => (e.t === 'us' && e.name ? { t: 'us', name: e.name } : { t: e.t }));
  const count = side => ev.filter(e => e.t === side).length;
  const trim = (side, max) => { for (let i = ev.length - 1, c = count(side); i >= 0 && c > max; i--) if (ev[i].t === side) { ev.splice(i, 1); c--; } };
  trim('us', us); trim('them', them);
  const usBefore = count('us');
  while (count('them') < them) ev.push({ t: 'them' });
  while (count('us') < us) ev.push({ t: 'us' });
  const scorer = String(body.scorer || '').replace(/\s*\([^)]*\)/g, '').replace(/\s+/g, ' ').trim();
  const named = stage === 'live' && us > usBefore && NAME_RE.test(scorer) ? scorer : '';
  if (named) ev[ev.map(e => e.t).lastIndexOf('us')].name = named;
  if (stage === 'ht' && !ev.some(e => e.t === 'ht')) ev.push({ t: 'ht' });
  ev = ev.slice(-80);
  await env.SCORES.put('scorers', JSON.stringify({ date, events: ev }));

  let alert = 'not sent';
  if (body.alert) {
    const head = named ? `GOAL! ${CLUB.name} ${us}–${them} ${opponent}`
      : `${stage === 'ft' ? 'FT' : stage === 'ht' ? 'HT' : 'Score update'}: ${CLUB.name} ${us}–${them} ${opponent}`;
    const text = stage === 'ft' ? 'Full time. Match report to follow – tap for the score.'
      : stage === 'ht' ? `Half time. Second half coming up. ${CLUB.cheer}`
      : named ? `${CLUB.name} goal scorer: ${named}! ${CLUB.cheer}` : `Live from the touchline. ${CLUB.cheer}`;
    const j = await push(env, {
      included_segments: ['Total Subscriptions'], headings: { en: head }, contents: { en: text }, url: SITE + '#next',
      name: `score-${date}-${stage}`, idempotency_key: asUuid(await sha256(`${CLUB.slug}/score/${date}/${stage}/${us}-${them}`)),
    });
    alert = j.id ? 'sent' : /not subscribed/i.test(JSON.stringify(j.errors || '')) ? 'nobody subscribed' : 'error';
  }
  return reply({ saved: s, alert, scorers: { date, events: ev } });
}

// full-time details, kept until the scheduled check has written them into the site's encrypted data
async function result(req, env) {
  let body;
  try { body = await req.json(); } catch { return reply({ error: 'bad request' }, 400); }
  body = withKey(req, body);
  const role = await who(body.pw, env);
  const all = (await env.SCORES.get('results', 'json')) || {};
  const path = new URL(req.url).pathname.replace(/^\/api/, '').replace(/\/+$/, '');
  if (path === '/results') {
    if (!role) return reply({ error: 'not allowed' }, 403);
    const live = (await env.SCORES.get('scorers', 'json')) || null;   // the goals so far, for the live timeline
    return reply({ results: Object.values(all), live }, 200, { 'Cache-Control': 'no-store' });
  }
  if (req.method === 'DELETE') {
    if (role !== 'admin') return reply({ error: 'not allowed' }, 403);
    delete all[String(body.date || '')];
    await env.SCORES.put('results', JSON.stringify(all));
    return reply({ cleared: true });
  }
  if (!['admin', 'manager'].includes(role)) return reply({ error: 'not allowed' }, 403);
  const us = Number(body.us), them = Number(body.them);
  const opponent = String(body.opponent || '').trim(), date = String(body.date || '');
  if (!Number.isInteger(us) || !Number.isInteger(them) || us < 0 || them < 0 || us > 30 || them > 30
      || !OPP_RE.test(opponent) || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return reply({ error: 'check the score and game' }, 400);
  const squad = [...new Set((Array.isArray(body.squad) ? body.squad : []).map(n => String(n).trim()))].filter(n => SQUAD_RE.test(n)).slice(0, 25);
  const plain = squad.map(n => n.replace(/\s*\([^)]*\)/g, '').trim());
  const counts = (o, max) => Object.fromEntries(Object.entries(o && typeof o === 'object' ? o : {})
    .map(([n, v]) => [String(n).trim(), Number(v)]).filter(([n, v]) => plain.includes(n) && Number.isInteger(v) && v > 0 && v <= max));
  const goals = counts(body.goals, us), assists = counts(body.assists, us);
  const sum = o => Object.values(o).reduce((a, b) => a + b, 0);
  if (sum(goals) > us || sum(assists) > us) return reply({ error: `more goals or assists than ${CLUB.name} scored` }, 400);
  const pickOne = n => (plain.includes(String(n || '').trim()) ? String(n).trim() : '');
  const r = { date, opponent, homeAway: body.homeAway === 'A' ? 'A' : 'H', score: `${us}-${them}`, squad, goals, assists,
    motm: pickOne(body.motm), supporters: pickOne(body.supporters), by: role, at: new Date().toISOString() };
  all[date] = r;
  await env.SCORES.put('results', JSON.stringify(all));
  // the touchline score follows the saved result, at full time
  await env.SCORES.put('score', JSON.stringify({ date, opponent, homeAway: r.homeAway, us, them, stage: 'ft', at: r.at }));
  return reply({ saved: r });
}

/* ---------- who's who: phones check in, the manager sees who has the app and alerts, and alerts go by player ID ---------- */
const DEVICE_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const PID_RE = /^[A-Z]{2,5}-\d{3}$/;
const DEVICE_DAYS = 120;            // a phone that hasn't opened the app for 4 months drops off the list
const DEVICE_REFRESH = 6 * 3600e3;  // re-save an unchanged phone at most every 6 hours (Cloudflare's free tier allows 1,000 saves a day)
const ALERTS_A_DAY = 10;            // manager alerts per club per day, so a slip of the thumb can't spam the squad

async function device(body, env) {
  const role = await who(body.pw, env);
  if (!role) return reply({ error: 'not allowed' }, 403);
  const id = String(body.device || '').toLowerCase();
  if (!DEVICE_RE.test(id)) return reply({ error: 'bad device' }, 400);
  const pid = role !== 'supporters' && PID_RE.test(String(body.pid || '')) ? body.pid : '';   // a supporter's phone is no player's
  const name = pid && NAME_RE.test(String(body.name || '').trim()) ? String(body.name).trim() : '';
  const was = await env.SCORES.get('dev:' + id, 'json').catch(() => null);
  // a phone that doesn't yet know its alerts state leaves alerts out: keep what it said last time
  const told = 'alerts' in body;
  const osId = !told ? ((was && was.osId) || '') : DEVICE_RE.test(String(body.osId || '').toLowerCase()) ? String(body.osId).toLowerCase() : '';
  const platform = ['iphone', 'android', 'computer'].includes(body.platform) ? body.platform : 'computer';
  const now = new Date().toISOString();
  const why = !told ? ((was && was.why) || '') : String(body.why || '').replace(/[^\w .,'():/-]/g, '').slice(0, 120);   // why alerts can't start on this phone, if they can't
  const today = new Date().toISOString().slice(0, 10), days0 = (was && Array.isArray(was.days)) ? was.days : [];
  const days = days0.includes(today) ? days0 : [today, ...days0].slice(0, 28);   // the last 28 days it opened the app, for Visits
  const rec = { days, pid, name, role, installed: !!body.installed, alerts: told ? !!body.alerts : !!(was && was.alerts), osId, platform, why, first: (was && was.first) || now, last: now };
  const same = was && days === days0 && ['pid', 'name', 'role', 'installed', 'alerts', 'osId', 'platform', 'why'].every(k => was[k] === rec[k]);
  if (same && Date.now() - Date.parse(was.last) < DEVICE_REFRESH) return reply({ saved: false });
  await env.SCORES.put('dev:' + id, JSON.stringify(rec), { expirationTtl: DEVICE_DAYS * 86400 });
  return reply({ saved: true });
}

async function devices(body, env) {
  if (!['manager', 'admin'].includes(await who(body.pw, env))) return reply({ error: 'not allowed' }, 403);
  const keys = [];
  let cursor;
  do {
    const page = await env.SCORES.list({ prefix: 'dev:', cursor });
    keys.push(...page.keys.map(k => k.name));
    cursor = page.list_complete ? null : page.cursor;
  } while (cursor && keys.length < 2000);
  const list = (await Promise.all(keys.map(k => env.SCORES.get(k, 'json').catch(() => null)))).filter(Boolean);
  // never send the OneSignal ids or device ids back out: the screen only needs who, what and when
  return reply({ devices: list.map(({ pid, name, role, installed, alerts, platform, why, last, days }) => ({ pid, name, role, installed, alerts, platform, why, last, days: days || [] })),
                 alertsReady: !!(APP_ID && env.ONESIGNAL_KEY) });
}

async function alert(body, env) {
  if (!['manager', 'admin'].includes(await who(body.pw, env))) return reply({ error: 'not allowed' }, 403);
  if (!APP_ID || !env.ONESIGNAL_KEY) return reply({ error: 'alerts are not set up for this club yet' }, 400);
  // who it goes to: chosen players (by player ID), the whole squad, the supporters, or everyone
  const to = ['chosen', 'players', 'supporters', 'everyone'].includes(body.to) ? body.to : 'chosen';
  const pids = to !== 'chosen' ? [] : [...new Set((Array.isArray(body.pids) ? body.pids : []).map(String).filter(p => PID_RE.test(p)))].slice(0, 100);
  const message = String(body.message || '').replace(/\s+/g, ' ').trim().slice(0, 240);
  if (to === 'chosen' && !pids.length) return reply({ error: 'no players chosen' }, 400);
  if (!message) return reply({ error: 'the message is empty' }, 400);
  const dayKey = 'alerts:' + new Date().toISOString().slice(0, 10);
  const sentToday = Number(await env.SCORES.get(dayKey)) || 0;
  if (sentToday >= ALERTS_A_DAY) return reply({ error: `that's the ${ALERTS_A_DAY} alerts for today used up` }, 429);
  // the phones we know of, for the count shown to the manager (the alert itself goes by tag, below)
  const keys = [];
  let cursor;
  do {
    const page = await env.SCORES.list({ prefix: 'dev:', cursor });
    keys.push(...page.keys.map(k => k.name)); cursor = page.list_complete ? null : page.cursor;
  } while (cursor && keys.length < 2000);
  const aimed = d => to === 'chosen' ? pids.includes(d.pid) : to === 'everyone' ? true : to === 'supporters' ? d.role === 'supporters' : d.role !== 'supporters';
  const devs = (await Promise.all(keys.map(k => env.SCORES.get(k, 'json').catch(() => null)))).filter(d => d && aimed(d) && d.alerts && d.osId);
  const subs = [...new Set(devs.map(d => d.osId))];
  const noPhone = pids.filter(p => !devs.some(d => d.pid === p));
  const msg = { headings: { en: CLUB.appName }, contents: { en: message }, url: SITE, name: 'manager-alert' };
  // aim by the player-ID tag each phone carries (as Ludham's app does): reaches every subscribed phone of those players
  const tag = (key, value) => ({ field: 'tag', key, relation: '=', value });
  const filters = to === 'chosen' ? pids.flatMap((p, i) => [...(i ? [{ operator: 'OR' }] : []), tag('pid', p)])
    : to === 'players' ? [tag('team', '1')] : to === 'supporters' ? [tag('role', 'supporters')]
    : [tag('team', '1'), { operator: 'OR' }, tag('role', 'supporters')];
  const results = [await push(env, { ...msg, filters })];
  const ok = results.some(j => j.id);
  // keep OneSignal's answer for the last alert, so a failed delivery can be looked into
  await env.SCORES.put('alert:last', JSON.stringify({ at: new Date().toISOString(), to, pids, subs: subs.length, noPhone, results }), { expirationTtl: 30 * 86400 });
  if (!ok) return reply({ error: 'OneSignal didn\'t send it (' + (results.flatMap(j => [].concat(j.errors || [])).map(e => typeof e === 'string' ? e : JSON.stringify(e)).join('; ') || 'no reason given') + ')' }, 502);
  await env.SCORES.put(dayKey, String(sentToday + 1), { expirationTtl: 2 * 86400 });
  // 25 seconds on, ask OneSignal how delivery went and keep it with the alert, so a silent failure has a reason
  const ids = results.map(j => j.id).filter(Boolean);
  if (env.ctx) env.ctx.waitUntil((async () => {
    await new Promise(r => setTimeout(r, 25000));
    const report = [];
    for (const id of ids) {
      const get = scheme => fetch(`https://api.onesignal.com/notifications/${id}?app_id=${APP_ID}`, { headers: { Authorization: scheme + ' ' + env.ONESIGNAL_KEY } });
      let r = await get('Key'); if (r.status === 401 || r.status === 403) r = await get('Basic');
      const j = await r.json().catch(() => ({}));
      report.push({ id, status: r.status, successful: j.successful, failed: j.failed, errored: j.errored, remaining: j.remaining, received: j.received, platform: j.platform_delivery_stats, errors: j.errors });
    }
    // OneSignal's full record for each chosen player: every subscription, with its type, token and whether it's switched on
    for (const pid of pids.slice(0, 3)) {
      const r = await fetch(`https://api.onesignal.com/apps/${APP_ID}/users/by/external_id/${pid}`, { headers: { Authorization: 'Key ' + env.ONESIGNAL_KEY } });
      const u = await r.json().catch(() => null);
      report.push({ pid, status: r.status, subscriptions: ((u && u.subscriptions) || []).map(x => ({ id: x.id, type: x.type, enabled: x.enabled, notification_types: x.notification_types, token: x.token ? String(x.token).slice(0, 60) : null, sdk: x.sdk, device_os: x.device_os, device_model: x.device_model })) });
    }
    await env.SCORES.put('alert:report', JSON.stringify({ at: new Date().toISOString(), report }), { expirationTtl: 30 * 86400 });
  })().catch(e => env.SCORES.put('alert:report', JSON.stringify({ error: String(e) }))));
  return reply({ sent: true, phones: subs.length, left: ALERTS_A_DAY - sentToday - 1, warnings: results.flatMap(j => [].concat(j.errors || [])) });
}

/* ---------- the manager's admin: fixture changes and new passwords ----------
   Both wait here only until the scheduled sync has written them into the CRM (Matches / Access tabs) and rebuilt the
   app; then they're cleared. A password is never sent back out: the screen only learns that one is waiting. */
const LOGINS = ['players', 'supporters', 'manager'];
async function clubAdmin(path, body, env) {
  const role = await who(body.pw, env);
  if (!['manager', 'admin'].includes(role)) return reply({ error: 'not allowed' }, 403);
  const [fx, pwq] = await Promise.all([env.SCORES.get('fixtures', 'json'), env.SCORES.get('passwords', 'json')]);
  const F = fx || {}, P = pwq || {};
  const waiting = () => ({ fixtures: F, passwords: Object.fromEntries(Object.entries(P).map(([r, v]) => [r, { at: v.at, by: v.by, open: !v.pw }])) });
  if (path === '/admin') return reply(waiting(), 200, { 'Cache-Control': 'no-store' });

  if (path === '/fixture') {   // one game: status On / Postponed / Cancelled, kick-off "HH:MM", venue; '' leaves it as it is
    const date = String(body.date || '');
    if (!DATE_RE.test(date)) return reply({ error: 'bad request' }, 400);
    if (body.undo) { delete F[date]; await env.SCORES.put('fixtures', JSON.stringify(F)); return reply({ saved: null, ...waiting() }); }
    const status = ['', 'Scheduled', 'Postponed', 'Cancelled'].includes(body.status) ? body.status : '';
    const ko = /^([01]\d|2[0-3]):[0-5]\d$/.test(String(body.ko || '')) ? body.ko : '';
    const ground = clean(body.ground, 60), note = clean(body.note, 120);
    if (!status && !ko && !ground) return reply({ error: 'nothing to change' }, 400);
    F[date] = { status, ko, ground, note, by: role, at: new Date().toISOString() };
    await env.SCORES.put('fixtures', JSON.stringify(F));
    return reply({ saved: F[date], ...waiting() });
  }
  if (path === '/password') {   // a new password for one login; supporters may be left with none (the "I'm a supporter" button)
    const login = String(body.login || ''), pw = String(body.password || '').trim();
    if (!LOGINS.includes(login)) return reply({ error: 'bad request' }, 400);
    if (body.undo) { delete P[login]; await env.SCORES.put('passwords', JSON.stringify(P)); return reply({ saved: false, ...waiting() }); }
    const open = login === 'supporters' && !!body.open;
    if (!open && !/^[A-Za-z0-9!?.@#£$%&*+_-]{6,30}$/.test(pw)) return reply({ error: 'use 6 to 30 letters, numbers or symbols, no spaces' }, 400);
    if (!open) {   // it can't open a different login's copy of the app
      const h = await sha256(`yca:${CLUB.slug}:` + pw.toUpperCase());
      const clash = Object.entries(CLUB.hashes).some(([r, x]) => r !== login && x === h) || Object.entries(P).some(([r, v]) => r !== login && v.pw && v.pw.toUpperCase() === pw.toUpperCase());
      if (clash) return reply({ error: 'another login already uses that password' }, 400);
    }
    P[login] = { pw: open ? '' : pw, by: role, at: new Date().toISOString() };
    await env.SCORES.put('passwords', JSON.stringify(P));
    return reply({ saved: true, ...waiting() });
  }
  return reply({ error: 'not found' }, 404);
}

/* ---------- planning: availability, the manager's plan for the next games, new players and positions ----------
   Held here only until the scheduled sync has written them into the CRM; the app is then rebuilt from the CRM
   and these entries are cleared, so the CRM stays the record of everything. */
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const POS = ['GK', 'DEF', 'MID', 'ATT'];
const clean = (v, n) => String(v || '').replace(/[<>]/g, '').replace(/\s+/g, ' ').trim().slice(0, n);
const soon = d => { const t = Date.parse(d + 'T12:00:00Z'), now = Date.now(); return t > now - 2 * 86400e3 && t < now + 120 * 86400e3; };

async function planning(path, body, env) {
  const role = await who(body.pw, env);
  if (!['players', 'manager', 'admin'].includes(role)) return reply({ error: 'not allowed' }, 403);   // supporters: none of it
  const boss = ['manager', 'admin'].includes(role);
  const [avail, plan, players] = await Promise.all(['avail', 'plan', 'players'].map(k => env.SCORES.get(k, 'json')));
  const A = avail || {}, P = plan || {}, N = players || { add: [], edit: {} };
  if (path === '/planning')
    return reply(boss ? { avail: A, plan: P, players: N } : { avail: A, players: { add: N.add.map(({ pid, name }) => ({ pid, name })), edit: {} } }, 200, { 'Cache-Control': 'no-store' });

  if (path === '/avail') {   // a player (or the manager for them): can you play?
    const pid = String(body.pid || ''), date = String(body.date || ''), a = String(body.a || '');
    if (!PID_RE.test(pid) || !DATE_RE.test(date) || !soon(date) || !['Y', 'M', 'N', ''].includes(a)) return reply({ error: 'bad request' }, 400);
    A[date] = A[date] || {};
    if (!a) delete A[date][pid];
    else A[date][pid] = { a, note: clean(body.note, 80), by: role, at: new Date().toISOString() };
    await env.SCORES.put('avail', JSON.stringify(A));
    return reply({ saved: A[date][pid] || null });
  }
  if (!boss) return reply({ error: 'not allowed' }, 403);

  if (path === '/plan') {   // the manager's picks for one game: who starts, who's on the bench, captain and keeper
    const date = String(body.date || '');
    if (!DATE_RE.test(date) || !soon(date)) return reply({ error: 'bad request' }, 400);
    const roles = Object.fromEntries(Object.entries(body.roles && typeof body.roles === 'object' ? body.roles : {})
      .filter(([p, r]) => PID_RE.test(p) && ['S', 'B'].includes(r)).slice(0, 40));
    if (Object.values(roles).filter(r => r === 'S').length > 11 || Object.values(roles).filter(r => r === 'B').length > 5)
      return reply({ error: 'that is more than 11 starting or 5 subs' }, 400);
    const pick1 = v => (roles[v] ? v : '');
    P[date] = { roles, c: pick1(body.c), gk: pick1(body.gk), confirmed: !!body.confirmed, at: new Date().toISOString() };
    await env.SCORES.put('plan', JSON.stringify(P));
    return reply({ saved: P[date] });
  }
  if (path === '/player') {
    if (body.add) {   // a new player: given a stand-in ID (NEW-001) until the sync gives them their club ID in the CRM
      const first = clean(body.add.first, 20), last = clean(body.add.last, 25);
      const name = clean(body.add.name, 40) || `${first} ${last}`.trim();
      if (!NAME_RE.test(first) || !NAME_RE.test(last) || !NAME_RE.test(name)) return reply({ error: 'check the name (letters only)' }, 400);
      if (N.add.length >= 30) return reply({ error: 'too many new players waiting for the sync' }, 400);
      if (N.add.some(x => x.name.toLowerCase() === name.toLowerCase())) return reply({ error: 'that player is already waiting to be added' }, 400);
      const n = Math.max(0, ...N.add.map(x => Number(x.pid.slice(4)))) + 1;
      const rec = { pid: 'NEW-' + String(n).padStart(3, '0'), first, last, name, pos: POS.includes(body.add.pos) ? body.add.pos : '',
        pos2: POS.includes(body.add.pos2) ? body.add.pos2 : '', by: role, at: new Date().toISOString() };
      N.add.push(rec);
      await env.SCORES.put('players', JSON.stringify(N));
      return reply({ saved: rec });
    }
    const pid = String(body.pid || '');   // a change of position
    if (!PID_RE.test(pid)) return reply({ error: 'bad request' }, 400);
    const pos = POS.includes(body.pos) ? body.pos : '', pos2 = POS.includes(body.pos2) && body.pos2 !== pos ? body.pos2 : '';
    const fresh = N.add.find(x => x.pid === pid);
    if (fresh) Object.assign(fresh, { pos, pos2 });
    else N.edit[pid] = { pos, pos2, at: new Date().toISOString() };
    await env.SCORES.put('players', JSON.stringify(N));
    return reply({ saved: { pid, pos, pos2 } });
  }
  return reply({ error: 'not found' }, 404);
}

export async function hub(req, env, ctx) {
  {
    if (req.method === 'OPTIONS') return new Response(null, { headers: cors });
    env = Object.assign(Object.create(env), { IP: req.headers.get('CF-Connecting-IP') || '', ctx });
    if (req.method !== 'GET' && await lockedOut(env))
      return reply({ error: 'Too many wrong passwords. Try again in 30 minutes.' }, 429, { 'Retry-After': String(LOCK_SECS) });
    const path = new URL(req.url).pathname.replace(/^\/api/, '').replace(/\/+$/, '');
    if (path === '/score') return score(req, env);
    if (path === '/pushlog' && req.method === 'POST') {   // alerts worker on a phone: "an alert arrived" (last 20 kept, 2 days)
      const t = (await req.text()).slice(0, 1500);
      const log = (await env.SCORES.get('pushlog', 'json')) || [];
      log.unshift({ at: new Date().toISOString(), ip: env.IP, ua: (req.headers.get('User-Agent') || '').slice(0, 120), body: t });
      await env.SCORES.put('pushlog', JSON.stringify(log.slice(0, 20)), { expirationTtl: 2 * 86400 });
      return reply({ ok: true });
    }
    if ((path === '/result' && ['POST', 'DELETE'].includes(req.method)) || (path === '/results' && req.method === 'POST')) return result(req, env);
    if (path === '/test' && req.method === 'POST') {
      let body;
      try { body = await req.json(); } catch { return reply({ error: 'bad request' }, 400); }
  body = withKey(req, body);
      if ((await who(body.pw, env)) !== 'admin') return reply({ error: 'not allowed' }, 403);
      const j = await push(env, { filters: [{ field: 'tag', key: 'admin', relation: '=', value: '1' }],
        headings: { en: `${CLUB.appName} (TEST)` }, contents: { en: 'Go-between test: score alerts are working ✓' }, url: SITE, name: 'hub-test' });
      return reply({ alert: j.id ? 'sent' : 'error', detail: j.id ? undefined : j.errors });
    }
    if (['/device', '/devices', '/alert'].includes(path) && req.method === 'POST') {
      let body;
      try { body = await req.json(); } catch { return reply({ error: 'bad request' }, 400); }
      body = withKey(req, body);
      return path === '/device' ? device(body, env) : path === '/devices' ? devices(body, env) : alert(body, env);
    }
    if (['/planning', '/avail', '/plan', '/player'].includes(path) && req.method === 'POST') {
      let body;
      try { body = await req.json(); } catch { return reply({ error: 'bad request' }, 400); }
      return planning(path, withKey(req, body), env);
    }
    if (['/admin', '/fixture', '/password'].includes(path) && req.method === 'POST') {
      let body;
      try { body = await req.json(); } catch { return reply({ error: 'bad request' }, 400); }
      return clubAdmin(path, withKey(req, body), env);
    }
    if (path === '/subs' && req.method === 'POST') {
      let body;
      try { body = await req.json(); } catch { return reply({ error: 'bad request' }, 400); }
  body = withKey(req, body);
      return subs(body, env);
    }
    return reply({ error: 'not found' }, 404);
  }
}
