import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    data: Path
    origin: str
    socket: Path
    timeout: int = 100
    maintenance: Path = Path("/run/portion-maintenance")

    @classmethod
    def env(cls):
        origin = os.environ.get("PORTION_ORIGIN", "http://127.0.0.1:8765").rstrip("/")
        u = urlsplit(origin)
        if (
            not u.hostname
            or u.username
            or u.password
            or u.path
            or u.query
            or u.fragment
            or (
                u.scheme != "https"
                and not (u.scheme == "http" and u.hostname in {"localhost", "127.0.0.1", "::1"})
            )
        ):
            raise ValueError("PORTION_ORIGIN must be HTTPS, or HTTP on loopback")
        return cls(
            Path(os.environ.get("PORTION_DATA", "./data")).resolve(),
            origin,
            Path(os.environ.get("PORTION_SOCKET", "/run/portion-codex/worker.sock")),
        )
