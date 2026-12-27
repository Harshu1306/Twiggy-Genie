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


def test_signup_validation_invalid_cases(client: TestClient) -> None:
    base = {
        "email": "valid@example.com",
        "password": "password123",
        "name": "Valid User",
        "city": "Bengaluru",
        "diet": "veg",
        "allergens": [],
    }

    # Missing or invalid email
    for bad_email in ("", "   ", "not-an-email", "user@localhost", "user@.com"):
        r = client.post("/api/auth/signup", json={**base, "email": bad_email})
        assert r.status_code == 422, f"Expected 422 for email={bad_email!r}, got {r.status_code}"

    # Missing, blank, or short (< 8 chars) password
    for bad_pw in ("", "        ", "short7!", "1234567"):
        r = client.post("/api/auth/signup", json={**base, "password": bad_pw})
        assert r.status_code == 422, f"Expected 422 for password={bad_pw!r}, got {r.status_code}"

    # Blank name
    r_name = client.post("/api/auth/signup", json={**base, "name": "   "})
    assert r_name.status_code == 422

    # Invalid default_budget (0, negative, decimal, bool, non-numeric)
    for bad_budget in (0, -50, 12.5, True, "abc", "0", "-10", "99.9"):
        r = client.post("/api/auth/signup", json={**base, "default_budget": bad_budget})
        assert r.status_code == 422, f"Expected 422 for budget={bad_budget!r}, got {r.status_code}"

    # Valid signup succeeds with 8-char password
    ok = client.post("/api/auth/signup", json={**base, "password": "eight123"})
    assert ok.status_code == 201, ok.text

    # Duplicate email returns 409 with friendly message
    dup = client.post("/api/auth/signup", json={**base, "password": "eight123"})
    assert dup.status_code == 409
    assert dup.json()["error_code"] == "EMAIL_EXISTS"
    assert "already exists" in dup.json()["message"].lower()


def test_login_validation_and_uniform_error_message(client: TestClient) -> None:
    # Seed a valid user
    signup_resp = client.post(
        "/api/auth/signup",
        json={
            "email": "realuser@example.com",
            "password": "correct-password-1",
            "name": "Real User",
            "city": "Mumbai",
        },
    )
    assert signup_resp.status_code == 201

    # Invalid email or blank password rejected with 422
    assert (
        client.post("/api/auth/login", json={"email": "bad-email", "password": "abc"}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/auth/login", json={"email": "realuser@example.com", "password": "   "}
        ).status_code
        == 422
    )

    # Wrong password vs nonexistent email must return the EXACT same message
    wrong_pw = client.post(
        "/api/auth/login",
        json={"email": "realuser@example.com", "password": "wrong-password"},
    )
    unknown_email = client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "wrong-password"},
    )
    assert wrong_pw.status_code == 401
    assert unknown_email.status_code == 401
    assert wrong_pw.json()["error_code"] == "INVALID_CREDENTIALS"
    assert unknown_email.json()["error_code"] == "INVALID_CREDENTIALS"
    assert wrong_pw.json()["message"] == "Incorrect email or password"
    assert unknown_email.json()["message"] == "Incorrect email or password"
    assert wrong_pw.json()["account_exists"] is True
    assert unknown_email.json()["account_exists"] is False


def test_eval_token_budget_validation_preserves_contract(client: TestClient) -> None:
    # Invalid budgets rejected (must be whole number > 0 when provided)
    for bad_budget in (0, -100, 12.5, True, "abc", "0", "-5", "10.5"):
        r = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": bad_budget},
        )
        assert r.status_code == 422, f"Expected 422 for eval budget={bad_budget!r}"

    # Contract untouched: optional budget omitted or valid integer both return {"token": "..."}
    r_no_budget = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"},
    )
    assert r_no_budget.status_code == 200
    assert list(r_no_budget.json().keys()) == ["token"]

    r_valid_budget = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
    )
    assert r_valid_budget.status_code == 200
    assert list(r_valid_budget.json().keys()) == ["token"]


def test_protected_endpoints_reject_missing_and_invalid_sessions(client: TestClient) -> None:
    protected = [
        ("GET", "/api/profile"),
        ("GET", "/api/cart"),
        ("GET", "/api/orders"),
        ("GET", "/api/chat/sessions"),
    ]
    for method, path in protected:
        r_missing = client.request(method, path)
        assert r_missing.status_code == 401
        r_invalid = client.request(method, path, headers=auth_headers("twg_invalid_token"))
        assert r_invalid.status_code == 401

