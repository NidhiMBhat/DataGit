import pytest
from pydantic import ValidationError
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from dagit.api.app import app
from dagit.api.routes import OrganizationRegistrationRequest, UserRegistrationRequest
from dagit.auth.crypto import decrypt_database_config, encrypt_database_config
from dagit.auth.passwords import hash_password, verify_password
from dagit.auth.service import AuthenticatedSession


client = TestClient(app)


def test_login_sets_http_only_cookie_without_returning_session_token(monkeypatch):
    monkeypatch.setenv("DATAGIT_COOKIE_SECURE", "true")
    monkeypatch.setattr(
        "dagit.api.routes.login",
        lambda email, password, workspace_id=None: {
            "token": "session-secret",
            "token_type": "bearer",
            "user": {"email": email},
        },
    )
    secure_client = TestClient(app, base_url="https://testserver")

    response = secure_client.post(
        "/api/auth/login",
        json={"email": "employee@example.com", "password": "valid-password"},
    )

    assert response.status_code == 200
    assert "token" not in response.json()
    cookie = response.headers["set-cookie"]
    assert "datagit_session=session-secret" in cookie
    assert "httponly" in cookie.lower()
    assert "secure" in cookie.lower()


def test_password_hash_is_salted_and_verifies():
    first = hash_password("very-secure-password")
    second = hash_password("very-secure-password")

    assert first != second
    assert verify_password("very-secure-password", first)
    assert not verify_password("incorrect-password", first)


def test_password_hash_requires_six_characters():
    password_hash = hash_password("123456")

    assert verify_password("123456", password_hash)
    try:
        hash_password("12345")
    except ValueError as error:
        assert "at least 6 characters" in str(error)
    else:
        raise AssertionError("Passwords shorter than six characters must be rejected")


def test_registration_requests_accept_six_character_passwords():
    assert UserRegistrationRequest(
        email="user@example.com", password="123456"
    ).password == "123456"

    organization_data = {
        "organization_name": "Example",
        "username": "Admin",
        "email": "admin@example.com",
        "password": "123456",
        "database_host": "localhost",
        "database_name": "project",
        "database_username": "datagit",
        "database_password": "database-password",
    }
    assert OrganizationRegistrationRequest(**organization_data).password == "123456"

    with pytest.raises(ValidationError):
        UserRegistrationRequest(email="user@example.com", password="12345")
    with pytest.raises(ValidationError):
        OrganizationRegistrationRequest(**{**organization_data, "password": "12345"})


def test_database_credentials_are_encrypted_and_require_key(monkeypatch):
    config = {
        "host": "db.example",
        "port": 5432,
        "database": "project",
        "user": "datagit",
        "password": "do-not-store-plaintext",
        "sslmode": "require",
    }
    monkeypatch.setenv("DATAGIT_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))

    encrypted = encrypt_database_config(config)

    assert b"do-not-store-plaintext" not in encrypted
    assert decrypt_database_config(encrypted) == config

    monkeypatch.delenv("DATAGIT_ENCRYPTION_KEY")
    try:
        encrypt_database_config(config)
    except RuntimeError as error:
        assert "DATAGIT_ENCRYPTION_KEY" in str(error)
    else:
        raise AssertionError("Credential encryption must fail without a configured key")


def test_viewer_cannot_write_and_editor_commit_uses_session_identity(monkeypatch):
    workspace_id = "e78db64b-7283-4f90-bd34-066904ed6005"
    actor = AuthenticatedSession(
        session_id="session-id",
        user_id="user-id",
        email="employee@example.com",
        username="employee",
        workspace_id=workspace_id,
        role="viewer",
        organization_id="organization-id",
        organization_name="Example",
        is_organization_owner=False,
    )
    monkeypatch.setattr("dagit.api.security.get_current_context", lambda token: actor)
    create_commit = []
    monkeypatch.setattr(
        "dagit.api.routes.create_commit",
        lambda message, author, parent_commit_id=None, **kwargs: (
            create_commit.append((message, author, parent_commit_id, kwargs)) or 17
        ),
    )
    request_headers = {"Cookie": "datagit_session=test-session"}

    denied = client.post(
        "/api/commits",
        json={"message": "viewer write", "author": "spoofed"},
        headers=request_headers,
    )
    assert denied.status_code == 403
    assert create_commit == []

    actor = AuthenticatedSession(**{**actor.__dict__, "role": "editor"})
    created = client.post(
        "/api/commits",
        json={"message": "employee change", "author": "spoofed"},
        headers=request_headers,
    )

    assert created.status_code == 201
    assert create_commit == [
        (
            "employee change",
            "employee",
            None,
            {"workspace_id": workspace_id, "actor_id": "user-id"},
        )
    ]


def test_viewer_can_run_storage_analysis(monkeypatch):
    workspace_id = "e78db64b-7283-4f90-bd34-066904ed6005"
    actor = AuthenticatedSession(
        session_id="session-id",
        user_id="user-id",
        email="viewer@example.com",
        username="viewer",
        workspace_id=workspace_id,
        role="viewer",
        organization_id="organization-id",
        organization_name="Example",
        is_organization_owner=False,
    )
    monkeypatch.setattr("dagit.api.security.get_current_context", lambda token: actor)
    monkeypatch.delenv("DATAGIT_READ_ONLY", raising=False)
    monkeypatch.setattr(
        "dagit.api.routes.generate_synthetic_snapshots",
        lambda **kwargs: [{"tables": {}}],
    )
    measurements = []
    monkeypatch.setattr(
        "dagit.api.routes.benchmark_snapshots",
        lambda snapshots, iterations=1, workspace_id=None: (
            measurements.append(workspace_id) or {"snapshot_count": len(snapshots)}
        ),
    )

    response = client.post(
        "/api/storage/benchmark",
        json={"synthetic_workload": {"snapshot_count": 1}},
        headers={"Cookie": "datagit_session=viewer-session"},
    )

    assert response.status_code == 200
    assert measurements == [workspace_id]
