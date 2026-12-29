#!/usr/bin/env python3
"""Pull exact green main SHA. This bootstrapped helper is root-owned; the fetch process is never root."""

import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


opener = urllib.request.build_opener(NoRedirect())
MAX = 48 * 1024 * 1024


def read(url, token=None, redirect=False):
    headers = {"User-Agent": "portion-private-deployer", "Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, headers=headers)
    try:
        response = opener.open(req, timeout=30)
    except urllib.error.HTTPError as ex:
        if redirect and ex.code in (301, 302, 303, 307, 308):
            dest = ex.headers.get("Location", "")
            d = urllib.parse.urlsplit(dest)
            if d.scheme != "https" or d.hostname != "codeload.github.com" or d.username or d.password:
                raise RuntimeError("Unexpected archive redirect")
            return read(dest)  # Do not forward the private GitHub token across hosts.
        raise RuntimeError(f"GitHub HTTP {ex.code}; current release unchanged") from None
    with response as r:
        content = r.read(MAX + 1)
        if len(content) > MAX:
            raise RuntimeError("Archive/response too large")
        return content


def safe_runtime(name):
    parts = name.split("/")
    if len(parts) < 2 or any(p in (".", "..", "") for p in parts):
        return None
    n = "/".join(parts[1:])
    if n == "requirements.txt":
        return n
    if n.startswith("portion/") and (
        n.endswith(".py") or (n.startswith("portion/web/") and n.endswith((".css", ".js", ".svg", ".html")))
    ):
        return n
    return None


def green(runs, digest):
    rows = [
        r
        for r in runs
        if r.get("head_sha") == digest and r.get("event") == "push" and r.get("head_branch") == "main"
    ]
    return bool(rows and rows[0].get("status") == "completed" and rows[0].get("conclusion") == "success")


def main():
    if os.getuid() == 0:
        raise RuntimeError("Run fetch as portion-deploy, not root")
    Path("/var/lib/portion-deploy/candidate").unlink(missing_ok=True)
    repo = os.environ.get("PORTION_REPOSITORY", "")
    if not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", repo):
        raise RuntimeError("Set PORTION_REPOSITORY")
    token_file = Path("/etc/portion/repo-token")
    token = token_file.read_text().strip() if token_file.exists() else None
    api = "https://api.github.com/repos/" + repo

    def data(p):
        return json.loads(read(api + p, token))

    digest = data("/commits/main")["sha"]
    if not re.fullmatch("[a-f0-9]{40}", digest):
        raise RuntimeError("Invalid revision")
    rel = Path("/opt/portion/releases") / digest
    active = Path("/opt/portion/current")
    if active.is_symlink() and active.resolve() == rel.resolve():
        print("Already current")
        return
    runs = data(
        "/actions/workflows/ci.yml/runs?"
        + urllib.parse.urlencode(dict(branch="main", event="push", head_sha=digest, per_page=20))
    )["workflow_runs"]
    if not green(runs, digest):
        print("Waiting for successful push CI of current main")
        return
    if not (rel / ".ready").is_file():
        blob = read(api + "/tarball/" + digest, token, redirect=True)
        rel.mkdir(mode=0o755, exist_ok=True)
        if rel.is_symlink():
            raise RuntimeError("Unexpected release directory")
        seen = set()
        total = 0
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as ar:
            for m in ar:
                local = safe_runtime(m.name)
                if not local:
                    continue
                if not m.isfile() or m.size > 5 * 1024 * 1024 or local in seen:
                    raise RuntimeError("Invalid release entry")
                total += m.size
                if total > MAX:
                    raise RuntimeError("Expanded release too large")
                seen.add(local)
                p = rel / local
                if not p.resolve().is_relative_to(rel.resolve()) or p.is_symlink():
                    raise RuntimeError("Unexpected release path")
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(ar.extractfile(m).read())
        if not {"requirements.txt", "portion/app.py", "portion/web/index.html"}.issubset(seen):
            raise RuntimeError("Incomplete runtime archive")
        safe_env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": "/var/lib/portion-deploy"}
        subprocess.run(["/usr/local/lib/portion/build-release.sh", str(rel)], check=True, env=safe_env)
    if data("/commits/main")["sha"] != digest:
        print("Main advanced; deferring activation")
        return
    target = Path("/var/lib/portion-deploy/candidate")
    with tempfile.NamedTemporaryFile("w", dir=target.parent, prefix=".candidate-", delete=False) as t:
        t.write(digest + "\n")
        name = t.name
    os.replace(name, target)
    print("Staged verified CI SHA " + digest)


if __name__ == "__main__":
    try:
        main()
    except Exception as ex:
        # Never print token, redirect URL, private response or environment.
        print(
            str(ex) if isinstance(ex, RuntimeError) else "Could not stage release: " + type(ex).__name__,
            file=sys.stderr,
        )
        sys.exit(1)
