from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

from dagit.auth import invites, service
from dagit.db import connection


class ScriptedCursor:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.statements = []

    def execute(self, query, params=None):
        self.statements.append((query, params))

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def fetchall(self):
        return self.rows


def cursor_context(cursor):
    @contextmanager
    def context(commit=False):
        yield cursor

    return context


@pytest.mark.parametrize(
    ("account_type", "organization_name", "workspace_type", "uses_org"),
    [
        ("individual", None, "individual", False),
        ("organization", "Example Org", "organization", True),
    ],
)
def test_register_user_creates_workspace_and_checks_database(
    monkeypatch, account_type, organization_name, workspace_type, uses_org
):
    cursor = ScriptedCursor([None])
    validated_configs = []
    initialized_configs = []
    stored_configs = []
    monkeypatch.setattr(service, "init_auth_tables", lambda: None)
    monkeypatch.setattr(service, "get_db_cursor", cursor_context(cursor))
    monkeypatch.setattr(
        service,
        "_database_config",
        lambda *args: (
            validated_configs.append(args)
            or {
                "host": "db.example",
                "port": 5432,
                "database": "project",
                "user": "datagit",
                "password": "example-password",
                "sslmode": "require",
            }
        ),
    )
    monkeypatch.setattr(service, "_store_db_config", lambda *args: stored_configs.append(args))
    monkeypatch.setattr(
        service, "_initialize_target_database", lambda config: initialized_configs.append(config)
    )
    monkeypatch.setattr(
        service,
        "_create_session",
        lambda *args: ("new-session", datetime.now(timezone.utc) + timedelta(hours=12)),
    )
    monkeypatch.setattr(
        service,
        "_session_response",
        lambda cursor, user_id, token, expires_at, workspace_id: {
            "token": token,
            "workspace_id": workspace_id,
        },
    )

    result = service.register_user(
        "Ada Lovelace",
        "ada@example.com",
        "a-very-long-password",
        account_type,
        organization_name=organization_name,
        db_config={
            "host": "db.example",
            "port": 5432,
            "dbname": "project",
            "user": "datagit",
            "password": "example-password",
            "sslmode": "require",
        },
    )

    sql_text = "\n".join(query for query, _ in cursor.statements)
    params = [params for _, params in cursor.statements]
    assert result["token"] == "new-session"
    assert validated_configs
    assert initialized_configs[0]["database"] == "project"
    assert stored_configs[0][2]["host"] == "db.example"
    assert "workspace_memberships" in sql_text
    assert "'owner'" in sql_text
    assert any(
        workspace_type in item
        for item in params
        if isinstance(item, tuple) and any(isinstance(value, str) for value in item)
    )
    assert ("INSERT INTO organizations" in sql_text) is uses_org
    expected_workspace = (
        "Ada Lovelace's Workspace"
        if account_type == "individual"
        else organization_name
    )
    assert any(
        expected_workspace in item
        for item in params
        if isinstance(item, tuple) and any(isinstance(value, str) for value in item)
    )


def test_create_invite_returns_frontend_link_without_smtp(monkeypatch):
    cursor = ScriptedCursor([
        {
            "name": "Research",
            "workspace_type": "organization",
            "inviter_name": "Ada",
            "inviter_role": "owner",
        },
        None,
    ])
    monkeypatch.setattr(invites, "init_auth_tables", lambda: None)
    monkeypatch.setattr(invites, "get_db_cursor", cursor_context(cursor))
    monkeypatch.setattr(invites, "_send_invite_email", lambda *args: (False, None))
    monkeypatch.setenv("FRONTEND_URL", "https://datagit.example/")

    invitation = invites.create_invite(
        "workspace-id", "user-id", "worker@example.com", "viewer"
    )

    assert invitation["email_sent"] is False
    assert invitation["role"] == "viewer"
    assert invitation["invite_link"].startswith(
        "https://datagit.example/accept-invite?token="
    )
    assert any("workspace_invites" in query for query, _ in cursor.statements)


def test_editor_cannot_create_workspace_invite(monkeypatch):
    cursor = ScriptedCursor([{
        "name": "Research",
        "workspace_type": "organization",
        "inviter_name": "Ada",
        "inviter_role": "editor",
    }])
    monkeypatch.setattr(invites, "init_auth_tables", lambda: None)
    monkeypatch.setattr(invites, "get_db_cursor", cursor_context(cursor))

    with pytest.raises(PermissionError, match="organization owner"):
        invites.create_invite(
            "workspace-id", "editor-id", "worker@example.com", "viewer"
        )


def test_unconfigured_workspace_uses_environment_database(monkeypatch):
    workspace = {
        "db_host": None,
        "db_port": None,
        "db_name": None,
        "db_user": None,
        "db_password_enc": None,
        "db_sslmode": None,
        "encrypted_database_config": None,
    }
    cursor = ScriptedCursor([workspace])
    expected_connection = object()
    monkeypatch.setattr(connection, "get_auth_db_cursor", cursor_context(cursor))
    monkeypatch.setattr(connection, "get_db_connection", lambda: expected_connection)

    actual = connection.get_workspace_db_connection("default-workspace")

    assert actual is expected_connection

@pytest.mark.parametrize("role", ["viewer", "editor"])
def test_accept_invite_creates_user_and_assigns_invited_role(monkeypatch, role):
    cursor = ScriptedCursor([
        {
            "invite_id": "invite-id",
            "workspace_id": "workspace-id",
            "invited_email": "worker@example.com",
            "role": role,
            "expires_at": datetime.now(timezone.utc) + timedelta(days=1),
            "status": "pending",
        },
        None,
        {"user_id": "new-user-id"},
    ])
    monkeypatch.setattr(invites, "init_auth_tables", lambda: None)
    monkeypatch.setattr(invites, "get_db_cursor", cursor_context(cursor))
    monkeypatch.setattr(
        "dagit.auth.service._session_response",
        lambda cursor, user_id, token, expires_at, workspace_id: {
            "token": token,
            "user_id": user_id,
            "workspace_id": workspace_id,
        },
    )

    result = invites.accept_invite(
        "raw-invite-token",
        full_name="Grace Hopper",
        password="a-very-long-password",
    )

    membership_insert = next(
        params for query, params in cursor.statements
        if "INSERT INTO workspace_memberships" in query
    )
    assert result["user_id"] == "new-user-id"
    assert result["workspace_id"] == "workspace-id"
    assert membership_insert[3] == role
    assert any("SET status = 'accepted'" in query for query, _ in cursor.statements)
