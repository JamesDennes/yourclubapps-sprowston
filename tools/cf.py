"""Small Cloudflare API helpers (curl underneath, so the cloud session's proxy can add the API token).
Reads and writes the club hub's KV storage directly, so the sync never needs the app's own web address."""
import email, email.policy, json, subprocess

API = "https://api.cloudflare.com/client/v4"


def _curl(method, url, data=None, binary=False):
    cmd = ["curl", "-sS", "--fail-with-body", "-X", method, url, "-H", "Authorization: Bearer proxy-injected"]
    if data is not None: cmd += ["-H", "Content-Type: text/plain", "--data-binary", "@-"]
    r = subprocess.run(cmd, input=data.encode() if isinstance(data, str) else data, capture_output=True)
    if r.returncode: raise SystemExit(f"Cloudflare {method} {url.split('/client/v4')[1]} failed: {r.stdout[:300]!r} {r.stderr[:300]!r}")
    return r.stdout if binary else r.stdout.decode()


def kv_url(cfg, key):
    return f"{API}/accounts/{cfg['cloudflareAccount']}/storage/kv/namespaces/{cfg['kvNamespace']}/values/{key}"


def kv_get(cfg, key):
    try: txt = _curl("GET", kv_url(cfg, key))
    except SystemExit as e:
        if "10009" in str(e) or "key not found" in str(e).lower(): return None
        raise
    return json.loads(txt) if txt.strip() else None


def kv_keys(cfg, prefix):
    """Every key name in the club's hub storage that starts with prefix."""
    base = f"{API}/accounts/{cfg['cloudflareAccount']}/storage/kv/namespaces/{cfg['kvNamespace']}/keys"
    names, cursor = [], ""
    while True:
        j = json.loads(_curl("GET", f"{base}?prefix={prefix}&limit=1000" + (f"&cursor={cursor}" if cursor else "")))
        names += [k["name"] for k in j.get("result", [])]
        cursor = (j.get("result_info") or {}).get("cursor") or ""
        if not cursor: return names


def kv_put(cfg, key, value):
    _curl("PUT", kv_url(cfg, key), json.dumps(value))


def kv_delete(cfg, key):
    _curl("DELETE", kv_url(cfg, key))


def deployed_files(cfg):
    """The live Worker's modules: {name: bytes}. Names look like './<hash>-index.html' and 'worker.js'."""
    raw = _curl("GET", f"{API}/accounts/{cfg['cloudflareAccount']}/workers/scripts/{cfg['worker']}/content/v2", binary=True)
    boundary = raw.split(b"\r\n", 1)[0][2:].decode()
    msg = email.message_from_bytes(f"Content-Type: multipart/form-data; boundary={boundary}\r\n\r\n".encode() + raw, policy=email.policy.HTTP)
    return {part.get_param("name", header="content-disposition"): part.get_payload(decode=True) for part in msg.iter_parts()}
