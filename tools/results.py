"""Results the manager submitted in the app (held by the club's hub until they're in the sheet).

  python3 tools/results.py pending clubs/spr                     -> pending.json (what's waiting), printed
  python3 tools/results.py plan clubs/spr sheet.json pending.json -> the exact sheet writes, as JSON:
        {"updates": [{"range": "Matches!L5", "values": [[...]]}, ...],     write each with update_values
         "append":  {"tab": "Player_Match", "start_row": N, "values": [...]},  write at that row
         "clear":   ["Player_Match!A40:H52", ...],                           old rows for a corrected game: blank them first
         "notes":   ["..."]}                                                 anything a person should look at
  python3 tools/results.py done clubs/spr sheet.json               -> removes from the hub each result the sheet now holds
                                                                      (same date, Played, same score); prints what it removed
"""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
import cf, sheet as sh

RAW_RANGE_ROW1 = 2   # sheet data starts on row 2


def letter(i):
    s = ""
    i += 1
    while i: i, r = divmod(i - 1, 26); s = chr(65 + r) + s
    return s


def headers(raw, tab):
    return [str(h).strip() for h in raw[tab][0]]


def hcol(head, *names):
    for n in names:
        for i, h in enumerate(head):
            if h.lower() == n.lower(): return i
        for i, h in enumerate(head):
            if h.lower().startswith(n.lower()): return i
    raise SystemExit(f"no column {names} in {head}")


def plan(cfg, raw, pending):
    cid, out = cfg["id"], {"updates": [], "append": None, "clear": [], "notes": []}
    clubs = sh.for_club(sh.table(raw["Clubs"]), cid)
    season = sh.col(clubs[0], "Current season")
    mh, ph = headers(raw, "Matches"), headers(raw, "Player_Match")
    mrows, prows = raw["Matches"][1:], raw["Player_Match"][1:]
    cell = lambda r, i: str(r[i]).strip() if i < len(r) and r[i] is not None else ""
    # append after the last row that has a Club ID (the tab is padded with checkbox rows, so its length is no guide)
    used = [i for i, r in enumerate(prows) if cell(r, hcol(ph, "Club ID"))]
    next_p = RAW_RANGE_ROW1 + (used[-1] + 1 if used else 0)
    append = []
    used_m = [i for i, r in enumerate(mrows) if cell(r, hcol(mh, "Club ID"))]
    next_m = RAW_RANGE_ROW1 + (used_m[-1] + 1 if used_m else 0)
    for res in sorted(pending, key=lambda r: r["date"]):
        d = res["date"]
        us, them = res["score"].split("-")
        # the game's row in Matches (add one if the game isn't in the sheet)
        idx = [i for i, r in enumerate(mrows) if cell(r, hcol(mh, "Club ID")).upper() == cid and sh.iso(cell(r, hcol(mh, "Date"))) == d]
        if len(idx) > 1: out["notes"].append(f"{d}: more than one Matches row for this date; used the first"); idx = idx[:1]
        if idx:
            row = RAW_RANGE_ROW1 + idx[0]
            have_opp = cell(mrows[idx[0]], hcol(mh, "Opponent"))
            if have_opp and have_opp.lower() != res["opponent"].lower():
                out["notes"].append(f"{d}: the app says {res['opponent']}, the sheet says {have_opp}; kept the sheet's name")
        else:
            row = next_m; next_m += 1
            out["notes"].append(f"{d}: {res['opponent']} wasn't in Matches, so a row was added")
            for name, v in (("Club ID", cid), ("Season", season), ("Date", d), ("Opponent", res["opponent"]), ("H / A", res["homeAway"]), ("Competition", "Cup" if "(Cup)" in res["opponent"] else "League")):
                out["updates"].append({"range": f"Matches!{letter(hcol(mh, name))}{row}", "values": [[v]]})
        for name, v in (("Status", "Played"), ("Goals for", int(us)), ("Goals against", int(them)),
                        ("Man of the Match", res.get("motm", "")), ("Supporters' Player", res.get("supporters", ""))):
            out["updates"].append({"range": f"Matches!{letter(hcol(mh, name))}{row}", "values": [[v]]})
        # player rows: a resubmitted game replaces what the sheet had for it
        old = [RAW_RANGE_ROW1 + i for i, r in enumerate(prows)
               if cell(r, hcol(ph, "Club ID")).upper() == cid and sh.iso(cell(r, hcol(ph, "Match date"))) == d]
        if old:
            out["clear"] += [f"Player_Match!A{n}:{letter(len(ph) - 1)}{n}" for n in old]
            out["notes"].append(f"{d}: replaced {len(old)} player rows the sheet already had for this game")
        for n in res.get("squad", []):
            name = re.sub(r"\s*\([^)]*\)", "", n).strip()
            tag = (re.findall(r"\(([^)]*)\)", n) or [""])[0]
            r = [""] * 8
            r[hcol(ph, "Club ID")], r[hcol(ph, "Season")], r[hcol(ph, "Match date")] = cid, season, d
            r[hcol(ph, "Player")], r[hcol(ph, "Tag")], r[hcol(ph, "Played")] = name, tag, True
            r[hcol(ph, "Goals")] = res.get("goals", {}).get(name, "") or ""
            r[hcol(ph, "Assists")] = res.get("assists", {}).get(name, "") or ""
            append.append(r)
        players = {sh.col(p, "Name in app") for p in sh.for_club(sh.table(raw["Players"]), cid)}
        new = [re.sub(r"\s*\([^)]*\)", "", n).strip() for n in res.get("squad", [])]
        for n in new:
            if n not in players: out["notes"].append(f"{d}: {n} played but isn't on the Players tab (add them, or fix the name)")
    if append: out["append"] = {"tab": "Player_Match", "start_row": next_p, "range": f"Player_Match!A{next_p}:H{next_p + len(append) - 1}", "values": append}
    return out


def in_sheet(cfg, raw, res):
    for m in sh.for_club(sh.table(raw["Matches"]), cfg["id"]):
        if sh.iso(sh.col(m, "Date")) == res["date"] and sh.col(m, "Status").lower() == "played" \
           and f"{sh.num(sh.col(m, 'Goals for'))}-{sh.num(sh.col(m, 'Goals against'))}" == res["score"]:
            return True
    return False


if __name__ == "__main__":
    cmd, club_dir = sys.argv[1], sys.argv[2]
    cfg = json.load(open(os.path.join(club_dir, "club.json")))
    if cmd == "pending":
        allr = cf.kv_get(cfg, "results") or {}
        print(json.dumps(list(allr.values()), indent=1, ensure_ascii=False))
    elif cmd == "plan":
        raw = json.load(open(sys.argv[3], encoding="utf-8"))
        pending = json.load(open(sys.argv[4], encoding="utf-8"))
        print(json.dumps(plan(cfg, raw, pending), indent=1, ensure_ascii=False))
    elif cmd == "done":
        raw = json.load(open(sys.argv[3], encoding="utf-8"))
        allr = cf.kv_get(cfg, "results") or {}
        gone = [d for d, r in allr.items() if in_sheet(cfg, raw, r)]
        if gone:
            for d in gone: del allr[d]
            cf.kv_put(cfg, "results", allr)
            score = cf.kv_get(cfg, "score")
            if score and score.get("date") in gone and score.get("stage") == "ft":
                cf.kv_delete(cfg, "score"); cf.kv_delete(cfg, "scorers")
        print(json.dumps({"removed_from_hub": gone, "still_waiting": sorted(allr)}))
    else:
        raise SystemExit(__doc__)
