import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque

from .db import enc, dec, tokenhash

SESSION_TTL = 30 * 24 * 3600
COOKIE = "portion_session"


def password_set(c, password):
    if not 12 <= len(password) <= 512:
        raise ValueError("Пароль должен содержать от 12 до 512 символов")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=1, maxmem=128 * 1024 * 1024)
    c.execute(
        "INSERT OR REPLACE INTO meta VALUES('pw',?)", (enc({"salt": salt.hex(), "hash": digest.hex()}),)
    )
    c.execute("DELETE FROM sessions")


def password_ok(c, password):
    row = c.execute("SELECT v FROM meta WHERE k='pw'").fetchone()
    if not row:
        return False
    saved = dec(row[0])
    guess = hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(saved["salt"]), n=32768, r=8, p=1, maxmem=128 * 1024 * 1024
    )
    return hmac.compare_digest(guess.hex(), saved["hash"])


DEVICE_TTL = 365 * 86400


def invite(c, ttl=3600):
    now = int(time.time())
    code = secrets.token_urlsafe(32)
    c.execute("DELETE FROM invites WHERE expires<=?", (now,))
    c.execute("INSERT INTO invites VALUES(?,?)", (tokenhash(code), now + ttl))
    return code


def session_new(c, ttl=SESSION_TTL):
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    expires = int(time.time()) + ttl
    c.execute("DELETE FROM sessions WHERE expires<?", (int(time.time()),))
    c.execute("INSERT INTO sessions VALUES(?,?,?)", (tokenhash(token), csrf, expires))
    return token, csrf


class RateLimit:
    """Bounded process-local login rate limit for the single-owner/single-process deployment."""

    def __init__(self):
        self.hits = defaultdict(deque)

    def allow(self, key):
        t = time.monotonic()
        q = self.hits[key]
        while q and q[0] < t - 900:
            q.popleft()
        if len(q) >= 9:
            return False
        for k in list(self.hits) if len(self.hits) > 512 else ():
            if k != key and self.hits[k][-1] < t - 900:
                del self.hits[k]
        if len(self.hits) > 1024:
            return False
        q.append(t)
        return True
