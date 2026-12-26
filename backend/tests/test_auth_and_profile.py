from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ApiToken, User
from app.services.geo import CITY_CENTROIDS
from tests.conftest import auth_headers


def test_signup_login_and_hashed_secrets(client: TestClient, db_session: Session) -> None:
    resp = client.post(
        "/api/auth/signup",
        json={
            "email": "asha@example.com",
            "password": "super-secret-password",
            "name": "Asha Rao",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": ["Peanuts", "Dairy"],
            "default_budget": 450,
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    token = data["token"]
    assert token.startswith("twg_")
    assert data["user"]["diet"] == "veg"
    assert data["user"]["allergens"] == ["dairy", "peanut"]
    assert data["user"]["default_budget"] == 450

    # Password and raw token must NEVER be stored in plaintext in the DB
    user_row = db_session.scalar(select(User).where(User.email == "asha@example.com"))
    assert user_row is not None
    assert "super-secret-password" not in user_row.password_hash
    token_rows = list(
        db_session.scalars(select(ApiToken).where(ApiToken.user_id == user_row.id)).all()
    )
    assert len(token_rows) == 1
    assert token_rows[0].token_hash != token
    assert len(token_rows[0].token_hash) == 64

    # Duplicate email rejected
    dup = client.post(
        "/api/auth/signup",
        json={
            "email": "asha@example.com",
            "password": "another-password",
            "name": "Asha 2",
            "city": "Bengaluru",
        },
    )
    assert dup.status_code == 409
    assert dup.json()["error_code"] == "EMAIL_EXISTS"

    # Login with wrong password fails; correct password succeeds
    bad_login = client.post(
        "/api/auth/login",
        json={"email": "asha@example.com", "password": "wrong-password"},
    )
    assert bad_login.status_code == 401
    assert bad_login.json()["error_code"] == "INVALID_CREDENTIALS"

    good_login = client.post(
        "/api/auth/login",
        json={"email": "asha@example.com", "password": "super-secret-password"},
    )
    assert good_login.status_code == 200
    assert good_login.json()["token"].startswith("twg_")


def test_eval_token_contract_and_city_mapping(client: TestClient) -> None:
    r1 = client.post(
        "/api/eval/token",
        json={
            "diet": "eggetarian",
            "allergens": ["peanut", "shellfish"],
            "city": "Mumbai",
            "budget": 500,
        },
    )
    assert r1.status_code == 200, r1.text
    assert list(r1.json().keys()) == ["token"]
    t1 = r1.json()["token"]

    prof1 = client.get("/api/profile", headers=auth_headers(t1))
    assert prof1.status_code == 200
    p1 = prof1.json()
    assert p1["diet"] == "eggetarian"
    assert p1["allergens"] == ["peanut", "shellfish"]
    assert p1["city"] == "Mumbai"
    assert p1["default_budget"] == 500
    assert (p1["lat"], p1["lng"]) == CITY_CENTROIDS["Mumbai"]

    # Calling /api/eval/token again creates a fresh isolated user
    r2 = client.post(
        "/api/eval/token",
        json={"diet": "jain", "allergens": [], "city": "Delhi"},
    )
    assert r2.status_code == 200
    t2 = r2.json()["token"]
    assert t2 != t1
    p2 = client.get("/api/profile", headers=auth_headers(t2)).json()
    assert p2["id"] != p1["id"]
    assert p2["diet"] == "jain"
    assert p2["default_budget"] is None
    assert (p2["lat"], p2["lng"]) == CITY_CENTROIDS["Delhi"]


def test_profile_update_bumps_version_and_token_revocation(client: TestClient) -> None:
    token = client.post(
        "/api/eval/token",
        json={"diet": "nonveg", "allergens": [], "city": "Pune"},
    ).json()["token"]

    # Create a second token and revoke the first
    created = client.post(
        "/api/auth/tokens", json={"label": "mcp-client"}, headers=auth_headers(token)
    )
    assert created.status_code == 201
    second_token = created.json()["token"]
    second_id = created.json()["id"]

    upd = client.put(
        "/api/profile",
        json={
            "diet": "veg",
            "allergens": ["tree_nut"],
            "address": "42 Koregaon Park, Pune",
            "default_budget": 600,
        },
        headers=auth_headers(token),
    )
    assert upd.status_code == 200
    assert upd.json()["profile_version"] == 2
    assert upd.json()["diet"] == "veg"
    assert upd.json()["allergens"] == ["tree_nut"]

    # Revoke second token and verify it is immediately rejected
    rev = client.delete(f"/api/auth/tokens/{second_id}", headers=auth_headers(token))
    assert rev.status_code == 204

    denied = client.get("/api/profile", headers=auth_headers(second_token))
    assert denied.status_code == 401
    assert denied.json()["error_code"] == "UNAUTHORIZED"

    # Missing auth header rejected
    no_auth = client.get("/api/profile")
    assert no_auth.status_code == 401
