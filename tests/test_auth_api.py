"""Exercise the account endpoints against an isolated user collection."""
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "backend"))
    monkeypatch.setenv("MONGO_URL", "invalid://offline")
    import auth
    from routes import auth_routes, user_routes

    records = {}

    def insert(record):
        record["_id"] = "test-user"
        records[record["email"]] = record.copy()
        return Mock(inserted_id=record["_id"])

    users = Mock()
    users.find_one.side_effect = lambda query: records.get(query["email"])
    users.insert_one.side_effect = insert

    def update(query, operations):
        record = next(r for r in records.values() if r["_id"] == query["_id"])
        record.update(operations.get("$set", {}))
        for key in operations.get("$unset", {}):
            record.pop(key, None)
        for key, value in operations.get("$inc", {}).items():
            record[key] = record.get(key, 0) + value

    users.update_one.side_effect = update
    mail = Mock(return_value=True)
    monkeypatch.setattr(auth_routes, "send_otp_email", mail)
    monkeypatch.setattr(auth, "users_collection", users)
    monkeypatch.setattr(auth_routes, "users_collection", users)
    app = FastAPI()
    app.include_router(auth_routes.router, prefix="/api/auth")
    app.include_router(user_routes.router, prefix="/api/users")
    return TestClient(app), mail


def test_login_checks_password_and_profile(client):
    client, mail = client
    credentials = {"email": "researcher@example.org", "password": "isolated-test-password"}
    assert client.post("/api/auth/register", json=credentials).status_code == 200
    assert client.post("/api/auth/register", json=credentials).status_code == 400
    otp = mail.call_args.kwargs["otp_code"]
    verified = client.post("/api/auth/verify-otp", json={"email": credentials["email"], "otp": otp})
    assert verified.status_code == 200
    wrong = {**credentials, "password": "wrong"}
    assert client.post("/api/auth/login", json=wrong).status_code == 401
    login = client.post("/api/auth/login", json=credentials)
    assert login.status_code == 200
    token = login.json()["access_token"]
    profile = client.get("/api/users/profile", headers={"Authorization": f"Bearer {token}"})
    assert profile.status_code == 200
    assert profile.json()["email"] == credentials["email"]
    assert "hashed_password" not in profile.json()
    assert client.get("/api/users/profile", headers={"Authorization": "Bearer dev_token_1"}).status_code == 401


@pytest.mark.parametrize("password", ["", "   ", "界" * 25])
def test_invalid_registration_password(client, password):
    client, _ = client
    result = client.post("/api/auth/register", json={"email": "researcher@example.org", "password": password})
    assert result.status_code == 422


@pytest.mark.parametrize("provider", ["google", "github"])
def test_unconfigured_provider_is_not_offered(client, monkeypatch, provider):
    client, _ = client
    monkeypatch.delenv(provider.upper() + "_CLIENT_ID", raising=False)
    assert client.get("/api/auth/providers").json()[provider] is False
    assert client.get(f"/api/auth/{provider}/login").status_code == 503
