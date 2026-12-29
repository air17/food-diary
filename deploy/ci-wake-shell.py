#!/usr/bin/python3 -I
"""Restricted login shell for portion-wake. It never interprets a remote command."""

import http.client
import json
import os
import pwd
import re
import stat
import sys
from pathlib import Path

STATE = Path("/var/lib/portion-ci-wake")
CURRENT = Path("/opt/portion/current")
RELEASES = Path("/opt/portion/releases")
MAINTENANCE = Path("/run/portion-maintenance")
SHA = re.compile(r"[0-9a-f]{40}")


def signal(path):
    # The directory and existing regular inode belong to root. This user can
    # only write this file, not create/rename/delete anything next to it.
    flags = os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "wb", buffering=0) as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise OSError("Not a regular wake file")
        f.write(b"wake\n")


def active_sha(current, releases):
    if not current.is_symlink():
        return None
    target = current.resolve(strict=True)
    if target.parent != releases or not SHA.fullmatch(target.name) or not (target / ".ready").is_file():
        return None
    return target.name


def healthy(config):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.\-]*(?::[0-9]{1,5})?", config["host"]):
        return False
    if type(config["port"]) is not int or not (1024 <= config["port"] <= 65535):
        return False
    conn = http.client.HTTPConnection("127.0.0.1", config["port"], timeout=2)
    try:
        # Fixed path, fixed loopback destination, no cookies, proxies or redirects.
        conn.request("GET", "/healthz", headers={"Host": config["host"], "Connection": "close"})
        reply = conn.getresponse()
        return reply.status == 200 and json.loads(reply.read(257)) == {"status": "ok"}
    finally:
        conn.close()


def receipt(current, releases, maintenance, config):
    if maintenance.exists():
        return "pending"
    before = active_sha(current, releases)
    if not before or not healthy(config):
        return "pending"
    return before if not maintenance.exists() and active_sha(current, releases) == before else "pending"


def main(args, original):
    # sshd runs the account's own shell with -c and our fixed ForceCommand. An
    # interactive session, subsystem, 'wake <args>' or any other input is denied.
    if args != ["-c", "portion-ci-gate"] or original not in {"wake", "status"}:
        return 2
    if os.getuid() == 0 or os.getuid() != pwd.getpwnam("portion-wake").pw_uid:
        return 2
    if original == "wake":
        signal(STATE / "request")
        print("queued")
    else:
        config = json.loads((STATE / "health.json").read_text())
        print(receipt(CURRENT, RELEASES, MAINTENANCE, config))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:], os.environ.get("SSH_ORIGINAL_COMMAND")))
    except (OSError, ValueError, KeyError, RuntimeError, http.client.HTTPException):
        # No host paths, state, response bodies or configuration in the remote reply.
        sys.exit(1)
