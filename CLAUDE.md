# Working on YourClubApps

## Every change: re-export the CRM first

The Google Sheet "YourClubApps CRM" is the source of truth. Before **every** build and deploy, whatever the change
(code, design, data), export every tab afresh. Never reuse an earlier `sheet.json` or a seed file.

1. Read each range in `tools/sheet.py` → `RANGES` with the Google Sheets connector (`get_values`), all of them.
2. Save them as one JSON file `{"<Tab>": values, ...}` in the scratchpad, never in the repo (it holds
   passwords and contact details).
3. `python3 tools/build.py clubs/<club> <that file>`. The build refuses an export older than 30 minutes.
4. Deploy, then `python3 tools/reconcile.py clubs/<club> <that file>` must report no differences.

## Other rules

- Readable app data and Sheet exports stay out of the repo.
- Players' personal details never go to outside services.

## App → CRM (the scheduled sync)

What people enter in the app waits in the club hub (Cloudflare KV) until the sync writes it into the CRM. After that
the CRM row is the record: nobody edits it by hand, and the app is rebuilt from it (so anything tampered with in the
app is put back by the next build).

1. Export the CRM (above).
2. `python3 tools/results.py pending clubs/<club>`, `python3 tools/planning.py pending clubs/<club>` and
   `python3 tools/clubadmin.py pending clubs/<club>` → save each to the scratchpad. Nothing waiting: stop.
3. `python3 tools/results.py plan ...`, `python3 tools/planning.py plan clubs/<club> <sheet.json> <pending.json>` and
   `python3 tools/clubadmin.py plan clubs/<club> <sheet.json>` (fixture changes and new passwords: its output holds
   passwords, so scratchpad only),
   then write every `updates` / `append` range with the Sheets connector. Cells given as null are left alone (the
   auto columns keep their formulas). Read out any `notes`.
4. Export the CRM again, build, deploy, reconcile.
5. Only then `python3 tools/results.py done ...`, `python3 tools/planning.py done clubs/<club> <sheet.json>` and
   `python3 tools/clubadmin.py done clubs/<club> <sheet.json>`:
   they remove from the hub only what the CRM now holds, value for value.

Planning lives in the Availability tab (one row per game per player: Available?, Note, Role Start / Sub, Picked =
the manager confirmed, Tag C / GK) and the Players tab (Position, Second position; new players get the next club ID).

## Logins

Access tab, one password per login. Supporters' password left blank: the login page shows "I'm a supporter" and
supporters get in without one, so their copy of the app is open to anyone. It never holds fines, availability or
the manager's plan (`vault.PLAYERS_ONLY`), and the hub refuses supporters everything but reading scores.
The manager's Club admin page (manager password, so helpers can use it too) never shows passwords: a new one waits
in the hub (`passwords`) until the sync writes it into Access, then is deleted. Fixture changes wait in `fixtures`.
A player leaving: Status "Left" in Players. Change the players password too only if they shouldn't see team stuff.
