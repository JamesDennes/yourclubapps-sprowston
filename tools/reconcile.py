"""Reconciliation: does the live app show exactly what the sheet holds?

  python3 tools/reconcile.py clubs/spr sheet.json [--today YYYY-MM-DD]

Downloads the app that is actually live on Cloudflare, unlocks its data with the manager password from the sheet,
rebuilds the data from the sheet the same way the sync does, and lists every difference in plain words.
Also lists results still waiting in the hub (submitted in the app, not yet in the sheet).
Exit code 0 = they match, 1 = differences found.
"""
import argparse, json, os, re, sys
from datetime import date
sys.path.insert(0, os.path.dirname(__file__))
import cf, sheet as sh, build_data as bd, vault


def diff(a, b, path=""):
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a: out.append(f"{path}{k}: in the sheet, not in the app")
            elif k not in b: out.append(f"{path}{k}: in the app, not in the sheet")
            else: out += diff(a[k], b[k], f"{path}{k}.")
    elif isinstance(a, list) and isinstance(b, list) and path.rstrip(".") in ("results", "fixtures"):
        ka = {x.get("date"): x for x in a}; kb = {x.get("date"): x for x in b}
        for d in sorted(set(ka) | set(kb)):
            if d not in ka: out.append(f"{path}{d}: in the sheet, not in the app")
            elif d not in kb: out.append(f"{path}{d}: in the app, not in the sheet")
            else: out += diff(ka[d], kb[d], f"{path}{d}.")
    elif a != b:
        out.append(f"{path.rstrip('.')}: app has {json.dumps(a, ensure_ascii=False)[:120]}, sheet has {json.dumps(b, ensure_ascii=False)[:120]}")
    return out


def main():
    a = argparse.ArgumentParser()
    a.add_argument("club_dir"); a.add_argument("sheet"); a.add_argument("--today", default=date.today().isoformat())
    args = a.parse_args()
    cfg = json.load(open(os.path.join(args.club_dir, "club.json")))
    data = sh.load(args.sheet)
    conf = bd.settings(data, cfg, args.today)
    want = bd.master(data, cfg, args.today, conf)
    pw = bd.passwords(data, cfg)

    files = cf.deployed_files(cfg)
    page = next((v for k, v in files.items() if k.endswith("index.html")), None)
    worker = next((v for k, v in files.items() if k.endswith("worker.js")), b"").decode(errors="replace")
    if page is None: raise SystemExit("couldn't find the app page in the live Worker")
    try:
        live = vault.from_page(page.decode("utf-8"), pw["manager"]); live.pop("role", None)
    except ValueError:
        print("MISMATCH: the manager password in the sheet doesn't open the live app (passwords changed since the last build?)")
        sys.exit(1)
    problems = diff(live, want)
    fp = re.search(r"DATA_FINGERPRINT=(\w+)", worker)
    pending = cf.kv_get(cfg, "results") or {}
    report = {"club": cfg["id"], "checked": args.today, "live_build": fp.group(1) if fp else None,
              "sheet_fingerprint": vault.fingerprint(want), "differences": problems,
              "waiting_in_hub": [f"{r['date']} {r['opponent']} {r['score']}" for r in pending.values()]}
    print(json.dumps(report, indent=1, ensure_ascii=False))
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
