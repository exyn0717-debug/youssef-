"""FastAPI entry point for the optional server edition.

The static HTML edition remains usable without this module. The server injects
only a mode flag into the existing index page; the frontend keeps its current
routes, study experience, and API contracts.
"""
from __future__ import annotations

import logging
import secrets
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from .auth import GoogleAuth
from .config import Settings
from .content import ContentStore
from .db import RevisionConflict, Store


logger = logging.getLogger(__name__)


class ProgressUpdate(BaseModel):
    revision: int = Field(ge=0)
    data: dict[str, Any]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    if settings.environment not in {"development", "dev", "test"}:
        if len(settings.session_secret) < 32:
            raise ValueError("A stable session secret of at least 32 characters is required")
        if not settings.cookie_secure:
            raise ValueError("Secure cookies are required outside development")
    root = settings.root.resolve()
    store = Store(settings.database_path)
    content = ContentStore(root)
    google = GoogleAuth(settings)

    app = FastAPI(title="ENG YOUSSEF", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.store = store
    app.state.content = content
    app.state.google_auth = google
    # Lax is required for the top-level Google callback to receive the signed
    # session cookie. All state-changing student APIs also require a CSRF token.
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        same_site="lax",
        https_only=settings.cookie_secure,
        max_age=60 * 60 * 24 * 30,
        path="/",
    )

    @app.middleware("http")
    async def api_cache_control(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def current_user(request: Request) -> dict[str, Any] | None:
        user_id = request.session.get("user_id")
        if not user_id:
            return None
        user = store.get_user(user_id)
        if not user:
            request.session.clear()
        return user

    def csrf_token(request: Request) -> str:
        token = request.session.get("csrf")
        if not token:
            token = secrets.token_urlsafe(32)
            request.session["csrf"] = token
        return token

    def require_user(request: Request) -> dict[str, Any]:
        user = current_user(request)
        if not user:
            raise HTTPException(status_code=401, detail="Authentication required")
        return user

    def require_csrf(request: Request, supplied: str | None) -> None:
        expected = request.session.get("csrf")
        if not expected or not supplied or not secrets.compare_digest(
            expected.encode("utf-8"), supplied.encode("utf-8")
        ):
            raise HTTPException(status_code=403, detail="Invalid CSRF token")

    def index_html() -> str:
        html = (root / "index.html").read_text(encoding="utf-8")
        flag = "<script>window.__SERVER_MODE__=true;</script>"
        return html.replace("<head>", "<head>" + flag, 1)

    @app.get("/api/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/bootstrap", tags=["content"])
    def bootstrap(request: Request) -> dict[str, Any]:
        user = current_user(request)
        payload = content.bootstrap()
        payload.update(
            {
                "student": user,
                "student_csrf": csrf_token(request) if user else "",
                "csrf": csrf_token(request) if user else "",
                "admin": False,
                "google_auth": google.enabled,
                # This server intentionally implements Google only. Password
                # forms stay hidden instead of pretending to authenticate.
                "password_auth": False,
            }
        )
        return payload

    @app.get("/api/subjects/{subject_id}", tags=["content"])
    def subject_detail(subject_id: str) -> dict[str, Any]:
        detail = content.subject_detail(subject_id)
        if not detail:
            raise HTTPException(status_code=404, detail="Subject not found")
        return detail

    @app.get("/api/lectures/{lecture_id}", tags=["content"])
    def lecture_detail(lecture_id: str) -> dict[str, Any]:
        detail = content.lecture_detail(lecture_id)
        if not detail:
            raise HTTPException(status_code=404, detail="Lecture not found")
        return detail

    @app.get("/api/search", tags=["content"])
    def search(q: str = "", lang: str = "ar") -> dict[str, Any]:
        return {"results": content.search(q, lang if lang in {"ar", "en"} else "ar")}

    @app.get("/api/files/{file_id}/download", tags=["content"])
    def download_file(file_id: str, inline: bool = False) -> FileResponse:
        file = next((item for item in content.files if item.get("id") == file_id), None)
        if not file or not file.get("url"):
            raise HTTPException(status_code=404, detail="File not found")
        relative = Path(str(file["url"]))
        if relative.is_absolute() or ".." in relative.parts:
            raise HTTPException(status_code=400, detail="Invalid file path")
        path = (root / relative).resolve()
        try:
            path.relative_to(root)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid file path")
        if not path.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        return FileResponse(
            path,
            media_type=file.get("mime") or "application/octet-stream",
            filename=file.get("original_name") or path.name,
            content_disposition_type="inline" if inline else "attachment",
        )

    @app.get("/api/auth/google", tags=["auth"])
    async def google_start(request: Request):
        if not google.enabled:
            raise HTTPException(status_code=503, detail="Google OAuth is not configured")
        try:
            # Authlib generates and stores both state and nonce in the signed
            # session, then validates them during authorize_access_token.
            return await google.start(request)
        except Exception as exc:
            logger.warning("Could not start Google OAuth (%s)", type(exc).__name__)
            return RedirectResponse("/#/login?error=google", status_code=303)

    @app.get("/api/auth/google/callback", tags=["auth"])
    async def google_callback(request: Request):
        try:
            profile = await google.complete(request)
            user = store.upsert_google_user(profile)
        except Exception as exc:
            # Do not expose OAuth tokens, profile data, or database details.
            logger.warning("Google OAuth callback failed (%s)", type(exc).__name__)
            return RedirectResponse("/#/login?error=google", status_code=303)
        # Prevent session fixation and discard the one-time OAuth state.
        request.session.clear()
        request.session["user_id"] = user["id"]
        request.session["csrf"] = secrets.token_urlsafe(32)
        return RedirectResponse("/#/account", status_code=303)

    @app.get("/api/auth/me", tags=["auth"])
    def auth_me(request: Request) -> dict[str, Any]:
        return {"user": current_user(request)}

    @app.get("/api/student/progress", tags=["student"])
    def get_progress(request: Request) -> dict[str, Any]:
        user = require_user(request)
        return {**store.get_progress(user["id"]), "user": user, "csrf": csrf_token(request)}

    @app.put("/api/student/progress", tags=["student"])
    def put_progress(
        request: Request,
        update: ProgressUpdate,
        x_method_csrf: str | None = Header(default=None, alias="X-Method-CSRF"),
    ) -> dict[str, Any]:
        user = require_user(request)
        require_csrf(request, x_method_csrf)
        try:
            result = store.put_progress(user["id"], update.revision, update.data)
        except RevisionConflict as conflict:
            return JSONResponse(
                status_code=409,
                content={"detail": "Newer progress exists", "revision": conflict.revision, "data": conflict.data},
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return {**result, "user": user, "csrf": csrf_token(request)}

    @app.post("/api/student/logout", tags=["student"])
    def logout(
        request: Request,
        x_method_csrf: str | None = Header(default=None, alias="X-Method-CSRF"),
    ) -> dict[str, bool]:
        require_user(request)
        require_csrf(request, x_method_csrf)
        request.session.clear()
        return {"ok": True}

    # Password authentication is intentionally not implied by the Google-only
    # server. The frontend hides those forms when password_auth is false.
    @app.post("/api/student/login", tags=["student"])
    @app.post("/api/student/register", tags=["student"])
    def password_auth_unavailable() -> JSONResponse:
        return JSONResponse(status_code=501, content={"detail": "Use Google sign-in on this server"})

    @app.get("/", include_in_schema=False)
    @app.get("/index.html", include_in_schema=False)
    def index() -> HTMLResponse:
        # Keep method-data in the response: lecture.html reads it directly.
        return HTMLResponse(index_html(), headers={"Cache-Control": "no-cache"})

    @app.get("/lecture.html", include_in_schema=False)
    def lecture_page() -> FileResponse:
        return FileResponse(root / "lecture.html")

    def static_asset(filename: str):
        # Keep the filename server-side; never accept it as a request parameter.
        def asset() -> FileResponse:
            return FileResponse(root / filename, headers={"Cache-Control": "no-cache"})

        return asset

    for filename in ("app.css", "app.js", "experience.js", "assistant.js"):
        app.get("/" + filename, include_in_schema=False)(static_asset(filename))

    for mount_name in ("assets", "content", "vendor", "it-sort"):
        directory = root / mount_name
        if directory.exists():
            app.mount("/" + mount_name, StaticFiles(directory=directory), name=mount_name)

    return app


app = create_app()
