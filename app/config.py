"""Runtime configuration for the optional FastAPI edition.

Credentials and signing keys are read from the environment, never from the
repository. The static HTML edition does not import this module.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parent.parent


def _bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _https_origin(value: str, name: str) -> str:
    value = value.strip().rstrip("/")
    if not value:
        return ""
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValueError(f"{name} must be an HTTPS origin such as https://study.example.com")
    return value


@dataclass(frozen=True)
class Settings:
    root: Path = ROOT
    data_dir: Path | None = None
    session_secret: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""
    public_origin: str = ""
    cookie_secure: bool = True
    environment: str = "production"

    @property
    def database_path(self) -> Path:
        return (self.data_dir or self.root / "data") / "method.sqlite3"

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @classmethod
    def from_env(cls, root: Path = ROOT) -> "Settings":
        environment = os.getenv("METHOD_ENV", "production").strip().lower()
        development = environment in {"development", "dev", "test"}
        data_dir = os.getenv("METHOD_DATA_DIR")
        session_secret = os.getenv("METHOD_SESSION_SECRET", "").strip()
        if not session_secret:
            if not development:
                raise RuntimeError(
                    "METHOD_SESSION_SECRET is required in production. "
                    "Generate a random secret and keep it in the server environment."
                )
            # A random development key is intentionally ephemeral. Production
            # must use a stable key so restarts and multiple workers keep sessions.
            session_secret = secrets.token_urlsafe(48)
        if len(session_secret) < 32:
            raise ValueError("METHOD_SESSION_SECRET must contain at least 32 characters")

        public_origin = _https_origin(os.getenv("METHOD_PUBLIC_ORIGIN", ""), "METHOD_PUBLIC_ORIGIN")
        redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", "").strip()
        if redirect_uri:
            parsed = urlparse(redirect_uri)
            local_http = (
                development
                and parsed.scheme == "http"
                and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            )
            if (parsed.scheme != "https" and not local_http) or not parsed.netloc:
                raise ValueError("GOOGLE_REDIRECT_URI must be an HTTPS callback URL (localhost HTTP is allowed in --dev)")
        google_client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
        google_client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
        if bool(google_client_id) != bool(google_client_secret):
            raise ValueError("Set both GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET")
        if google_client_id and not development and not public_origin and not redirect_uri:
            raise RuntimeError(
                "Set METHOD_PUBLIC_ORIGIN or GOOGLE_REDIRECT_URI so the Google callback uses HTTPS"
            )
        cookie_secure = _bool("METHOD_COOKIE_SECURE", not development)
        if not development and not cookie_secure:
            raise ValueError("METHOD_COOKIE_SECURE must be enabled in production; use --dev for local HTTP")
        return cls(
            root=root,
            data_dir=Path(data_dir) if data_dir else root / "data",
            session_secret=session_secret,
            google_client_id=google_client_id,
            google_client_secret=google_client_secret,
            google_redirect_uri=redirect_uri,
            public_origin=public_origin,
            cookie_secure=cookie_secure,
            environment=environment,
        )
