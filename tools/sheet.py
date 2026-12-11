"""Reading the YourClubApps CRM sheet.

The scheduled sync saves the sheet's tabs to one JSON file, shaped {"<Tab>": [[row], [row], ...], ...}
exactly as the Google Sheets connector's get_values returns them (row 1 = headings, values as displayed).
Everything here reads columns by their heading, so columns can be moved or added in the sheet without
breaking anything.
"""
import json, re
from datetime import date, datetime

# The ranges the sync reads (open-ended, so new rows are always included).
RANGES = {
    "Clubs": "Clubs!A1:AZ", "Tiers": "Tiers!A1:Z", "Players": "Players!A1:Z", "Matches": "Matches!A1:Z",
    "Player_Match": "Player_Match!A1:L", "League_Table": "League_Table!A1:K", "Availability": "Availability!A1:J",
    "Fines": "Fines!A1:J", "Fine_Rules": "Fine_Rules!A1:C", "Grounds": "Grounds!A1:K", "Records": "Records!A1:E",
    "Announcements": "Announcements!A1:H", "Sponsors": "Sponsors!A1:H", "Access": "Access!A1:D",
}

def load(path):
    raw = json.load(open(path, encoding="utf-8"))
    return {tab: table(rows) for tab, rows in raw.items()}

def table(rows):
    if not rows: return []
    head = [str(h).strip() for h in rows[0]]
    out = []
    for r in rows[1:]:
        r = list(r) + [""] * (len(head) - len(r))
        if not any(str(v).strip() for v in r): continue
        out.append({h: (str(v).strip() if v is not None else "") for h, v in zip(head, r) if h})
    return out

def col(row, *names):
    """The first heading that starts with any of the names (headings carry hints, e.g. 'Played', 'Tag (C / VC / GK)')."""
    for n in names:   # an exact heading wins ('P' must not pick up 'Pos')
        for k, v in row.items():
            if k.lower() == n.lower(): return v
        for k, v in row.items():
            if k.lower().startswith(n.lower()): return v
    return ""

def for_club(rows, club):
    return [r for r in rows if col(r, "Club ID").upper() == club.upper()]

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
def iso(v):
    """Any date the sheet shows ('Sat 12 Dec 2026', '12 Dec 2026', '12/12/2026', '2026-12-12') -> 'YYYY-MM-DD', else ''."""
    v = str(v or "").strip()
    if not v: return ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v): return v
    m = re.fullmatch(r"(?:[A-Za-z]{3},?\s+)?(\d{1,2})\s+([A-Za-z]{3})[a-z]*\s+(\d{4})", v)
    if m: return date(int(m[3]), MONTHS[m[2].lower()], int(m[1])).isoformat()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", v)
    if m: return date(int(m[3]), int(m[2]), int(m[1])).isoformat()
    raise ValueError(f"can't read the date {v!r}")

def hhmm(v):
    v = str(v or "").strip()
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?\s*(am|pm)?", v, re.I)
    if not m: return ""
    h = int(m[1]) % 12 + (12 if (m[3] or "").lower() == "pm" else 0) if m[3] else int(m[1])
    return f"{h:02d}:{m[2]}"

def num(v, default=0):
    v = str(v or "").replace("£", "").replace(",", "").strip()
    if not v: return default
    try: f = float(v)
    except ValueError: return default
    return int(f) if f.is_integer() else f

def yes(v):
    return str(v or "").strip().upper() in ("TRUE", "YES", "Y", "1", "✓", "X")
