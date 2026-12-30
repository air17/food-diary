"""Opt-in reminders per authenticated installation. Push providers receive an empty signal."""

import asyncio
import base64
import http.client
import json
import logging
import re
import secrets
import time
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .db import tokenhash

DEFAULT = ["13:30", "20:30"]
SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders(
 session TEXT PRIMARY KEY REFERENCES sessions(token) ON DELETE CASCADE,
 endpoint TEXT UNIQUE NOT NULL, times TEXT NOT NULL, zone TEXT NOT NULL, since INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS reminder_events(
 id TEXT PRIMARY KEY, session TEXT NOT NULL REFERENCES reminders(session) ON DELETE CASCADE,
 slot TEXT NOT NULL, due INTEGER NOT NULL, next_try INTEGER NOT NULL,
 state TEXT NOT NULL, snooze TEXT, UNIQUE(session,slot));
CREATE INDEX IF NOT EXISTS reminder_next ON reminder_events(state,next_try);
"""


class Prefs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endpoint: str = Field(max_length=2200)
    times: list[str] = Field(min_length=1, max_length=6)
    zone: str = Field(max_length=100)


class Zone(BaseModel):
    zone: str = Field(max_length=100)


def endpoint_parts(endpoint):
    try:
        u = urlsplit(endpoint)
        host = u.hostname or ""
        allowed = host in {
            "fcm.googleapis.com",
            "updates.push.services.mozilla.com",
            "web.push.apple.com",
        } or host.endswith((".notify.windows.com", ".push.apple.com"))
        if (
            not allowed
            or u.scheme != "https"
            or u.netloc != host
            or not u.path.startswith("/")
            or u.fragment
            or not endpoint.isascii()
            or any(ord(ch) <= 32 or ord(ch) == 127 for ch in endpoint)
        ):
            raise ValueError
        return host, u.path + ("?" + u.query if u.query else "")
    except ValueError:
        raise HTTPException(422, "Неизвестная служба push-уведомлений") from None


def zone(name):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, "Не удалось определить часовой пояс") from None


def public_key(key):
    data = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def signing_key(c):
    row = c.execute("SELECT v FROM meta WHERE k='reminder_key'").fetchone()
    if row:
        return serialization.load_pem_private_key(row[0].encode(), password=None)
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    c.execute("INSERT INTO meta VALUES('reminder_key',?)", (pem,))
    return key


def deliver(endpoint, key, origin):
    host, path = endpoint_parts(endpoint)
    jwt_token = jwt.encode(
        {"aud": "https://" + host, "exp": int(time.time()) + 600, "sub": origin}, key, algorithm="ES256"
    )
    conn = http.client.HTTPSConnection(host, timeout=5)
    try:
        conn.request(
            "POST",
            path,
            body=b"",
            headers={
                "Authorization": f"vapid t={jwt_token}, k={public_key(key)}",
                "TTL": "240",
                "Urgency": "normal",
            },
        )
        return conn.getresponse().status
    finally:
        conn.close()


def event(c, sid, slot, due):
    eid = secrets.token_urlsafe(24)
    c.execute(
        "INSERT OR IGNORE INTO reminder_events(id,session,slot,due,next_try,state) VALUES(?,?,?,?,?,'new')",
        (eid, sid, slot, due, due),
    )
    return c.execute("SELECT id FROM reminder_events WHERE session=? AND slot=?", (sid, slot)).fetchone()[0]


def enqueue(store, stamp):
    with store.open(write=True) as c:
        c.execute(
            "DELETE FROM reminders WHERE session IN (SELECT token FROM sessions WHERE expires<=?)", (stamp,)
        )
        c.execute("DELETE FROM reminder_events WHERE due<?", (stamp - 3 * 86400,))
        for sub in c.execute("SELECT * FROM reminders"):
            local = datetime.fromtimestamp(stamp, zone(sub["zone"]))
            for hhmm in json.loads(sub["times"]):
                h, m = map(int, hhmm.split(":"))
                # One delivery per local calendar slot, including a repeated hour in autumn.
                passed = (local.hour * 60 + local.minute - (h * 60 + m)) * 60 + local.second
                due = stamp - passed
                actual_slot = datetime.fromtimestamp(due, local.tzinfo)
                if (
                    0 <= passed <= 240
                    and due >= sub["since"]
                    and actual_slot.date() == local.date()
                    and actual_slot.strftime("%H:%M") == hhmm
                ):
                    event(c, sub["session"], f"{local.date()}:{hhmm}", due)


def send_due(store, origin, stamp, send=deliver):
    with store.open(write=True) as c:
        rows = c.execute(
            """SELECT e.id,e.session,r.endpoint FROM reminder_events e JOIN reminders r ON r.session=e.session
            JOIN sessions s ON s.token=r.session WHERE s.expires>? AND e.state='new' AND e.next_try<=? AND e.due>=? ORDER BY e.due LIMIT 20""",
            (stamp, stamp, stamp - 240),
        ).fetchall()
        if not rows:
            return
        key = signing_key(c)
    for row in rows:
        with store.open(write=True) as c:
            # At-most-once on ambiguous network/crash; explicit rejection may be retried.
            if not c.execute(
                "UPDATE reminder_events SET state='sending' WHERE id=? AND state='new'", (row["id"],)
            ).rowcount:
                continue
        try:
            status = send(row["endpoint"], key, origin)
        except (OSError, http.client.HTTPException):
            status = 0
        with store.open(write=True) as c:
            if status in (404, 410):
                c.execute(
                    "DELETE FROM reminders WHERE session=? AND endpoint=?",
                    (row["session"], row["endpoint"]),
                )
            else:
                state = (
                    "sent" if 200 <= status < 300 else "new" if status == 429 or status >= 500 else "failed"
                )
                c.execute(
                    "UPDATE reminder_events SET state=?,next_try=? WHERE id=?",
                    (state, stamp + 60, row["id"]),
                )


async def loop(store, cfg, send):
    while True:
        try:
            if not cfg.maintenance.exists():
                stamp = int(time.time())
                await asyncio.to_thread(enqueue, store, stamp)
                await asyncio.to_thread(send_due, store, cfg.origin, stamp, send)
        except Exception:
            # Don't leak endpoint URLs or subscription keys into logs.
            logging.getLogger(__name__).error("Reminder queue unavailable")
        await asyncio.sleep(20)


def routes(app, store, private, cookie):
    def sid(req):
        return tokenhash(req.cookies[cookie])

    @app.get("/api/reminders", dependencies=private)
    def prefs(req: Request):
        with store.open(write=True) as c:
            sub = c.execute("SELECT times,zone FROM reminders WHERE session=?", (sid(req),)).fetchone()
            return {
                "enabled": bool(sub),
                "times": json.loads(sub["times"]) if sub else DEFAULT,
                "zone": sub["zone"] if sub else None,
                "key": public_key(signing_key(c)),
            }

    @app.put("/api/reminders", dependencies=private)
    def enable(data: Prefs, req: Request):
        endpoint_parts(data.endpoint)
        zone(data.zone)
        times = sorted(set(data.times))
        if len(times) != len(data.times) or not all(
            re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", t) for t in times
        ):
            raise HTTPException(422, "Укажи разные часы и минуты")
        with store.open(write=True) as c:
            s = sid(req)
            c.execute("DELETE FROM reminders WHERE endpoint=? AND session<>?", (data.endpoint, s))
            c.execute(
                """INSERT INTO reminders VALUES(?,?,?,?,?) ON CONFLICT(session) DO UPDATE SET
                endpoint=excluded.endpoint,times=excluded.times,zone=excluded.zone,since=excluded.since""",
                (s, data.endpoint, json.dumps(times), data.zone, int(time.time())),
            )
        return {"ok": True}

    @app.post("/api/reminders/zone", dependencies=private)
    def change_zone(data: Zone, req: Request):
        zone(data.zone)
        with store.open(write=True) as c:
            c.execute("UPDATE reminders SET zone=? WHERE session=?", (data.zone, sid(req)))
        return {"ok": True}

    @app.delete("/api/reminders", dependencies=private)
    def disable(req: Request):
        with store.open(write=True) as c:
            c.execute("DELETE FROM reminders WHERE session=?", (sid(req),))
        return {"ok": True}

    @app.post("/api/reminders/test", dependencies=private)
    def test(req: Request):
        stamp = int(time.time())
        with store.open(write=True) as c:
            s = sid(req)
            if not c.execute("SELECT 1 FROM reminders WHERE session=?", (s,)).fetchone():
                raise HTTPException(409, "Сначала включи уведомления")
            event(c, s, f"test:{stamp // 60}", stamp)
        return {"queued": True}

    @app.get("/api/reminders/current", dependencies=private)
    def current(req: Request):
        with store.open() as c:
            row = c.execute(
                "SELECT id FROM reminder_events WHERE session=? AND due>=? AND state IN ('sending','sent') ORDER BY due DESC,rowid DESC LIMIT 1",
                (sid(req), int(time.time()) - 600),
            ).fetchone()
            return {"id": row["id"] if row else None}

    @app.post("/api/reminders/{eid}/snooze", dependencies=private)
    def snooze(eid: str, req: Request):
        stamp = int(time.time())
        with store.open(write=True) as c:
            s = sid(req)
            row = c.execute(
                "SELECT snooze FROM reminder_events WHERE id=? AND session=? AND due>? AND state IN ('sending','sent')",
                (eid, s, stamp - 24 * 3600),
            ).fetchone()
            if not row:
                raise HTTPException(410, "Это напоминание уже неактивно")
            if not row["snooze"]:
                child = event(c, s, "later:" + eid, stamp + 1800)
                c.execute("UPDATE reminder_events SET snooze=? WHERE id=?", (child, eid))
        return {"ok": True}
