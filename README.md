# YourClubApps

One app, many clubs. Every club gets the same page; its name, colours, crest, league, data and membership tier come from the YourClubApps CRM Google Sheet. Sprowston (club `SPR`) is the first.

Live: https://sprowston.yourclubapps.co.uk (also https://yourclubapps-sprowston.ludhamfc.workers.dev; Cloudflare Worker `yourclubapps-sprowston`, every file packed into it).

## Layout

- `app/`: the page template (`index.html`, `sw.js`, manifest, push worker) with `{{TOKENS}}` for club details.
- `hub/hub.js`: results/live-score API, served by each club's Worker under `/api/`.
- `clubs/<id>/`: one folder per club. `club.json` holds the club's address (`site`: a yourclubapps.co.uk subdomain, attached to its Worker on deploy), Cloudflare/Sheet ids, plus the crest, icons, splash screens and install screenshots.
- `tools/`: the build and sync scripts.

## The Sheet is the source of truth

The app is rebuilt from the Sheet every time; nothing is edited in the app directly.

1. Save the Sheet's tabs (ranges in `tools/sheet.py` `RANGES`) to a JSON file, as the Google Sheets connector's `get_values` returns them.
2. `python3 tools/build.py clubs/spr sheet.json` builds into `deploy/.build/`.
3. `cd deploy/.build && npx wrangler deploy --config wrangler.toml` deploys it.
4. `python3 tools/reconcile.py clubs/spr sheet.json` downloads the live app, opens it and lists every difference from the Sheet (exit 1 if any).

Phones check in with the hub (who they are, app on the home screen, alerts on). `tools/devices.py` turns that into the Players tab's App on phone / Alerts on / Phones / Last seen columns; managers see the same on the Squad & alerts screen and send alerts by player.

Results the manager submits in the app wait in the club's hub. `tools/results.py pending|plan|done` lists them, turns them into exact Sheet edits, and clears them once the Sheet has them.

Membership tier (Clubs tab) × the Tiers tab decides which features a club's app unlocks.

Logins for now (not case-sensitive): players `AdminPlayer`, supporters `AdminSupporter`, manager `AdminManager`, admin `Admin`.
