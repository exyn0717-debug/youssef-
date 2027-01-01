from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from authlib.integrations.httpx_client import AsyncOAuth2Client
from authlib.jose import JsonWebKey, jwt
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


ROOT = Path(__file__).resolve().parents[1]
PROFILE = {
    "sub": "google-subject-123",
    "email": "student@example.com",
    "email_verified": True,
    "name": "Test Student",
    "picture": "",
}


def make_app(tmp_path: Path, profile: dict | None = None, signed: bool = False):
    settings = Settings(
        root=ROOT,
        data_dir=tmp_path,
        session_secret="test-secret-test-secret-test-secret-1234567890",
        google_client_id="test-client-id",
        google_client_secret="test-client-secret",
        public_origin="https://study.example.com",
        cookie_secure=False,
        environment="development",
    )
    app = create_app(settings)
    google = app.state.google_auth.client
    # Use Authlib's real state/session machinery, but replace only Google's
    # network endpoints with an in-memory OpenID provider.
    google._server_metadata_url = None
    google.server_metadata.update(
        {
            "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth",
            "token_endpoint": "https://oauth2.googleapis.com/token",
            "userinfo_endpoint": "https://openidconnect.googleapis.com/v1/userinfo",
            "jwks_uri": "https://www.googleapis.com/oauth2/v3/certs",
        }
    )
    nonce_holder = [""]
    signing_key = None
    id_claims = None
    if signed:
        signing_key = JsonWebKey.generate_key("RSA", 2048, is_private=True)
        signing_key.public_key = signing_key.private_key.public_key()
        public_key = JsonWebKey.import_key(signing_key.public_key, {"kty": "RSA"})
        now = int(time.time())
        id_claims = {
            **PROFILE,
            "iss": "https://accounts.google.com",
            "aud": "test-client-id",
            "exp": now + 3600,
            "iat": now,
            "nonce": "",
        }
        google.server_metadata.update(
            {
                "issuer": "https://accounts.google.com",
                "jwks": {"keys": [json.loads(public_key.as_json())]},
            }
        )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            token = {"access_token": "test-access-token", "token_type": "Bearer"}
            if signed:
                id_claims["nonce"] = nonce_holder[0]
                token["id_token"] = jwt.encode(
                    {"alg": "RS256"}, id_claims, signing_key
                ).decode()
            return httpx.Response(200, json=token)
        if request.url.host == "openidconnect.googleapis.com":
            return httpx.Response(200, json=profile or PROFILE)
        return httpx.Response(404, json={"error": "unexpected test request"})

    transport = httpx.MockTransport(handler)

    def client_factory(**kwargs):
        return AsyncOAuth2Client(transport=transport, **kwargs)

    google.client_cls = client_factory
    app.state.oauth_test_nonce = nonce_holder
    return app


def start_oauth(client: TestClient) -> dict[str, list[str]]:
    response = client.get("/api/auth/google", follow_redirects=False)
    assert response.status_code == 302
    location = response.headers["location"]
    assert location.startswith("https://accounts.google.com/")
    query = parse_qs(urlparse(location).query)
    assert query["client_id"] == ["test-client-id"]
    assert query["redirect_uri"] == [
        "https://study.example.com/api/auth/google/callback"
    ]
    assert query["state"][0]
    assert query["nonce"][0]
    return query


def test_content_contract_and_lecture_content(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        response = client.get("/api/bootstrap")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        payload = response.json()
        assert len(payload["subjects"]) == 16
        assert len(payload["lectures"]) == 51
        assert len(payload["questions"]) == 545
        assert len(payload["files"]) == 45
        assert payload["stats"]["questions"] == 545
        assert payload["google_auth"] is True
        assert payload["password_auth"] is False
        assert payload["student"] is None
        index = client.get("/")
        assert index.status_code == 200
        assert "window.__SERVER_MODE__=true" in index.text
        assert 'id="method-data"' in index.text
        assert all(item["published"] for item in payload["subjects"])
        assert all(item["published"] for item in payload["lectures"])
        assert all(item["published"] for item in payload["questions"])

        lecture = client.get("/api/lectures/cse013-intro").json()
        source_content = json.loads(
            (ROOT / "content" / "lecture-content.json").read_text(encoding="utf-8")
        )
        assert lecture["content"] == source_content["cse013-intro"]
        assert lecture["question_count"] > 0
        assert client.get("/api/subjects/cse013").status_code == 200

        final_revision = client.get("/api/lectures/mat121-final-revision")
        assert final_revision.status_code == 200
        final_content = final_revision.json()["content"]
        assert len(final_content["cards"][0]) == 14
        assert len(final_content["essay"]) == 14
        assert all(question.startswith(f"Lesson {(index // 2) + 1} —") for index, question in enumerate(final_content["essay"]))
        final_text = json.dumps(final_content, ensure_ascii=False)
        assert "cos²α + cos²β + cos²γ = 1" in final_text
        assert "0.1098r⁴" in final_text
        mat121 = next(subject for subject in payload["subjects"] if subject["id"] == "mat121")
        assert mat121["lecture_count"] == 7
        assert mat121["file_count"] == 12
        final_download = client.get("/api/files/lib-statics-final-revision/download")
        assert final_download.status_code == 200
        assert final_download.content == (ROOT / "content" / "library" / "mat121-final-revision.pdf").read_bytes()

        download = client.get("/api/files/lib-it-1/download")
        assert download.status_code == 200
        assert download.headers["content-type"].startswith("application/pdf")
        assert download.content == (ROOT / "content" / "library" / "cse013-lecture-1-intro.pdf").read_bytes()


def test_google_oauth_session_csrf_progress_and_logout(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        query = start_oauth(client)
        callback = client.get(
            "/api/auth/google/callback",
            params={"code": "test-code", "state": query["state"][0]},
            follow_redirects=False,
        )
        assert callback.status_code == 303
        assert callback.headers["location"] == "/#/account"
        cookie = callback.headers.get("set-cookie", "").lower()
        assert "httponly" in cookie
        assert "samesite=lax" in cookie

        me = client.get("/api/auth/me").json()["user"]
        assert me["email"] == PROFILE["email"]
        assert me["auth_provider"] == "google"
        bootstrap = client.get("/api/bootstrap").json()
        assert bootstrap["student"]["id"] == me["id"]
        csrf = bootstrap["student_csrf"]
        assert csrf

        update = {"revision": 0, "data": {"completed": ["cse013-intro"]}}
        assert client.put("/api/student/progress", json=update).status_code == 403
        assert client.put(
            "/api/student/progress", json=update, headers={"X-Method-CSRF": "wrong"}
        ).status_code == 403
        saved = client.put(
            "/api/student/progress", json=update, headers={"X-Method-CSRF": csrf}
        )
        assert saved.status_code == 200
        assert saved.json()["revision"] == 1

        conflict = client.put(
            "/api/student/progress", json=update, headers={"X-Method-CSRF": csrf}
        )
        assert conflict.status_code == 409
        assert conflict.json()["revision"] == 1
        progress = client.get("/api/student/progress").json()
        assert progress["revision"] == 1
        assert progress["data"]["completed"] == ["cse013-intro"]

        assert client.post("/api/student/logout").status_code == 403
        assert client.post(
            "/api/student/logout", headers={"X-Method-CSRF": csrf}
        ).status_code == 200
        assert client.get("/api/auth/me").json()["user"] is None
        assert client.get("/api/student/progress").status_code == 401


def test_signed_id_token_validates_nonce_and_issuer(tmp_path):
    app = make_app(tmp_path, signed=True)
    with TestClient(app) as client:
        query = start_oauth(client)
        app.state.oauth_test_nonce[0] = query["nonce"][0]
        response = client.get(
            "/api/auth/google/callback",
            params={"code": "test-code", "state": query["state"][0]},
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert response.headers["location"] == "/#/account"
        assert client.get("/api/auth/me").json()["user"]["email"] == PROFILE["email"]


def test_oauth_rejects_bad_state_and_unverified_email(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        query = start_oauth(client)
        bad = client.get(
            "/api/auth/google/callback",
            params={"code": "test-code", "state": "not-the-original-state"},
            follow_redirects=False,
        )
        assert bad.status_code == 303
        assert bad.headers["location"] == "/#/login?error=google"
        assert client.get("/api/auth/me").json()["user"] is None

    unverified_app = make_app(tmp_path / "unverified", profile={**PROFILE, "email_verified": False})
    with TestClient(unverified_app) as client:
        query = start_oauth(client)
        response = client.get(
            "/api/auth/google/callback",
            params={"code": "test-code", "state": query["state"][0]},
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert response.headers["location"] == "/#/login?error=google"
        assert client.get("/api/auth/me").json()["user"] is None


def test_google_disabled_and_password_endpoints_are_explicit(tmp_path):
    settings = Settings(
        root=ROOT,
        data_dir=tmp_path,
        session_secret="test-secret-test-secret-test-secret-1234567890",
        cookie_secure=False,
        environment="development",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        assert client.get("/api/auth/google").status_code == 503
        assert client.get("/api/bootstrap").json()["google_auth"] is False
        assert client.post("/api/student/login", json={}).status_code == 501
        assert client.post("/api/student/register", json={}).status_code == 501


def test_static_asset_paths_cannot_be_controlled_by_query_or_file_metadata(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        for filename in ("app.css", "app.js", "experience.js", "assistant.js"):
            response = client.get("/" + filename + "?filename=../../etc/passwd")
            assert response.status_code == 200
            assert response.content == (ROOT / filename).read_bytes()
        original = app.state.content.files[0]["url"]
        app.state.content.files[0]["url"] = "../../etc/passwd"
        assert client.get("/api/files/" + app.state.content.files[0]["id"] + "/download").status_code == 400
        app.state.content.files[0]["url"] = original


def test_static_edition_does_not_inject_server_mode():
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    assert "window.__STATIC_WEB__=true" in html
    assert "window.__SERVER_MODE__" not in html


def test_production_requires_a_stable_session_secret(monkeypatch, tmp_path):
    for name in (
        "METHOD_SESSION_SECRET",
        "METHOD_PUBLIC_ORIGIN",
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "GOOGLE_REDIRECT_URI",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("METHOD_ENV", "production")
    monkeypatch.setenv("METHOD_DATA_DIR", str(tmp_path))
    with pytest.raises(RuntimeError, match="METHOD_SESSION_SECRET"):
        Settings.from_env(ROOT)


def test_it_final_bank_v2_is_valid_english_and_preserves_other_questions(tmp_path):
    app = make_app(tmp_path)
    data = app.state.content.data
    final = [
        question
        for question in data["questions"]
        if question.get("subject_id") == "cse013"
        and "cse013-final-bank" in (question.get("lecture_ids") or [])
    ]
    assert len(final) == 60
    assert len({question["id"] for question in final}) == 60
    assert len({question["prompt"].strip().lower() for question in final}) == 60
    for chapter, expected in {1: 20, 2: 10, 3: 12, 4: 8, 5: 10}.items():
        assert sum(question["chapter"] == chapter for question in final) == expected
    arabic = re.compile(r"[\u0600-\u06FF]")
    for question in final:
        assert not arabic.search(question["prompt"])
        assert len(question["options"]) == 4
        assert len(set(question["options"])) == 4
        assert all(not arabic.search(option) for option in question["options"])
        assert 0 <= question["correct"] < 4
        assert question["explanation"]
        assert not arabic.search(question["explanation"])
        assert question["difficulty"] in {"easy", "medium", "hard"}
        assert question["published"] is True
        assert not question.get("prompt_ar")
        assert not question.get("options_ar")
        assert not question.get("explanation_ar")
    assert {question["difficulty"] for question in final} == {"easy", "medium", "hard"}
    assert len({question["correct"] for question in final}) == 4
    other_cse013 = [
        question
        for question in data["questions"]
        if question.get("subject_id") == "cse013"
        and "cse013-final-bank" not in (question.get("lecture_ids") or [])
    ]
    assert len(other_cse013) == 17
    assert sum(question["lecture_id"] == "cse013-number-systems" for question in other_cse013) == 15
    assert sum(question["lecture_id"] == "cse013-hardware" for question in other_cse013) == 2
