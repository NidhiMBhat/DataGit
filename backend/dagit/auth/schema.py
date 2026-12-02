from threading import Lock

from dagit.db.auth_store import auth_database_path, get_auth_db_cursor

_initialized_paths: set[str] = set()
_initialization_lock = Lock()


def init_auth_tables() -> None:
    """Create the persistent SQLite control-plane schema."""
    path = auth_database_path()
    if path in _initialized_paths:
        return
    with _initialization_lock:
        if path in _initialized_paths:
            return
        with get_auth_db_cursor(commit=True) as cursor:
            for statement in (
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    username TEXT NOT NULL DEFAULT '',
                    full_name TEXT NOT NULL DEFAULT '',
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'editor',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """,
                """
                CREATE TABLE IF NOT EXISTS organizations (
                    organization_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    owner_user_id TEXT NOT NULL REFERENCES users(user_id),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """,
                """
                CREATE TABLE IF NOT EXISTS workspaces (
                    workspace_id TEXT PRIMARY KEY,
                    organization_id TEXT REFERENCES organizations(organization_id)
                        ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    encrypted_database_config BLOB,
                    workspace_type TEXT NOT NULL DEFAULT 'organization'
                        CHECK (workspace_type IN ('individual', 'organization')),
                    db_host TEXT,
                    db_port INTEGER,
                    db_name TEXT,
                    db_user TEXT,
                    db_password_enc BLOB,
                    db_sslmode TEXT,
                    created_by TEXT REFERENCES users(user_id),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (organization_id, name)
                );
                """,
                """
                CREATE TABLE IF NOT EXISTS workspace_memberships (
                    membership_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id)
                        ON DELETE CASCADE,
                    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                    role TEXT NOT NULL CHECK (role IN ('owner', 'editor', 'viewer')),
                    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active')),
                    joined_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (workspace_id, user_id)
                );
                """,
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    token_hash TEXT NOT NULL UNIQUE,
                    session_token TEXT UNIQUE,
                    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                    workspace_id TEXT REFERENCES workspaces(workspace_id) ON DELETE SET NULL,
                    active_workspace_id TEXT REFERENCES workspaces(workspace_id)
                        ON DELETE SET NULL,
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """,
                """
                CREATE INDEX IF NOT EXISTS sessions_expires_at_idx
                    ON sessions (expires_at);
                """,
                """
                CREATE TABLE IF NOT EXISTS workspace_invites (
                    invite_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id)
                        ON DELETE CASCADE,
                    invited_email TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('editor', 'viewer')),
                    invite_token TEXT NOT NULL UNIQUE,
                    invited_by TEXT NOT NULL REFERENCES users(user_id),
                    status TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'accepted', 'expired')),
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """,
                """
                CREATE INDEX IF NOT EXISTS workspace_invites_lookup_idx
                    ON workspace_invites (workspace_id, invited_email, status);
                """,
                """
                CREATE TABLE IF NOT EXISTS workspace_invitations (
                    invitation_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id)
                        ON DELETE CASCADE,
                    email TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('viewer', 'editor')),
                    token_hash TEXT NOT NULL UNIQUE,
                    expires_at TEXT NOT NULL,
                    created_by TEXT NOT NULL REFERENCES users(user_id),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    accepted_at TEXT
                );
                """,
                """
                CREATE INDEX IF NOT EXISTS workspace_invitations_lookup_idx
                    ON workspace_invitations (workspace_id, email, expires_at);
                """,
                """
                INSERT INTO workspaces (
                    workspace_id, organization_id, name, encrypted_database_config,
                    workspace_type, created_by
                ) VALUES (
                    '00000000-0000-4000-8000-000000000001',
                    NULL, 'Default Workspace', NULL, 'individual', NULL
                )
                ON CONFLICT (workspace_id) DO NOTHING;
                """,
            ):
                cursor.execute(statement)
        _initialized_paths.add(path)
