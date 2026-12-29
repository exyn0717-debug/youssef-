"""Google OAuth 2.0 / OpenID Connect integration.

Authlib keeps the OAuth state in the signed Starlette session. The callback also
requires a verified Google email before a local user is created.
"""
from __future__ import annotations

from typing import Any

from authlib.integrations.starlette_client import OAuth
from fastapi import Request

from .config import Settings


class GoogleAuth:
    def __init__(self, settings: Settings):
        self.settings = settings
        if bool(settings.google_client_id) != bool(settings.google_client_secret):
            raise ValueError("Set both GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET")
        if settings.google_enabled and settings.environment not in {"development", "dev", "test"}:
            callback = settings.google_redirect_uri or (
                settings.public_origin + "/api/auth/google/callback"
                if settings.public_origin
                else ""
            )
            if not callback.startswith("https://"):
                raise ValueError("Google OAuth requires an HTTPS callback outside development")
        self.oauth = OAuth()
        self.client = None
        if settings.google_enabled:
            self.client = self.oauth.register(
                name="google",
                client_id=settings.google_client_id,
                client_secret=settings.google_client_secret,
                # Google's OIDC endpoints are stable. Supplying them directly
                # avoids a discovery request before the authorization redirect.
                authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
                access_token_url="https://oauth2.googleapis.com/token",
                userinfo_endpoint="https://openidconnect.googleapis.com/v1/userinfo",
                jwks_uri="https://www.googleapis.com/oauth2/v3/certs",
                issuer="https://accounts.google.com",
                client_kwargs={"scope": "openid email profile"},
            )

    @property
    def enabled(self) -> bool:
        return self.client is not None

    def redirect_uri(self, request: Request) -> str:
        if self.settings.google_redirect_uri:
            return self.settings.google_redirect_uri
        if self.settings.public_origin:
            return self.settings.public_origin + "/api/auth/google/callback"
        return str(request.base_url).rstrip("/") + "/api/auth/google/callback"

    async def start(self, request: Request):
        if not self.enabled:
            raise RuntimeError("Google OAuth is not configured")
        # Authlib stores and validates the random OAuth state in the session.
        return await self.client.authorize_redirect(request, self.redirect_uri(request))

    async def complete(self, request: Request) -> dict[str, Any]:
        if not self.enabled:
            raise RuntimeError("Google OAuth is not configured")
        token = await self.client.authorize_access_token(request)
        profile = token.get("userinfo")
        if not profile:
            profile = await self.client.userinfo(token=token)
        if not isinstance(profile, dict) or not profile.get("sub"):
            raise ValueError("Google did not return a valid OpenID profile")
        # Do not create or link an account from an unverified email address.
        if profile.get("email_verified") is not True:
            raise ValueError("Google email is not verified")
        return profile
