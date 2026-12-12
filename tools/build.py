"""Builds a club's app from the CRM sheet, ready to deploy as one Cloudflare Worker (app files + results hub).

    python3 tools/build.py clubs/spr sheet.json [--today YYYY-MM-DD]

sheet.json is the sheet's tabs as saved by the sync (see tools/sheet.py). Output goes to deploy/.build/
(not committed): worker.js, the app files, wrangler.toml and build.json (what was built, for the reconciliation).
Deploy with:  cd deploy/.build && npx wrangler deploy --config wrangler.toml
"""
import argparse, base64, colorsys, hashlib, json, os, re, shutil, sys
from datetime import datetime, date
sys.path.insert(0, os.path.dirname(__file__))
import sheet as sh, build_data as bd, vault

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".webmanifest": "application/manifest+json",
         ".png": "image/png", ".svg": "image/svg+xml", ".webp": "image/webp", ".json": "application/json"}


def _rgb(h): h = h.lstrip("#"); return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
def _hex(c): return "#" + "".join(f"{round(max(0, min(1, v)) * 255):02X}" for v in c)
def _slug(name):   # "Bloggs & Sons Ltd" -> "bloggs-sons-ltd": the sponsor's logo file name
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")

def _lum(h):
    f = lambda v: v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4
    r, g, b = map(f, _rgb(h)); return .2126 * r + .7152 * g + .0722 * b
def _shift(h, dl):
    hh, l, s = colorsys.rgb_to_hls(*_rgb(h)); return _hex(colorsys.hls_to_rgb(hh, max(0, min(1, l + dl)), s))


def fill(text, tokens):
    def sub(m):
        if m.group(1) not in tokens: raise SystemExit(f"template token {{{{{m.group(1)}}}}} has no value")
        return str(tokens[m.group(1)])
    return re.sub(r"\{\{([A-Z_]+)\}\}", sub, text)


def build(club_dir, sheet_path, today, out):
    cfg = json.load(open(os.path.join(club_dir, "club.json")))
    data = sh.load(sheet_path)
    conf = bd.settings(data, cfg, today)
    master = bd.master(data, cfg, today, conf)
    pw = bd.passwords(data, cfg)
    for k in ("LEAGUE", "DIVISION", "SEASON"):
        if not conf[k]: raise SystemExit(f"Clubs tab: '{k.title()}' is empty for {cfg['id']}")

    accent = conf["C_ACCENT"]
    on_accent = "#121212" if (_lum(accent) + .05) / .05 >= 1.05 / (_lum(accent) + .05) else "#FFFFFF"
    data_uri = lambda f: f"data:image/{os.path.splitext(f)[1][1:]};base64," + base64.b64encode(open(os.path.join(club_dir, f), "rb").read()).decode()
    vault_json = json.dumps(vault.encrypt(master, pw))
    have = lambda f: bool(f) and os.path.exists(os.path.join(club_dir, f))
    logo_of = lambda name: next((data_uri(f) for f in (f"sponsors/{_slug(name)}.{e}" for e in ("png", "webp", "jpg", "jpeg", "svg")) if have(f)), "")
    sponsor = conf["sponsor"] if have(cfg.get("sponsorLogo")) else {}   # no logo file yet: no masthead sponsor
    tokens = {k: conf[k] for k in ("CLUB", "APP_NAME", "DISPLAY_NAME", "FULL_NAME_UPPER", "CHEER", "LEAGUE", "DIVISION", "SEASON",
                                     "C_MAIN", "C_ACCENT", "C_ACCENT_TEXT")}
    tokens.update({
        "CHEER_UPPER": conf["CHEER"].upper(), "LEAGUE_UPPER": conf["LEAGUE"].upper(), "DIVISION_UPPER": conf["DIVISION"].upper(),
        "C_ACCENT_PRESS": _shift(accent, -.07), "C_ACCENT_LIGHT": _shift(accent, .1), "C_ON_ACCENT": on_accent,
        "SLUG": cfg["slug"], "SITE_URL": cfg["site"], "SITE_HOST": re.sub(r"^https?://([^/]+).*", r"\1", cfg["site"]),
        "REPO": cfg["repo"], "ONESIGNAL_APP_ID": cfg.get("onesignalAppId", ""),
        "PUSH_ON": "true" if cfg.get("onesignalAppId") and "alerts" in conf["features"] else "false",
        "CREST": data_uri(cfg["crest"]),
        "SPONSOR_LOGO": data_uri(cfg["sponsorLogo"]) if sponsor and cfg.get("sponsorLogo") else "",
        "SPONSOR_NAME": sponsor.get("name", ""), "SPONSOR_URL": sponsor.get("url", ""),
        # sponsors' logos are bundled: clubs/<club>/sponsors/<name>.png|webp|jpg|svg (none yet: the name shows instead)
        "GFX_SPONSORS": json.dumps([{"name": g["name"], "on": g["on"], "logo": logo_of(g["name"])} for g in conf["gfxSponsors"]]),
        "MOTM_SPONSOR": json.dumps({"name": conf["motmSponsor"]["name"], "logo": logo_of(conf["motmSponsor"]["name"])}
                                   if conf["motmSponsor"].get("name") else None),
        "SUPP_AWARD": "true" if conf.get("suppAward") else "false",
        "VAULT": vault_json, "OPEN_PW": bd.open_pw(cfg) if pw["supporters"] == bd.open_pw(cfg) else "",
    })
    fp = vault.fingerprint(master)
    tokens["BUILD"] = hashlib.sha256((fp + vault_json[:64]).encode()).hexdigest()[:10]

    shutil.rmtree(out, ignore_errors=True)
    files = os.path.join(out, "files")
    os.makedirs(files)
    page = open(os.path.join(ROOT, "app", "index.html"), encoding="utf-8").read()
    if not (sponsor and cfg.get("sponsorLogo")):
        page = re.sub(r"<!--SPONSOR-->.*?<!--/SPONSOR-->", "", page, flags=re.S)
    page = page.replace("<!--SPONSOR-->", "").replace("<!--/SPONSOR-->", "")
    if pw["supporters"] != bd.open_pw(cfg):   # supporters need a password: no "I'm a supporter" button
        page = re.sub(r"<!--OPEN-->.*?<!--/OPEN-->", "", page, flags=re.S)
    page = page.replace("<!--OPEN-->", "").replace("<!--/OPEN-->", "")
    if tokens["PUSH_ON"] != "true":   # no OneSignal app for this club: don't load its SDK at all
        page = re.sub(r"<!--PUSH-->.*?<!--/PUSH-->", "", page, flags=re.S)
    page = page.replace("<!--PUSH-->", "").replace("<!--/PUSH-->", "")
    open(os.path.join(files, "index.html"), "w", encoding="utf-8").write(fill(page, tokens))
    for f in ("sw.js", "manifest.webmanifest"):
        open(os.path.join(files, f), "w", encoding="utf-8").write(fill(open(os.path.join(ROOT, "app", f), encoding="utf-8").read(), tokens))
    shutil.copytree(os.path.join(ROOT, "app", "push"), os.path.join(files, "push"))
    for p, _, fs in os.walk(os.path.join(files, "push")):
        for f in fs:
            fpth = os.path.join(p, f)
            text = fill(open(fpth, encoding="utf-8").read(), tokens)   # read first: opening for writing empties the file
            open(fpth, "w", encoding="utf-8").write(text)
    for d in ("icons", "splash", "screenshots"):
        if os.path.isdir(os.path.join(club_dir, d)): shutil.copytree(os.path.join(club_dir, d), os.path.join(files, d))
    empty = [os.path.relpath(os.path.join(p, f), files) for p, _, fs in os.walk(files) for f in fs if not os.path.getsize(os.path.join(p, f))]
    if empty: raise SystemExit("build made empty files, refusing to go on: " + ", ".join(empty))

    hub_conf = {"name": conf["CLUB"], "appName": conf["APP_NAME"], "cheer": conf["CHEER"], "slug": cfg["slug"], "site": cfg["site"],
                "onesignalAppId": cfg.get("onesignalAppId", ""), "hashes": {r: vault.hub_hash(cfg["slug"], p) for r, p in pw.items()}}
    open(os.path.join(out, "hub.js"), "w", encoding="utf-8").write(
        open(os.path.join(ROOT, "hub", "hub.js"), encoding="utf-8").read().replace("{{HUB_CONFIG}}", json.dumps(hub_conf)))

    listing = sorted(os.path.relpath(os.path.join(p, f), out) for p, _, fs in os.walk(files) for f in fs)
    imports = "\n".join(f'import f{i} from "./{f}";' for i, f in enumerate(listing))
    table = "\n".join(f'  {json.dumps("/" + f[len("files/"):])}: [f{i}, {json.dumps(TYPES[os.path.splitext(f)[1]])}],' for i, f in enumerate(listing))
    open(os.path.join(out, "worker.js"), "w", encoding="utf-8").write(f"""// {conf['APP_NAME']}: app files + results hub. Built by tools/build.py; do not edit.
// DATA_FINGERPRINT={fp} BUILD={tokens['BUILD']} TIER={conf['tier']}
import {{ hub }} from "./hub.js";
{imports}
const FILES = {{
{table}
}};
export default {{
  async fetch(req, env, ctx) {{
    let p = decodeURIComponent(new URL(req.url).pathname);
    if (p.startsWith("/api/")) return hub(req, env, ctx);
    if (p.endsWith("/")) p += "index.html";
    const f = FILES[p];
    if (!f) return new Response("Not found", {{ status: 404 }});
    const h = {{ "content-type": f[1], "x-content-type-options": "nosniff", "referrer-policy": "same-origin",
      // the page and service workers always fresh, so updates show straight away; images cached for a day
      "cache-control": /\\.(png|svg|webp)$/.test(p) ? "public, max-age=86400" : "no-cache" }};
    if (p.endsWith("sw.js") || p.includes("OneSignalSDKWorker")) h["service-worker-allowed"] = "/";
    return new Response(req.method === "HEAD" ? null : f[0], {{ headers: h }});
  }}
}};
""")
    host = tokens["SITE_HOST"]   # the club's own address (e.g. sprowston.yourclubapps.co.uk); workers.dev stays on as a fallback
    routes = "" if host.endswith(".workers.dev") else f'routes = [{{ pattern = "{host}", custom_domain = true }}]\n'
    open(os.path.join(out, "wrangler.toml"), "w").write(f"""name = "{cfg['worker']}"
main = "worker.js"
compatibility_date = "2026-12-01"
workers_dev = true
preview_urls = false
kv_namespaces = [{{ binding = "SCORES", id = "{cfg['kvNamespace']}" }}]
{routes}[[rules]]
type = "Data"
globs = ["**/files/**/*.png", "**/files/**/*.svg", "**/files/**/*.webp", "**/files/**/*.html", "**/files/**/*.webmanifest", "**/files/**/*.js", "**/files/*.html", "**/files/*.js", "**/files/*.webmanifest"]
fallthrough = false
""")
    size = sum(os.path.getsize(os.path.join(out, f)) for f in listing)
    info = {"club": cfg["id"], "fingerprint": fp, "build": tokens["BUILD"], "tier": conf["tier"], "features": conf["features"],
            "today": today, "bytes": size, "results": len(master["results"]), "fixtures": len(master["fixtures"]),
            "players": len(master["appearances"]), "nextMatch": master["nextMatch"].get("opponent", "")}
    json.dump(info, open(os.path.join(out, "build.json"), "w"), indent=2)
    return info, master


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("club_dir"); a.add_argument("sheet"); a.add_argument("--today", default=date.today().isoformat())
    a.add_argument("--out", default=os.path.join(ROOT, "deploy", ".build"))
    a.add_argument("--master", help="also save the app data here, for checking (keep it out of the repo)")
    a.add_argument("--allow-stale", action="store_true", help="build from an export older than 30 minutes (normally refused)")
    args = a.parse_args()
    # the CRM is the truth: every build starts from a fresh export of every tab, never an old copy
    age = (datetime.now().timestamp() - os.path.getmtime(args.sheet)) / 60
    if age > 30 and not args.allow_stale:
        raise SystemExit(f"{args.sheet} was exported {age:.0f} minutes ago. Re-export every tab from the CRM first (see CLAUDE.md).")
    info, master = build(args.club_dir, args.sheet, args.today, args.out)
    if args.master: json.dump(master, open(args.master, "w"), indent=2, ensure_ascii=False)
    print(json.dumps(info, indent=2))
