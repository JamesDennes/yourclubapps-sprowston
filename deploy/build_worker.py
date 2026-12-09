"""Builds the Cloudflare Worker that serves this app (every file is packed into the Worker).

Run from the repo root:  python3 deploy/build_worker.py
Then deploy:             cd deploy/.build && npx wrangler deploy --config wrangler.toml
"""
import json, os, shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "deploy", ".build")
APP = ["index.html", "manifest.webmanifest", "sw.js", "icons", "splash", "screenshots", "push"]
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".webmanifest": "application/manifest+json",
         ".png": "image/png", ".svg": "image/svg+xml", ".json": "application/json"}

shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(os.path.join(OUT, "files"))
for item in APP:
    src = os.path.join(ROOT, item)
    (shutil.copytree if os.path.isdir(src) else shutil.copy)(src, os.path.join(OUT, "files", item))

files = sorted(os.path.relpath(os.path.join(r, f), OUT) for r, _, fs in os.walk(os.path.join(OUT, "files")) for f in fs)
imports = "\n".join(f'import f{i} from "./{f}";' for i, f in enumerate(files))
table = "\n".join(f'  {json.dumps("/" + f[len("files/"):])}: [f{i}, {json.dumps(TYPES[os.path.splitext(f)[1]])}],' for i, f in enumerate(files))
open(os.path.join(OUT, "worker.js"), "w").write(f"""{imports}
const FILES = {{
{table}
}};
export default {{
  async fetch(req) {{
    let p = decodeURIComponent(new URL(req.url).pathname);
    if (p.endsWith("/")) p += "index.html";
    const f = FILES[p];
    if (!f) return new Response("Not found", {{ status: 404 }});
    const h = {{ "content-type": f[1], "x-content-type-options": "nosniff", "referrer-policy": "same-origin",
      // the page and service workers always fresh so updates show straight away; images cached for a day
      "cache-control": /\\.(png|svg)$/.test(p) ? "public, max-age=86400" : "no-cache" }};
    if (p.endsWith("sw.js") || p.includes("OneSignalSDKWorker")) h["service-worker-allowed"] = "/";
    return new Response(req.method === "HEAD" ? null : f[0], {{ headers: h }});
  }}
}};
""")
shutil.copy(os.path.join(ROOT, "deploy", "wrangler.toml"), os.path.join(OUT, "wrangler.toml"))
print(f"built {len(files)} files into {OUT}")
