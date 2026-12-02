import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from dagit.auth.crypto import encrypt_database_config
from dagit.auth.passwords import hash_password, verify_password
from dagit.auth.schema import init_auth_tables
from dagit.db.auth_store import get_auth_db_cursor as get_db_cursor
from dagit.db.connection import (
    _connect,
    get_db_connection,
    normalize_database_config,
    validate_database_config,
)
from dagit.versioning.metadata import init_metadata_tables

_SESSION_LIFETIME = timedelta(hours=12)


@dataclass(frozen=True)
class AuthenticatedSession:
    session_id: str
    user_id: str
    email: str
    username: str
    workspace_id: str | None
    role: str | None
    organization_id: str | None
    organization_name: str | None
    is_organization_owner: bool

    @property
    def full_name(self) -> str:
        return self.username


def _normalize_email(email: str) -> str:
    normalized = email.strip().casefold()
    if not normalized or "@" not in normalized or len(normalized) > 320:
        raise ValueError("A valid email address is required")
    return normalized


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _database_config(
    host: str,
    port: int,
    database: str,
    username: str,
    password: str,
    sslmode: str = "prefer",
) -> dict[str, Any]:
    config = normalize_database_config({
        "host": host,
        "port": port,
        "database": database,
        "user": username,
        "password": password,
        "sslmode": sslmode,
    })
    validate_database_config(config)
    return config


def _normalize_db_config(db_config: dict[str, Any]) -> dict[str, Any]:
    return _database_config(
        db_config.get("host", ""),
        db_config.get("port", 5432),
        db_config.get("dbname", db_config.get("database", "")),
        db_config.get("user", db_config.get("username", "")),
        db_config.get("password", ""),
        db_config.get("sslmode", "prefer"),
    )


def _store_db_config(cursor, workspace_id: str, config: dict[str, Any] | None) -> None:
    if config is None:
        cursor.execute("""
            UPDATE workspaces
            SET db_host = NULL, db_port = NULL, db_name = NULL, db_user = NULL,
                db_password_enc = NULL, db_sslmode = NULL,
                encrypted_database_config = NULL
            WHERE workspace_id = %s;
        """, (workspace_id,))
        return
    encrypted_password = encrypt_database_config({"password": config["password"]})
    encrypted_legacy_config = encrypt_database_config(config)
    cursor.execute("""
        UPDATE workspaces
        SET db_host = %s, db_port = %s, db_name = %s, db_user = %s,
            db_password_enc = %s, db_sslmode = %s,
            encrypted_database_config = %s
        WHERE workspace_id = %s;
    """, (
        config["host"], config["port"], config["database"], config["user"],
        encrypted_password, config["sslmode"], encrypted_legacy_config, workspace_id,
    ))


def _validate_default_database() -> None:
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1;")
    finally:
        connection.close()


def _initialize_target_database(config: dict[str, Any]) -> None:
    connection = _connect(config)
    try:
        with connection.cursor() as cursor:
            init_metadata_tables(cursor=cursor)
        connection.commit()
    except Exception as error:
        connection.rollback()
        from psycopg2 import Error as PsycopgError

        if isinstance(error, PsycopgError):
            raise ValueError(
                "Connected to the target database, but DataGit could not initialize its metadata tables"
            ) from error
        raise
    finally:
        connection.close()


def _create_session(cursor, user_id: str, workspace_id: str | None) -> tuple[str, datetime]:
    token = secrets.token_urlsafe(32)
    token_hash = _token_hash(token)
    expires_at = datetime.now(timezone.utc) + _SESSION_LIFETIME
    cursor.execute("""
        INSERT INTO sessions (
            session_id, token_hash, session_token, user_id, workspace_id,
            active_workspace_id, expires_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s);
    """, (
        str(uuid.uuid4()), token_hash, token_hash, user_id,
        workspace_id, workspace_id, expires_at,
    ))
    return token, expires_at


def _list_workspaces(cursor, user_id: str) -> list[dict[str, Any]]:
    cursor.execute("""
        SELECT w.workspace_id, w.name AS workspace_name, w.workspace_type,
               o.organization_id,
               COALESCE(o.name, w.name) AS organization_name,
               m.role,
               (m.role = 'owner') AS is_organization_owner,
               (w.db_host IS NOT NULL OR w.encrypted_database_config IS NOT NULL)
                   AS has_database_override
        FROM workspace_memberships m
        JOIN workspaces w ON w.workspace_id = m.workspace_id
        LEFT JOIN organizations o ON o.organization_id = w.organization_id
        WHERE m.user_id = %s AND m.status = 'active'
        ORDER BY o.name NULLS FIRST, w.name;
    """, (user_id,))
    workspaces = [dict(row) for row in cursor.fetchall()]
    for workspace in workspaces:
        workspace["is_organization_owner"] = bool(
            workspace["is_organization_owner"]
        )
        workspace["has_database_override"] = bool(
            workspace["has_database_override"]
        )
    return workspaces


def _session_response(
    cursor,
    user_id: str,
    token: str,
    expires_at: datetime,
    workspace_id: str | None,
) -> dict[str, Any]:
    cursor.execute("""
        SELECT u.user_id, u.email,
               COALESCE(NULLIF(u.full_name, ''), u.username) AS full_name,
               u.username, COALESCE(m.role, u.role) AS role
        FROM users u
        LEFT JOIN workspace_memberships m
          ON m.user_id = u.user_id AND m.workspace_id = %s AND m.status = 'active'
        WHERE u.user_id = %s;
    """, (workspace_id, user_id))
    user_row = cursor.fetchone()
    if user_row is None:
        raise ValueError("User account no longer exists")
    if isinstance(expires_at, str):
        expires_at = datetime.fromisoformat(expires_at)
    user = dict(user_row)
    workspaces = _list_workspaces(cursor, user_id)
    active = next(
        (workspace for workspace in workspaces
         if str(workspace["workspace_id"]) == str(workspace_id)),
        None,
    )
    return {
        "token": token,
        "token_type": "bearer",
        "expires_at": expires_at.isoformat(),
        "user": user,
        "workspaces": workspaces,
        "active_workspace": active,
    }


def register_user(
    full_name: str,
    email: str,
    password: str,
    account_type: str,
    organization_name: str | None = None,
    db_config: dict[str, Any] | None = None,
    use_default_db: bool = False,
) -> dict[str, Any]:
    name = full_name.strip()
    if not name or len(name) > 160:
        raise ValueError("Full name must contain 1 to 160 characters")
    if account_type not in {"individual", "organization"}:
        raise ValueError("Account type must be individual or organization")
    organization = (organization_name or "").strip()
    if account_type == "organization" and not organization:
        raise ValueError("Organization name is required")

    normalized_email = _normalize_email(email)
    password_hash = hash_password(password)
    init_auth_tables()
    with get_db_cursor() as cursor:
        cursor.execute("SELECT 1 FROM users WHERE email = %s;", (normalized_email,))
        if cursor.fetchone():
            raise ValueError("An account with this email already exists")

    normalized_config = (
        _normalize_db_config(db_config) if db_config is not None else None
    )
    if normalized_config is None and use_default_db:
        _validate_default_database()

    user_id = str(uuid.uuid4())
    workspace_id = str(uuid.uuid4())
    organization_id = str(uuid.uuid4()) if account_type == "organization" else None
    workspace_name = (
        organization if account_type == "organization" else f"{name}'s Workspace"
    )
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("""
            INSERT INTO users (user_id, email, username, full_name, password_hash, role)
            VALUES (%s, %s, %s, %s, %s, 'editor');
        """, (user_id, normalized_email, name, name, password_hash))
        if organization_id:
            cursor.execute("""
                INSERT INTO organizations (organization_id, name, owner_user_id)
                VALUES (%s, %s, %s);
            """, (organization_id, organization, user_id))
        cursor.execute("""
            INSERT INTO workspaces (
                workspace_id, organization_id, name, encrypted_database_config,
                workspace_type, created_by
            ) VALUES (%s, %s, %s, NULL, %s, %s);
        """, (
            workspace_id, organization_id, workspace_name, account_type, user_id,
        ))
        _store_db_config(cursor, workspace_id, normalized_config)
        cursor.execute("""
            INSERT INTO workspace_memberships (
                membership_id, workspace_id, user_id, role, status
            ) VALUES (%s, %s, %s, 'owner', 'active');
        """, (str(uuid.uuid4()), workspace_id, user_id))
        token, expires_at = _create_session(cursor, user_id, workspace_id)
        result = _session_response(cursor, user_id, token, expires_at, workspace_id)

    if normalized_config is not None:
        _initialize_target_database(normalized_config)
    elif use_default_db:
        init_metadata_tables(workspace_id=workspace_id)
    return result


def configure_workspace_db(
    workspace_id: str,
    actor_user_id: str,
    host: str | None = None,
    port: int | None = None,
    dbname: str | None = None,
    user: str | None = None,
    password: str | None = None,
    use_default_env: bool = False,
    sslmode: str = "prefer",
) -> dict[str, Any]:
    init_auth_tables()
    with get_db_cursor() as cursor:
        cursor.execute("""
            SELECT m.role
            FROM workspace_memberships m
            WHERE m.workspace_id = %s AND m.user_id = %s
              AND m.status = 'active';
        """, (workspace_id, actor_user_id))
        membership = cursor.fetchone()
    if membership is None or membership["role"] not in {"owner", "editor"}:
        raise PermissionError("Workspace owner or editor role is required to configure its database")

    config = None
    if use_default_env:
        _validate_default_database()
    else:
        if not host or not port or not dbname or not user or password is None:
            raise ValueError("Host, port, database name, username, and password are required")
        config = _database_config(host, port, dbname, user, password, sslmode)

    with get_db_cursor(commit=True) as cursor:
        cursor.execute("SELECT 1 FROM workspaces WHERE workspace_id = %s;", (workspace_id,))
        if cursor.fetchone() is None:
            raise ValueError("Workspace does not exist")
        _store_db_config(cursor, workspace_id, config)
    if config is not None:
        _initialize_target_database(config)
    elif use_default_env:
        init_metadata_tables(workspace_id=workspace_id)
    return {"workspace_id": workspace_id, "uses_default_env": config is None}


def create_organization(
    organization_name: str,
    owner_username: str,
    email: str,
    password: str,
    workspace_name: str,
    database_host: str,
    database_port: int,
    database_name: str,
    database_username: str,
    database_password: str,
    database_sslmode: str = "prefer",
) -> dict[str, Any]:
    result = register_user(
        owner_username,
        email,
        password,
        "organization",
        organization_name=organization_name,
        db_config={
            "host": database_host,
            "port": database_port,
            "dbname": database_name,
            "user": database_username,
            "password": database_password,
            "sslmode": database_sslmode,
        },
    )
    workspace_id = result["active_workspace"]["workspace_id"]
    if workspace_name.strip() and workspace_name.strip() != organization_name.strip():
        with get_db_cursor(commit=True) as cursor:
            cursor.execute(
                "UPDATE workspaces SET name = %s WHERE workspace_id = %s;",
                (workspace_name.strip(), workspace_id),
            )
        result["active_workspace"]["workspace_name"] = workspace_name.strip()
    return result


def create_workspace(
    actor: AuthenticatedSession,
    name: str,
    database_host: str,
    database_port: int,
    database_name: str,
    database_username: str,
    database_password: str,
    database_sslmode: str = "prefer",
) -> dict[str, Any]:
    if actor.role not in {"owner", "editor"}:
        raise PermissionError("Workspace owner or editor role is required to create projects")
    if not name.strip() or len(name.strip()) > 160:
        raise ValueError("Project name must contain 1 to 160 characters")
    config = _database_config(
        database_host, database_port, database_name, database_username,
        database_password, database_sslmode,
    )
    workspace_id = str(uuid.uuid4())
    workspace_type = "organization" if actor.organization_id else "individual"
    membership_role = (
        actor.role if workspace_type == "organization" else "owner"
    )
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("""
            INSERT INTO workspaces (
                workspace_id, organization_id, name, workspace_type, created_by
            ) VALUES (%s, %s, %s, %s, %s);
        """, (
            workspace_id, actor.organization_id, name.strip(), workspace_type,
            actor.user_id,
        ))
        _store_db_config(cursor, workspace_id, config)
        cursor.execute("""
            INSERT INTO workspace_memberships (
                membership_id, workspace_id, user_id, role, status
            ) VALUES (%s, %s, %s, %s, 'active');
        """, (
            str(uuid.uuid4()), workspace_id, actor.user_id,
            membership_role,
        ))
    _initialize_target_database(config)
    return {"workspace_id": workspace_id, "workspace_name": name.strip()}


def create_invitation(
    actor: AuthenticatedSession,
    workspace_id: str,
    email: str,
    role: str,
) -> dict[str, Any]:
    from dagit.auth.invites import create_invite

    result = create_invite(workspace_id, actor.user_id, email, role)
    return {
        **result,
        "token": result.get("invite_token", ""),
    }


def list_workspace_members(
    actor: AuthenticatedSession,
    workspace_id: str,
) -> list[dict[str, Any]]:
    if actor.role != "owner" or actor.workspace_id != workspace_id:
        raise PermissionError("Only the organization owner can manage collaborators")
    init_auth_tables()
    with get_db_cursor() as cursor:
        cursor.execute("""
            SELECT u.user_id, u.email,
                   COALESCE(NULLIF(u.full_name, ''), u.username) AS full_name,
                   u.username, m.role, m.joined_at AS created_at,
                   (m.role = 'owner') AS is_organization_owner
            FROM workspace_memberships m
            JOIN users u ON u.user_id = m.user_id
            WHERE m.workspace_id = %s AND m.status = 'active'
            ORDER BY u.username, u.email;
        """, (workspace_id,))
        members = [dict(row) for row in cursor.fetchall()]
        for member in members:
            member["is_organization_owner"] = bool(
                member["is_organization_owner"]
            )
        return members


def update_workspace_member_role(
    actor: AuthenticatedSession,
    workspace_id: str,
    user_id: str,
    role: str,
) -> None:
    if actor.role != "owner" or actor.workspace_id != workspace_id:
        raise PermissionError("Only the project owner can change collaborator roles")
    if role not in {"viewer", "editor"}:
        raise ValueError("Role must be viewer or editor")
    init_auth_tables()
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("""
            UPDATE workspace_memberships
            SET role = %s
            WHERE workspace_id = %s AND user_id = %s AND role <> 'owner'
              AND status = 'active'
            RETURNING membership_id;
        """, (role, workspace_id, user_id))
        if cursor.fetchone() is None:
            raise ValueError("Collaborator is not an active member of this project")


def register_invitation(token: str, username: str, password: str) -> dict[str, Any]:
    from dagit.auth.invites import accept_invite

    return accept_invite(token, full_name=username, password=password)


def accept_invitation(token: str, actor: AuthenticatedSession) -> None:
    from dagit.auth.invites import accept_invite

    accept_invite(token, context=actor)


def login(email: str, password: str, workspace_id: str | None = None) -> dict[str, Any]:
    normalized_email = _normalize_email(email)
    init_auth_tables()
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("""
            SELECT user_id, password_hash
            FROM users WHERE email = %s;
        """, (normalized_email,))
        user = cursor.fetchone()
        if user is None or not verify_password(password, user["password_hash"]):
            raise ValueError("Email or password is incorrect")
        workspaces = _list_workspaces(cursor, str(user["user_id"]))
        if workspace_id is not None and not any(
            str(item["workspace_id"]) == str(workspace_id) for item in workspaces
        ):
            raise PermissionError("You do not have access to that project")
        active_workspace_id = (
            str(workspace_id)
            if workspace_id is not None
            else (str(workspaces[0]["workspace_id"]) if workspaces else None)
        )
        token, expires_at = _create_session(
            cursor, str(user["user_id"]), active_workspace_id
        )
        return _session_response(
            cursor, str(user["user_id"]), token, expires_at, active_workspace_id
        )


def get_current_session(token: str) -> AuthenticatedSession:
    if not token:
        raise ValueError("Session token is required")
    init_auth_tables()
    token_hash = _token_hash(token)
    with get_db_cursor() as cursor:
        cursor.execute("""
            SELECT s.session_id, u.user_id, u.email,
                   COALESCE(NULLIF(u.full_name, ''), u.username) AS username,
                   COALESCE(s.active_workspace_id, s.workspace_id) AS workspace_id,
                   m.role, o.organization_id, o.name AS organization_name
            FROM sessions s
            JOIN users u ON u.user_id = s.user_id
            LEFT JOIN workspace_memberships m
              ON m.workspace_id = COALESCE(s.active_workspace_id, s.workspace_id)
             AND m.user_id = u.user_id AND m.status = 'active'
            LEFT JOIN workspaces w
              ON w.workspace_id = COALESCE(s.active_workspace_id, s.workspace_id)
            LEFT JOIN organizations o ON o.organization_id = w.organization_id
            WHERE (s.session_token = %s OR s.token_hash = %s)
              AND datetime(s.expires_at) > CURRENT_TIMESTAMP;
        """, (token_hash, token_hash))
        row = cursor.fetchone()
        if row is None:
            raise ValueError("Session is invalid or expired")
        if row["workspace_id"] is not None and row["role"] is None:
            raise ValueError("Session workspace membership is no longer active")
        return AuthenticatedSession(
            session_id=str(row["session_id"]),
            user_id=str(row["user_id"]),
            email=row["email"],
            username=row["username"],
            workspace_id=str(row["workspace_id"]) if row["workspace_id"] else None,
            role=row["role"],
            organization_id=str(row["organization_id"]) if row["organization_id"] else None,
            organization_name=row["organization_name"],
            is_organization_owner=row["role"] == "owner",
        )


def get_session_info(actor: AuthenticatedSession) -> dict[str, Any]:
    init_auth_tables()
    with get_db_cursor() as cursor:
        workspaces = _list_workspaces(cursor, actor.user_id)
        active = next(
            (item for item in workspaces
             if str(item["workspace_id"]) == str(actor.workspace_id)),
            None,
        )
        return {
            "user": {
                "user_id": actor.user_id,
                "email": actor.email,
                "username": actor.username,
                "full_name": actor.full_name,
            },
            "workspaces": workspaces,
            "active_workspace": active,
            "role": actor.role,
        }


def switch_workspace(session_token: str, workspace_id: str) -> dict[str, Any]:
    actor = get_current_session(session_token)
    init_auth_tables()
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("""
            SELECT 1 FROM workspace_memberships
            WHERE workspace_id = %s AND user_id = %s
              AND status = 'active';
        """, (workspace_id, actor.user_id))
        if cursor.fetchone() is None:
            raise PermissionError("You do not have access to that project")
        cursor.execute("""
            UPDATE sessions
            SET workspace_id = %s, active_workspace_id = %s
            WHERE session_id = %s;
        """, (workspace_id, workspace_id, actor.session_id))
    return get_session_info(get_current_session(session_token))


def select_workspace(token: str, workspace_id: str) -> dict[str, Any]:
    return switch_workspace(token, workspace_id)


def logout(token: str) -> None:
    if not token:
        return
    init_auth_tables()
    with get_db_cursor(commit=True) as cursor:
        cursor.execute(
            "DELETE FROM sessions WHERE token_hash = %s OR session_token = %s;",
            (_token_hash(token), _token_hash(token)),
        )
