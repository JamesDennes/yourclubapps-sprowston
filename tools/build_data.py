"""Turns the CRM sheet into what the app shows. The sheet is the one place club data lives: the app is
rebuilt from it on every sync, which is how the two always match.

    settings(sheet, cfg)          -> the club's name, colours, league, sponsor, tier (for the page template)
    master(sheet, cfg, today)     -> the app's data (next match, fixtures, results, table, stats, fines, ...)
    passwords(sheet, cfg)         -> {players, supporters, manager, admin}
"""
import re
from sheet import col, for_club, iso, hhmm, num, yes

ROLES = ("players", "supporters", "manager", "admin")
FEATURES = ("fines", "manager", "live", "advancedStats", "announcements", "calendar", "groundInfo", "alerts", "availability")


def club_row(sheet, cfg):
    rows = for_club(sheet.get("Clubs", []), cfg["id"])
    if len(rows) != 1: raise SystemExit(f"Clubs tab: expected one row for {cfg['id']}, found {len(rows)}")
    return rows[0]


def features(sheet, tier):
    """Features unlocked for a membership tier, from the Tiers tab (one row per feature, a column per tier)."""
    on = []
    for r in sheet.get("Tiers", []):
        key = col(r, "Feature key")
        if key in FEATURES and yes(col(r, tier)): on.append(key)
    return on


# what a Sponsors row's "Where it shows" can say about the social media graphics -> the app's graphic types
GFX_WORDS = [("matchday", "matchday"), ("next match", "matchday"), ("team news", "squad"), ("squad", "squad"),
             ("full time", "result"), ("match report", "report"), ("results", "form"), ("fixtures", "fixtures"),
             ("table", "table"), ("scorers", "scorers"), ("here we go", "herewego"), ("announcement", "herewego")]

def gfx_places(where):
    """'graphics' -> every graphic (["all"]); else the graphics it names, e.g. 'matchday, full time' -> ["matchday", "result"]."""
    w = re.sub(r"[-_]", " ", where.lower())
    on = []
    for word, t in GFX_WORDS:
        if word in w and t not in on: on.append(t)
    return on or (["all"] if "graphic" in w else [])

def settings(sheet, cfg, today):
    c = club_row(sheet, cfg)
    short = col(c, "Short name") or col(c, "Club name")
    club = col(c, "Name in league table") or short
    tier = col(c, "Membership level") or "Pro"
    feats = features(sheet, tier)
    sponsor, gfx_sponsors, motm_sponsor = {}, [], {}
    for s in for_club(sheet.get("Sponsors", []), cfg["id"]):
        end, start = iso(col(s, "End")), iso(col(s, "Start"))
        if (end and end < today) or (start and start > today): continue
        where = col(s, "Where it shows").lower()
        row = {"name": col(s, "Sponsor"), "url": col(s, "Website") or col(s, "Logo URL")}
        if "masthead" in where or (not where and not sponsor): sponsor = row   # a graphics-only sponsor stays off the masthead
        if "motm" in where or "man of the match" in where: motm_sponsor = row   # beside the Man of the Match award
        on = gfx_places(where)
        if on: gfx_sponsors.append({**row, "on": on})   # on the social media graphics, in the footer band
    master = col(c, "Fines master")
    return {
        "CLUB": club,
        "APP_NAME": col(c, "App name") or f"{short} FC",
        "DISPLAY_NAME": col(c, "Badge text") or f"{short.upper()} F.C.",
        "FULL_NAME_UPPER": (col(c, "Full club name") or col(c, "Club name")).upper(),
        "CHEER": col(c, "Cheer") or f"Up the {short}!",
        "suppAward": yes(col(c, "Supporters' Player award")),   # Clubs tab: Yes = the Supporters' Player award as well as MOTM
        "LEAGUE": col(c, "League"), "DIVISION": col(c, "Division"),
        "SEASON": col(c, "Current season"),
        "C_MAIN": col(c, "Main colour") or "#121212",
        "C_ACCENT": col(c, "Second colour") or "#F47B20",
        "C_ACCENT_TEXT": col(c, "Accent-as-text colour", "Orange-as-text colour") or "#B4500B",
        "tier": tier, "features": feats, "sponsor": sponsor, "gfxSponsors": gfx_sponsors, "motmSponsor": motm_sponsor,
        "finesMaster": {"name": master, "first": master.split()[0]} if master else None,
        "staff": [[role, col(c, role)] for role in ("Manager", "Chairman", "Assistant") if col(c, role)],
    }


def master(sheet, cfg, today, conf):
    cid = cfg["id"]
    season = conf["SEASON"]
    players = for_club(sheet.get("Players", []), cid)
    active = [p for p in players if col(p, "Status").lower() != "left" and col(p, "Name in app")]
    pm = [r for r in for_club(sheet.get("Player_Match", []), cid) if col(r, "Season") == season and col(r, "Player")]

    # every game of the season, in date order
    games = []
    for m in for_club(sheet.get("Matches", []), cid):
        d = iso(col(m, "Date"))
        if not d or not col(m, "Opponent"): continue
        games.append((d, m))
    games.sort(key=lambda g: g[0])

    def report(d, m):
        rows = [r for r in pm if iso(col(r, "Match date")) == d]
        rep = {}
        squad = [col(r, "Player") + (f" ({col(r, 'Tag')})" if col(r, "Tag") else "") for r in rows if yes(col(r, "Played"))]
        goals = {col(r, "Player"): num(col(r, "Goals")) for r in rows if num(col(r, "Goals")) > 0}
        assists = {col(r, "Player"): num(col(r, "Assists")) for r in rows if num(col(r, "Assists")) > 0}
        for k, v in (("squad", squad), ("goals", goals), ("assists", assists),
                     ("motm", col(m, "Man of the Match")), ("supporters", col(m, "Supporters' Player")),
                     ("writeup", col(m, "Match report")), ("summary", col(m, "Summary")),
                     ("clubNote", col(m, "Club note")), ("scoreAt", col(m, "Score when abandoned"))):
            if v: rep[k] = v
        return rep

    results, fixtures = [], []
    for d, m in games:
        status = col(m, "Status").lower() or "scheduled"
        gf, ga = col(m, "Goals for"), col(m, "Goals against")
        base = {"date": d, "opponent": col(m, "Opponent"), "homeAway": col(m, "H / A").upper()[:1]}
        if status in ("played", "awarded") and gf != "" and ga != "":
            score = f"{num(gf)}-{num(ga)}"
        elif status == "abandoned": score = "A-A"
        elif status == "postponed": score = "P-P"
        elif status == "cancelled": continue
        else:
            if d >= today:
                f = dict(base)
                if hhmm(col(m, "Kick-off")): f["kickOff"] = hhmm(col(m, "Kick-off"))
                if col(m, "Ground"): f["ground"] = col(m, "Ground")
                fixtures.append(f)
            continue
        r = dict(base, score=score)
        rep = report(d, m)
        if rep: r["report"] = rep
        results.append(r)
    results.sort(key=lambda r: r["date"], reverse=True)

    next_match = {}
    nxt = next(((d, m) for d, m in games if d >= today and (col(m, "Status").lower() or "scheduled") == "scheduled"), None)
    if nxt:
        d, m = nxt
        next_match = {"opponent": col(m, "Opponent"), "homeAway": col(m, "H / A").upper()[:1], "date": d,
                      "kickOff": hhmm(col(m, "Kick-off")), "arrival": hhmm(col(m, "Arrive by")),
                      "ground": col(m, "Ground"), "address": col(m, "Address"), "postcode": col(m, "Postcode"),
                      "preview": col(m, "Match preview")}
    # planning, from the Availability tab: who can play, and the manager's picks (Role: Start / Sub), for the games ahead
    POSN = {"gk": "GK", "keeper": "GK", "goalkeeper": "GK", "def": "DEF", "defence": "DEF", "defender": "DEF",
            "mid": "MID", "midfield": "MID", "midfielder": "MID", "att": "ATT", "attack": "ATT", "striker": "ATT", "forward": "ATT"}
    pos_of = lambda v: POSN.get(str(v).strip().lower(), "")
    pid_of = {col(p, "Name in app").lower(): col(p, "Player ID") for p in players}
    ahead = {d for d, m in games if d >= today}
    avail, plan = {}, {}
    for r in for_club(sheet.get("Availability", []), cid):
        d = iso(col(r, "Match date"))
        pid = col(r, "Player ID") or pid_of.get(col(r, "Player").lower(), "")
        if d not in ahead or not pid: continue
        a = {"yes": "Y", "y": "Y", "no": "N", "n": "N", "maybe": "M", "m": "M"}.get(col(r, "Available").lower(), "")
        if a: avail.setdefault(d, {})[pid] = {"a": a, **({"note": col(r, "Note")} if col(r, "Note") else {})}
        role = {"start": "S", "started": "S", "sub": "B", "bench": "B"}.get(col(r, "Role").lower(), "")
        if role:
            g = plan.setdefault(d, {"roles": {}, "c": "", "gk": "", "confirmed": False})
            g["roles"][pid] = role
            tag = col(r, "Tag").upper()
            if "C" in tag.replace("VC", ""): g["c"] = pid
            if "GK" in tag: g["gk"] = pid
            if yes(col(r, "Picked")): g["confirmed"] = True
    # this season's starts and sub appearances, so the manager can share the bench around
    # (Player_Match Notes say Started / Sub; where they don't, the manager's plan for that game in Availability does)
    planned = {}
    for r in for_club(sheet.get("Availability", []), cid):
        k = col(r, "Player ID") or pid_of.get(col(r, "Player").lower(), "")
        if k and col(r, "Role"): planned[(iso(col(r, "Match date")), k)] = col(r, "Role").lower()
    starts = {}
    for r in pm:
        if not yes(col(r, "Played")): continue
        k = pid_of.get(col(r, "Player").lower())
        if not k: continue
        t = starts.setdefault(k, [0, 0])
        note = col(r, "Notes").lower() or planned.get((iso(col(r, "Match date")), k), "")
        t[1 if "sub" in note else 0] += 1

    squad = []
    if nxt:
        for r in for_club(sheet.get("Availability", []), cid):
            if iso(col(r, "Match date")) == nxt[0] and yes(col(r, "Picked")) and col(r, "Player"):
                squad.append(col(r, "Player") + (f" ({col(r, 'Tag')})" if col(r, "Tag") else ""))

    lt = for_club(sheet.get("League_Table", []), cid)
    as_of = max((iso(col(r, "As of")) for r in lt if col(r, "As of")), default="")
    table = {"asOf": as_of, "rows": [[num(col(r, "Pos")), col(r, "Team"), num(col(r, "P")), num(col(r, "W")), num(col(r, "D")),
                                      num(col(r, "L")), num(col(r, "GD")), num(col(r, "Pts")), col(r, "Note")]
                                     for r in sorted((r for r in lt if iso(col(r, "As of")) == as_of), key=lambda r: num(col(r, "Pos")))]}

    def tally(field):
        t = {}
        for r in pm:
            if field == "apps":
                if yes(col(r, "Played")): t[col(r, "Player")] = t.get(col(r, "Player"), 0) + 1
            else:
                n = num(col(r, field))
                if n > 0: t[col(r, "Player")] = t.get(col(r, "Player"), 0) + n
        return t
    apps = tally("apps")
    names = [col(p, "Name in app") for p in active]
    appearances = {n: apps.get(n, 0) for n in names}
    all_time = {n: num(col(p, "Apps before this season")) + apps.get(col(p, "Name in app"), 0)
                for p in active for n in [col(p, "Name in app")]}

    records = {}
    for r in for_club(sheet.get("Records", []), cid):
        what = col(r, "Record").lower()
        key = "appearances" if "appear" in what else "goals" if "goal" in what else None
        if key: records[key] = {"name": col(r, "Held by"), "n": num(col(r, "Number"))}

    fines = {"rules": [{"name": col(r, "Fine"), "amount": num(col(r, "Amount"))} for r in for_club(sheet.get("Fine_Rules", []), cid) if col(r, "Fine")],
             "list": [{"date": iso(col(r, "Date")), "name": col(r, "Player"), "reason": col(r, "Reason"),
                       "amount": num(col(r, "Amount due")), "paid": yes(col(r, "Paid"))}
                      for r in for_club(sheet.get("Fines", []), cid) if col(r, "Player")]}
    if conf.get("finesMaster"): fines["master"] = conf["finesMaster"]

    grounds = {}
    for g in for_club(sheet.get("Grounds", []), cid):
        team = col(g, "Team")
        if not team: continue
        v = {"aka": [a.strip() for a in col(g, "Also known as").split(",") if a.strip()], "venue": col(g, "Venue"),
             "address": col(g, "Address"), "postcode": col(g, "Postcode"), "pitch": col(g, "Pitch"),
             "toilets": col(g, "Toilets"), "refreshments": col(g, "Refreshments"), "parking": col(g, "Parking")}
        grounds[team] = {k: x for k, x in v.items() if x}

    announcement = None
    for a in for_club(sheet.get("Announcements", []), cid):
        until = iso(col(a, "Show until"))
        if until and until >= today and col(a, "Title"):
            announcement = {k: v for k, v in {"kicker": col(a, "Kicker"), "headline": col(a, "Headline"), "title": col(a, "Title"),
                                              "body": col(a, "Message"), "until": until, "linkText": col(a, "Button text"),
                                              "link": col(a, "Button link")}.items() if v}

    data = {"nextMatch": next_match, "squad": squad, "fixtures": fixtures, "results": results, "leagueTable": table,
            "goals": tally("Goals"), "assists": tally("Assists"), "appearances": appearances, "allTimeApps": all_time,
            "records": records, "fines": fines, "grounds": grounds, "features": conf["features"], "tier": conf["tier"],
            # who's who: the squad list players pick their own name from (so alerts reach the right phone)
            "people": sorted(({"id": col(p, "Player ID"), "name": col(p, "Name in app"),
                               **({"pos": pos_of(col(p, "Position"))} if pos_of(col(p, "Position")) else {}),
                               **({"pos2": pos_of(col(p, "Second position"))} if pos_of(col(p, "Second position")) else {})}
                              for p in active if col(p, "Player ID")),
                             key=lambda x: (x["name"].split()[-1].lower(), x["name"].lower())),
            "staff": conf.get("staff", []), "avail": avail, "plan": plan, "starts": starts}
    if announcement: data["announcement"] = announcement
    return data


def open_pw(cfg):
    """The supporters' key when their password is left blank in the Access tab. It is in the page for anyone to use."""
    return f"OPEN-{cfg['slug'].upper()}-SUPPORTERS"

def passwords(sheet, cfg):
    pw, rows = {}, set()
    for r in for_club(sheet.get("Access", []), cfg["id"]):
        role = col(r, "Login").lower().strip(); rows.add(role)
        if role in ROLES and col(r, "Password"): pw[role] = col(r, "Password")
    if "supporters" in rows and "supporters" not in pw: pw["supporters"] = open_pw(cfg)   # row there, password left blank   # blank: open to supporters via "I'm a supporter"
    missing = [r for r in ROLES if r not in pw]
    if missing: raise SystemExit(f"Access tab: no password for {', '.join(missing)} ({cfg['id']})")
    return pw
