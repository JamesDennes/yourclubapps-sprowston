"""The app's data is locked inside the page: one encrypted copy per login, opened by that login's password.
Same scheme as the original club app (PBKDF2-SHA256, 250,000 rounds, AES-GCM; passwords in capitals).
  players, manager -> everything     supporters -> everything but fines and availability     admin -> {passwords, site}
"""
import base64, hashlib, json, os, random, re
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

ITER = 250_000
PLAYERS_ONLY = ("fines", "avail", "plan")   # never in the supporters' copy (it may be open to anyone)
BLOCK = re.compile(r"const VAULT = (\{.*?\});", re.S)
b64e = lambda x: base64.b64encode(x).decode()


def _key(pw, salt, it):
    return PBKDF2HMAC(hashes.SHA256(), 32, salt, it).derive(pw.strip().upper().encode())


def encrypt(master, passwords):
    salt = os.urandom(16)
    views = {"players": master, "manager": master,
             "supporters": {k: v for k, v in master.items() if k not in PLAYERS_ONLY},
             "admin": {"passwords": passwords, "site": master}}
    boxes = []
    for role, data in views.items():
        iv = os.urandom(12)
        body = json.dumps({**data, "role": role}, ensure_ascii=False).encode()
        boxes.append({"iv": b64e(iv), "data": b64e(AESGCM(_key(passwords[role], salt, ITER)).encrypt(iv, body, None))})
    random.shuffle(boxes)
    return {"salt": b64e(salt), "iter": ITER, "boxes": boxes}


def open_box(vault, pw):
    k = AESGCM(_key(pw, base64.b64decode(vault["salt"]), vault["iter"]))
    for box in vault["boxes"]:
        try: return json.loads(k.decrypt(base64.b64decode(box["iv"]), base64.b64decode(box["data"]), None))
        except Exception: pass
    raise ValueError("password opens nothing")


def from_page(html, pw):
    return open_box(json.loads(BLOCK.search(html).group(1)), pw)


def fingerprint(master):
    """Stable hash of the app's data, used by the reconciliation."""
    return hashlib.sha256(json.dumps(master, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def hub_hash(slug, pw):
    return hashlib.sha256(f"yca:{slug}:{pw.strip().upper()}".encode()).hexdigest()
