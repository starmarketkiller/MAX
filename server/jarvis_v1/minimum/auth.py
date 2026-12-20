"""Owner authentication for Jarvis Mobile. Password set LOCALLY on the PC by the owner (never in the frontend,
never in the repository): PBKDF2-HMAC-SHA256, 310k iterations, random salt. Sessions: 256-bit random tokens, only
their SHA-256 is stored; 12 h lifetime; revocable one by one or all at once; login rate-limited per address."""
import getpass
import hashlib
import hmac
import secrets
import sys
import threading
import time

from . import common

ITER = 310_000
SESSION_TTL_S = 12 * 3600
MAX_FAILS = 5
WINDOW_S = 300
_lock = threading.Lock()
_fails = {}


def _auth_path():
    return common.state_dir() / "mobile_auth.json"


def _sessions_path():
    return common.state_dir() / "mobile_sessions.json"


def password_configured():
    return bool(common.read_json(_auth_path(), {}).get("hash"))


def set_password(pw):
    if len(pw) < 10:
        raise ValueError("PASSWORD_TOO_SHORT_MIN_10")
    salt = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, ITER)
    common.atomic_write_json(_auth_path(), {"algo": "pbkdf2_sha256", "iter": ITER, "salt": salt.hex(), "hash": h.hex(), "set_at": common.now_iso()})
    revoke_all()


def check_password(pw):
    rec = common.read_json(_auth_path(), {})
    if not rec.get("hash") or not isinstance(pw, str):
        return False
    h = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(rec["salt"]), int(rec["iter"]))
    return hmac.compare_digest(h.hex(), rec["hash"])


def rate_limited(addr):
    with _lock:
        now = time.time()
        fails = [t for t in _fails.get(addr, []) if now - t < WINDOW_S]
        _fails[addr] = fails
        return len(fails) >= MAX_FAILS


def record_fail(addr):
    with _lock:
        _fails.setdefault(addr, []).append(time.time())


def _load_sessions():
    data = common.read_json(_sessions_path(), {})
    now = time.time()
    return {k: v for k, v in data.items() if v.get("expires", 0) > now and not v.get("revoked")}


def new_session(addr, agent):
    token = secrets.token_urlsafe(32)
    with _lock:
        s = _load_sessions()
        s[hashlib.sha256(token.encode()).hexdigest()] = {"created": time.time(), "expires": time.time() + SESSION_TTL_S,
                                                         "addr": addr, "agent": (agent or "")[:120], "id": secrets.token_hex(4)}
        common.atomic_write_json(_sessions_path(), s)
    return token


def session_for(token):
    if not token or len(token) > 100:
        return None
    s = _load_sessions().get(hashlib.sha256(token.encode()).hexdigest())
    return s


def revoke(token):
    with _lock:
        s = _load_sessions()
        s.pop(hashlib.sha256((token or "").encode()).hexdigest(), None)
        common.atomic_write_json(_sessions_path(), s)


def revoke_all():
    with _lock:
        common.atomic_write_json(_sessions_path(), {})


def list_sessions():
    return [{"id": v["id"], "addr": v["addr"], "agent": v["agent"], "created": int(v["created"]), "expires": int(v["expires"])}
            for v in _load_sessions().values()]


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "revoke-all":
        revoke_all()
        print("Tutte le sessioni Jarvis Mobile sono state revocate.")
        return
    print("Imposta la password di Jarvis Mobile (minimo 10 caratteri). Non viene mostrata e non lascia il PC.")
    a = getpass.getpass("Password: ")
    b = getpass.getpass("Ripeti: ")
    if a != b:
        print("Le due password non coincidono. Nulla e' stato cambiato.")
        sys.exit(1)
    set_password(a)
    print("Password impostata. Le sessioni precedenti sono state revocate.")


if __name__ == "__main__":
    main()
