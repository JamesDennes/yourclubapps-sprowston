"""What the manager (or a helper on the manager login) changed on the app's Club admin page, held by the club's hub
until it's in the CRM: fixture changes (postponed / cancelled, new kick-off, new venue) and new passwords.

  python3 tools/clubadmin.py pending clubs/spr                 -> what's waiting (passwords shown as ****)
  python3 tools/clubadmin.py plan clubs/spr sheet.json          -> the exact CRM writes, as JSON:
        {"updates": [{"range": "Matches!L3", "values": [["Postponed"]]}, ...],   write each with update_values
         "notes":   ["..."]}                                                     anything a person should look at
     The plan holds new passwords in clear (they go into the Access tab): keep it in the scratchpad, never the repo.
  python3 tools/clubadmin.py done clubs/spr sheet.json          -> removes from the hub everything the CRM now holds
Run "done" only after the rebuild is deployed: until then the old passwords are the ones that open the app.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import cf, sheet as sh
from results import letter, headers, hcol

ROW1 = 2


def cell(r, i):
    return str(r[i]).strip() if i < len(r) and r[i] is not None else ""


def pending(cfg):
    return {"fixtures": cf.kv_get(cfg, "fixtures") or {}, "passwords": cf.kv_get(cfg, "passwords") or {}}


def masked(p):
    return {"fixtures": p["fixtures"], "passwords": {r: {**v, "pw": "****" if v.get("pw") else "(none: I'm a supporter button)"} for r, v in p["passwords"].items()}}


def match_rows(raw, cid):
    head = headers(raw, "Matches")
    out = {}
    for i, r in enumerate(raw["Matches"][1:]):
        if cell(r, hcol(head, "Club ID")).upper() == cid:
            d = sh.iso(cell(r, hcol(head, "Date")))
            if d: out.setdefault(d, []).append((ROW1 + i, r))
    return head, out


def access_rows(raw, cid):
    head = headers(raw, "Access")
    return head, {cell(r, hcol(head, "Login")).lower(): (ROW1 + i, r) for i, r in enumerate(raw["Access"][1:])
                  if cell(r, hcol(head, "Club ID")).upper() == cid}


def plan(cfg, raw, pend):
    cid, updates, notes = cfg["id"], [], []
    head, rows = match_rows(raw, cid)
    c_st, c_ko, c_gr, c_sum = hcol(head, "Status"), hcol(head, "Kick-off"), hcol(head, "Ground"), hcol(head, "Summary")
    for d, w in sorted(pend["fixtures"].items()):
        hits = rows.get(d, [])
        if len(hits) != 1:
            notes.append(f"Fixture change for {d}: {'no game' if not hits else 'more than one game'} on that date in Matches, left alone"); continue
        n, r = hits[0]
        if w.get("status"): updates.append({"range": f"Matches!{letter(c_st)}{n}", "values": [[w["status"]]]})
        if w.get("ko"): updates.append({"range": f"Matches!{letter(c_ko)}{n}", "values": [[w["ko"]]]})
        if w.get("ground"): updates.append({"range": f"Matches!{letter(c_gr)}{n}", "values": [[w["ground"]]]})
        if w.get("note") and w.get("status") in ("Postponed", "Cancelled") and c_sum is not None:
            updates.append({"range": f"Matches!{letter(c_sum)}{n}", "values": [[w["note"]]]})
    head, acc = access_rows(raw, cid)
    c_pw = hcol(head, "Password")
    for login, v in sorted(pend["passwords"].items()):
        if login not in acc: notes.append(f"No '{login}' row in Access for {cid}: password change left alone"); continue
        updates.append({"range": f"Access!{letter(c_pw)}{acc[login][0]}", "values": [[v.get("pw", "")]]})
        notes.append(f"{login} password changes at this rebuild (set by {v.get('by')} {v.get('at', '')[:16]})"
                     + (": supporters get the \"I'm a supporter\" button, no password" if not v.get("pw") else ""))
    return {"updates": updates, "notes": notes}


def done(cfg, raw, pend):
    cid, removed = cfg["id"], {"fixtures": [], "passwords": []}
    head, rows = match_rows(raw, cid)
    for d, w in list(pend["fixtures"].items()):
        hits = rows.get(d, [])
        if len(hits) != 1: continue
        r = hits[0][1]
        ok = (not w.get("status") or cell(r, hcol(head, "Status")).lower() == w["status"].lower()) \
            and (not w.get("ko") or sh.hhmm(cell(r, hcol(head, "Kick-off"))) == w["ko"]) \
            and (not w.get("ground") or cell(r, hcol(head, "Ground")) == w["ground"])
        if ok: del pend["fixtures"][d]; removed["fixtures"].append(d)
    head, acc = access_rows(raw, cid)
    for login, v in list(pend["passwords"].items()):
        if login in acc and cell(acc[login][1], hcol(head, "Password")) == v.get("pw", ""):
            del pend["passwords"][login]; removed["passwords"].append(login)
    return removed, pend


if __name__ == "__main__":
    cmd, club_dir = sys.argv[1], sys.argv[2]
    cfg = json.load(open(os.path.join(club_dir, "club.json")))
    if cmd == "pending":
        print(json.dumps(masked(pending(cfg)), indent=1, ensure_ascii=False))
    elif cmd == "plan":
        raw = json.load(open(sys.argv[3], encoding="utf-8"))
        print(json.dumps(plan(cfg, raw, pending(cfg)), indent=1, ensure_ascii=False))
    elif cmd == "done":
        raw = json.load(open(sys.argv[3], encoding="utf-8"))
        before = pending(cfg)
        removed, after = done(cfg, raw, json.loads(json.dumps(before)))
        for k in ("fixtures", "passwords"):
            if after[k] != before[k]: cf.kv_put(cfg, k, after[k])
        print(json.dumps({"removed_from_hub": removed, "still_waiting": masked(after)}, ensure_ascii=False))
    else:
        raise SystemExit(__doc__)
