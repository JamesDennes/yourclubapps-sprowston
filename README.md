# yourclubapps-sprowston
Club app for Sprowston First team

## Hosting (Cloudflare)

Served by the Cloudflare Worker `yourclubapps-sprowston`, which has every app file packed into it.
To publish a change: `python3 deploy/build_worker.py`, then `cd deploy/.build && npx wrangler deploy --config wrangler.toml`.

Logins for now (not case-sensitive): players `AdminPlayer`, supporters `AdminSupporter`, manager `AdminManager`, admin `Admin`.
