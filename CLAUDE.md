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
