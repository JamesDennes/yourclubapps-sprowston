# Scheduled tasks: to set up once the app is finished

James will set all of these up together at the end, so they're organised as one set. Until then, nothing here runs.
Add to this list as features need syncing.

| Task | What it does | Suggested timing | Tools |
|---|---|---|---|
| CRM sync | Results, availability, squad plans, new players and positions, fixture changes and new passwords: hub → CRM, then export, build, deploy, reconcile, then clear the hub (`done`). Steps in CLAUDE.md, "App → CRM". | Nightly | `tools/results.py`, `tools/planning.py`, `tools/clubadmin.py`, `tools/build.py`, `tools/reconcile.py` |
| Devices → CRM | App on phone / alerts on / last seen into the Players tab. | Nightly, with the CRM sync | `tools/devices.py` |

Until the CRM sync runs, anything entered in the app waits in the hub (Cloudflare KV) and is not yet in the CRM.
Run the sync by hand when needed.
