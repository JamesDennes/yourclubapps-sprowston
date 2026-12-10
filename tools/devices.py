"""Who has the app and alerts, from the phones' check-ins in the club's hub, as edits for the Players tab.

    python3 tools/devices.py clubs/spr sheet.json   -> JSON: {"writes": [{"range", "values"}], "summary": {...}}

Each player row gets: App on phone, Alerts on, Phones, Last seen. The columns are found by heading (added at the end of the
headings if missing). The phones themselves stay in the hub; only these four facts go into the sheet.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
from sheet import col
from cf import kv_keys, kv_get

COLS = ["App on phone", "Alerts on", "Phones", "Last seen"]


def letter(i):
    s = ""
    i += 1
    while i: i, r = divmod(i - 1, 26); s = chr(65 + r) + s
    return s


def plan(cfg, raw_players, devices):
    head = [str(h).strip() for h in raw_players[0]]
    writes = []
    idx = {}
    for c in COLS:
        if c not in head:
            head.append(c)
            writes.append({"range": f"Players!{letter(len(head) - 1)}1", "values": [[c]]})
        idx[c] = head.index(c)
    by = {}
    for d in devices:
        if not d.get("pid"): continue
        b = by.setdefault(d["pid"], {"app": False, "alerts": False, "phones": 0, "last": ""})
        b["phones"] += 1; b["app"] |= bool(d.get("installed")); b["alerts"] |= bool(d.get("alerts"))
        b["last"] = max(b["last"], d.get("last", ""))
    pid_col = head.index("Player ID")
    first, last = min(idx.values()), max(idx.values())
    assert last - first == len(COLS) - 1, "the four columns need to sit side by side"
    rows = []
    for r in raw_players[1:]:
        r = list(r) + [""] * (len(head) - len(r))
        if str(r[0]).strip().upper() != cfg["id"] or not str(r[pid_col]).strip():
            rows.append([r[first + k] if first + k < len(r) else "" for k in range(len(COLS))])   # leave other clubs' rows as they are
            continue
        b = by.get(str(r[pid_col]).strip())
        rows.append(["Not signed in", "", "", ""] if not b else
                    ["Yes" if b["app"] else "No", "Yes" if b["alerts"] else "No", b["phones"], b["last"][:10]])
    writes.append({"range": f"Players!{letter(first)}2:{letter(last)}{len(raw_players)}", "values": rows})
    summary = {"players": sum(1 for r in raw_players[1:] if r and str(r[0]).strip().upper() == cfg["id"]),
               "signed_in": len(by), "app": sum(b["app"] for b in by.values()), "alerts": sum(b["alerts"] for b in by.values()),
               "phones_without_a_name": sum(1 for d in devices if not d.get("pid"))}
    return {"writes": writes, "summary": summary}


if __name__ == "__main__":
    cfg = json.load(open(os.path.join(sys.argv[1], "club.json")))
    raw = json.load(open(sys.argv[2], encoding="utf-8"))["Players"]
    devs = [kv_get(cfg, k) for k in kv_keys(cfg, "dev:")]
    print(json.dumps(plan(cfg, raw, [d for d in devs if d]), indent=1))
