"""Planning the manager and players did in the app (held by the club's hub until it's in the CRM):
availability ("can you play?"), the manager's plan for the next games (who starts, who's on the bench,
captain, keeper, confirmed), players the manager added, and position changes.

  python3 tools/planning.py pending clubs/spr                      -> pending.json (what's waiting), printed
  python3 tools/planning.py plan clubs/spr sheet.json pending.json  -> the exact CRM writes, as JSON:
        {"updates": [{"range": "Availability!E7", "values": [[...]]}, ...],   write each with update_values
         "append":  [{"tab": "Players", "range": "Players!A81:W81", "values": [[...]]}, ...],   write each range
         "ids":     {"NEW-001": "SPR-080"},                                  new players' club IDs
         "notes":   ["..."]}                                                 anything a person should look at
  python3 tools/planning.py done clubs/spr sheet.json               -> removes from the hub everything the CRM now holds
                                                                       (compares values, so a change made since stays)
Rows are matched by Player ID (and match date). Once a row is in the CRM it's the record: nobody edits it by hand,
and the app is rebuilt from it.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import cf, sheet as sh
from results import letter, headers, hcol

ROW1 = 2
POS_WORD = {"GK": "Keeper", "DEF": "Defence", "MID": "Midfield", "ATT": "Attack"}
A_WORD = {"Y": "Yes", "M": "Maybe", "N": "No"}
ROLE_WORD = {"S": "Start", "B": "Sub"}


def cell(r, i):
    return str(r[i]).strip() if i < len(r) and r[i] is not None else ""


def first_free(rows, ci):
    """The row after the last one with a Club ID (tabs are padded with checkbox rows, so the raw length is no guide)."""
    used = [i for i, r in enumerate(rows) if cell(r, ci)]
    return ROW1 + (used[-1] + 1 if used else 0)


def pending(cfg):
    return {k: cf.kv_get(cfg, k) or d for k, d in (("avail", {}), ("plan", {}), ("players", {"add": [], "edit": {}}))}


def next_ids(raw, cid, n):
    head = headers(raw, "Players")
    nums = [int(cell(r, hcol(head, "Player ID")).split("-")[1]) for r in raw["Players"][1:]
            if cell(r, hcol(head, "Club ID")).upper() == cid and cell(r, hcol(head, "Player ID")).count("-") == 1
            and cell(r, hcol(head, "Player ID")).split("-")[1].isdigit()]
    start = max(nums, default=0) + 1
    return [f"{cid}-{i:03d}" for i in range(start, start + n)]


def want_rows(pend, ids):
    """(date, pid) -> what the Availability row should say, from the hub's availability and plans."""
    out = {}
    for d, by in pend["avail"].items():
        for pid, a in by.items():
            out.setdefault((d, ids.get(pid, pid)), {})["avail"] = a
    for d, p in pend["plan"].items():
        for pid, r in p["roles"].items():
            out.setdefault((d, ids.get(pid, pid)), {})["role"] = r
        out.setdefault(("__plan__", d), {})["plan"] = {**p, "roles": {ids.get(k, k): v for k, v in p["roles"].items()},
                                                       "c": ids.get(p.get("c", ""), p.get("c", "")), "gk": ids.get(p.get("gk", ""), p.get("gk", ""))}
    return out


def plan(cfg, raw, pend):
    cid = cfg["id"]
    out = {"updates": [], "append": [], "ids": {}, "notes": []}
    ph, ah = headers(raw, "Players"), headers(raw, "Availability")
    prow, arow = raw["Players"][1:], raw["Availability"][1:]
    pcol = lambda *n: hcol(ph, *n)
    acol = lambda *n: hcol(ah, *n)
    names = {cell(r, pcol("Name in app")).lower(): cell(r, pcol("Player ID")) for r in prow if cell(r, pcol("Club ID")).upper() == cid}
    where = {cell(r, pcol("Player ID")): ROW1 + i for i, r in enumerate(prow) if cell(r, pcol("Club ID")).upper() == cid}

    # new players: the next club IDs, at the first free rows of Players (a name already there is matched, not added twice)
    adds = [x for x in pend["players"].get("add", [])]
    fresh = [x for x in adds if x["name"].lower() not in names]
    for x in adds:
        if x["name"].lower() in names:
            out["ids"][x["pid"]] = names[x["name"].lower()]
            out["notes"].append(f"{x['name']} is already on the Players tab as {names[x['name'].lower()]}; not added again")
    nxt = first_free(prow, pcol("Club ID"))
    for x, new_id in zip(fresh, next_ids(raw, cid, len(fresh))):
        out["ids"][x["pid"]] = new_id
        r = [""] * len(ph)
        for n, v in (("Club ID", cid), ("Player ID", new_id), ("First name", x["first"]), ("Surname", x["last"]),
                     ("Name in app", x["name"]), ("Position", POS_WORD.get(x.get("pos"), "")),
                     ("Second position", POS_WORD.get(x.get("pos2"), "")), ("Status", "Active")):
            r[pcol(n)] = v
        out["append"].append({"tab": "Players", "range": f"Players!A{nxt}:{letter(len(ph) - 1)}{nxt}", "values": [r]})
        nxt += 1
    # position changes
    for pid, e in pend["players"].get("edit", {}).items():
        if pid not in where: out["notes"].append(f"position change for {pid}, who isn't on the Players tab"); continue
        for n, k in (("Position", "pos"), ("Second position", "pos2")):
            out["updates"].append({"range": f"Players!{letter(pcol(n))}{where[pid]}", "values": [[POS_WORD.get(e.get(k), "")]]})

    # availability and plans: one row per game per player, matched by Player ID (or name, for rows typed before IDs)
    ids = out["ids"]
    name_of = {v: k for k, v in names.items()}
    name_of.update({ids[x["pid"]]: x["name"] for x in adds})
    proper = {cell(r, pcol("Player ID")): cell(r, pcol("Name in app")) for r in prow if cell(r, pcol("Club ID")).upper() == cid}
    proper.update({ids[x["pid"]]: x["name"] for x in adds})
    have = {}
    for i, r in enumerate(arow):
        if cell(r, acol("Club ID")).upper() != cid: continue
        d = sh.iso(cell(r, acol("Match date")))
        pid = cell(r, acol("Player ID")) or names.get(cell(r, acol("Player")).lower(), "")
        if d and pid: have[(d, pid)] = (ROW1 + i, r)
    want = want_rows(pend, ids)
    plans = {k[1]: v["plan"] for k, v in want.items() if k[0] == "__plan__"}
    # a player taken out of a plan: their row's Role, Picked and Tag are cleared
    for (d, pid), (n, r) in have.items():
        if d in plans and pid not in plans[d]["roles"] and (cell(r, acol("Role")) or sh.yes(cell(r, acol("Picked")))):
            want.setdefault((d, pid), {})["role"] = ""
    nxt = first_free(arow, acol("Club ID"))
    width = len(ah)
    for (d, pid), w in sorted((k, v) for k, v in want.items() if k[0] != "__plan__"):
        if pid.startswith("NEW-"): out["notes"].append(f"{d}: {pid} has no club ID yet; skipped"); continue
        p = plans.get(d)
        vals = {}
        if "avail" in w:
            vals["Available"] = A_WORD.get(w["avail"]["a"], ""); vals["Note"] = w["avail"].get("note", "")
        if p is not None:
            role = p["roles"].get(pid, "")
            vals["Role"] = ROLE_WORD.get(role, "")
            vals["Picked"] = bool(role) and bool(p.get("confirmed"))
            vals["Tag"] = ", ".join(t for t, on in (("C", p.get("c") == pid), ("GK", p.get("gk") == pid)) if on and role)
        if (d, pid) in have:
            n, r = have[(d, pid)]
            for k, v in vals.items():
                if cell(r, acol(k)) != (("TRUE" if v else "FALSE") if isinstance(v, bool) else v):
                    out["updates"].append({"range": f"Availability!{letter(acol(k))}{n}", "values": [[v]]})
            if not cell(r, acol("Player ID")):
                out["updates"].append({"range": f"Availability!{letter(acol('Player ID'))}{n}", "values": [[pid]]})
        else:
            r = [None] * width   # None: leave the cell alone (the auto columns keep their formulas)
            r[acol("Club ID")], r[acol("Match date")], r[acol("Player ID")] = cid, d, pid
            r[acol("Player")] = proper.get(pid, name_of.get(pid, ""))
            for k, v in vals.items(): r[acol(k)] = v
            if r[acol("Picked")] is None: r[acol("Picked")] = False
            out["append"].append({"tab": "Availability", "range": f"Availability!A{nxt}:{letter(width - 1)}{nxt}", "values": [r]})
            nxt += 1
    return out


def done(cfg, raw, pend):
    """What the CRM now holds, compared value by value, comes out of the hub."""
    cid = cfg["id"]
    players = sh.for_club(sh.table(raw["Players"]), cid)
    by_name = {sh.col(p, "Name in app").lower(): p for p in players}
    by_id = {sh.col(p, "Player ID"): p for p in players}
    word_pos = {v.lower(): k for k, v in POS_WORD.items()}
    ids = {x["pid"]: sh.col(by_name[x["name"].lower()], "Player ID") for x in pend["players"].get("add", []) if x["name"].lower() in by_name}
    rows = {}
    for r in sh.for_club(sh.table(raw["Availability"]), cid):
        d = sh.iso(sh.col(r, "Match date"))
        pid = sh.col(r, "Player ID") or sh.col(by_name.get(sh.col(r, "Player").lower(), {}), "Player ID")
        if d and pid: rows[(d, pid)] = r
    removed = {"avail": [], "plan": [], "add": [], "edit": []}
    for d, by in list(pend["avail"].items()):
        for pid, a in list(by.items()):
            r = rows.get((d, ids.get(pid, pid)))
            if r and sh.col(r, "Available").lower() == A_WORD[a["a"]].lower() and sh.col(r, "Note") == a.get("note", ""):
                del by[pid]; removed["avail"].append(f"{d} {pid}")
        if not by: del pend["avail"][d]
    for d, p in list(pend["plan"].items()):
        roles = {ids.get(k, k): v for k, v in p["roles"].items()}
        crm = {pid: r for (dd, pid), r in rows.items() if dd == d and sh.col(r, "Role")}
        same = set(crm) == set(roles) and all(ROLE_WORD[roles[pid]] == sh.col(crm[pid], "Role") and
                                             sh.yes(sh.col(crm[pid], "Picked")) == bool(p.get("confirmed")) for pid in roles)
        tagged = lambda t: next((pid for pid, r in crm.items() if t in [x.strip() for x in sh.col(r, "Tag").upper().split(",")]), "")
        if same and tagged("C") == ids.get(p.get("c", ""), p.get("c", "")) and tagged("GK") == ids.get(p.get("gk", ""), p.get("gk", "")):
            del pend["plan"][d]; removed["plan"].append(d)
    keep = []
    for x in pend["players"].get("add", []):
        if x["name"].lower() in by_name: removed["add"].append(f"{x['pid']} -> {ids[x['pid']]} {x['name']}")
        else: keep.append(x)
    pend["players"]["add"] = keep
    for pid, e in list(pend["players"].get("edit", {}).items()):
        p = by_id.get(pid)
        if p and word_pos.get(sh.col(p, "Position").lower(), "") == e.get("pos", "") and word_pos.get(sh.col(p, "Second position").lower(), "") == e.get("pos2", ""):
            del pend["players"]["edit"][pid]; removed["edit"].append(pid)
    return removed, pend


if __name__ == "__main__":
    cmd, club_dir = sys.argv[1], sys.argv[2]
    cfg = json.load(open(os.path.join(club_dir, "club.json")))
    if cmd == "pending":
        print(json.dumps(pending(cfg), indent=1, ensure_ascii=False))
    elif cmd == "plan":
        raw = json.load(open(sys.argv[3], encoding="utf-8"))
        print(json.dumps(plan(cfg, raw, json.load(open(sys.argv[4], encoding="utf-8"))), indent=1, ensure_ascii=False))
    elif cmd == "done":
        raw = json.load(open(sys.argv[3], encoding="utf-8"))
        before = pending(cfg)
        removed, after = done(cfg, raw, json.loads(json.dumps(before)))
        for k in ("avail", "plan", "players"):
            if after[k] != before[k]: cf.kv_put(cfg, k, after[k])
        print(json.dumps({"removed_from_hub": removed, "still_waiting": after}, ensure_ascii=False))
    else:
        raise SystemExit(__doc__)
