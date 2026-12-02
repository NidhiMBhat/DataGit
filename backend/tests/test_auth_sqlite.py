from pathlib import Path

from cryptography.fernet import Fernet

from dagit.auth import invites, service
from dagit.db import connection


def test_accounts_and_multiple_individual_projects_persist_in_sqlite(
    tmp_path, monkeypatch
):
    database_path = tmp_path / "datagit-auth.sqlite3"
    encryption_key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("DATAGIT_AUTH_DB_PATH", str(database_path))
    monkeypatch.setenv("DATAGIT_ENCRYPTION_KEY", encryption_key)
    monkeypatch.delenv("DB_HOST", raising=False)
    monkeypatch.delenv("DB_PORT", raising=False)
    monkeypatch.delenv("DB_NAME", raising=False)
    monkeypatch.delenv("DB_USER", raising=False)
    monkeypatch.delenv("DB_PASSWORD", raising=False)
    monkeypatch.setattr(service, "validate_database_config", lambda config: None)
    monkeypatch.setattr(service, "_initialize_target_database", lambda config: None)
    monkeypatch.setattr(
        service,
        "get_db_connection",
        lambda: (_ for _ in ()).throw(AssertionError("PostgreSQL control DB was used")),
    )

    first_project_config = {
        "host": "localhost",
        "port": 5432,
        "dbname": "first_project",
        "user": "project_user",
        "password": "first-project-secret",
        "sslmode": "prefer",
    }
    registration = service.register_user(
        "Ada Lovelace",
        "ada@example.com",
        "long-account-password",
        "individual",
        db_config=first_project_config,
    )
    actor = service.get_current_session(registration["token"])

    second_workspace = service.create_workspace(
        actor,
        "Second project",
        "localhost",
        5432,
        "second_project",
        "project_user",
        "second-project-secret",
    )
    signed_in = service.login("ada@example.com", "long-account-password")

    assert database_path.exists()
    assert signed_in["user"]["email"] == "ada@example.com"
    assert len(signed_in["workspaces"]) == 2
    assert any(
        workspace["workspace_id"] == second_workspace["workspace_id"]
        for workspace in signed_in["workspaces"]
    )
    assert b"first-project-secret" not in Path(database_path).read_bytes()
    assert b"second-project-secret" not in Path(database_path).read_bytes()

    monkeypatch.setattr(connection, "_connect", lambda config: config)
    assert connection.get_workspace_db_connection(
        second_workspace["workspace_id"]
    ) == {
        "host": "localhost",
        "port": 5432,
        "database": "second_project",
        "user": "project_user",
        "password": "second-project-secret",
        "sslmode": "prefer",
    }


def test_invitation_flow_works_with_sqlite_control_store(tmp_path, monkeypatch):
    database_path = tmp_path / "datagit-auth.sqlite3"
    monkeypatch.setenv("DATAGIT_AUTH_DB_PATH", str(database_path))
    monkeypatch.setenv(
        "DATAGIT_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii")
    )
    monkeypatch.setattr(service, "validate_database_config", lambda config: None)
    monkeypatch.setattr(service, "_initialize_target_database", lambda config: None)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("SMTP_USER", raising=False)
    monkeypatch.delenv("SMTP_PASS", raising=False)

    owner_session = service.register_user(
        "Ada Lovelace",
        "owner@example.com",
        "owner-password",
        "organization",
        organization_name="Analytical Engines",
    )
    owner = service.get_current_session(owner_session["token"])
    invitation = invites.create_invite(
        owner.workspace_id, owner.user_id, "collaborator@example.com", "viewer"
    )

    details = invites.get_invite_details(invitation["invite_token"])
    accepted = invites.accept_invite(
        invitation["invite_token"],
        full_name="Grace Hopper",
        password="collaborator-password",
    )
    collaborator = service.login(
        "collaborator@example.com", "collaborator-password"
    )

    assert details["account_exists"] is False
    assert accepted["user"]["email"] == "collaborator@example.com"
    assert collaborator["active_workspace"]["role"] == "viewer"
