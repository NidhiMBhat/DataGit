from threading import Lock

from dagit.db.connection import get_db_cursor

_initialized = False
_initialization_lock = Lock()


def init_auth_tables() -> None:
    """Create or safely extend the control-plane auth schema."""
    global _initialized
    if _initialized:
        return
    with _initialization_lock:
        if _initialized:
            return
        with get_db_cursor(commit=True) as cursor:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id UUID PRIMARY KEY,
                    email VARCHAR(320) NOT NULL UNIQUE,
                    username VARCHAR(100) NOT NULL,
                    full_name TEXT NOT NULL DEFAULT '',
                    password_hash TEXT NOT NULL,
                    role VARCHAR(16) NOT NULL DEFAULT 'editor',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                ALTER TABLE users ADD COLUMN IF NOT EXISTS full_name TEXT NOT NULL DEFAULT '';
                ALTER TABLE users ALTER COLUMN username SET DEFAULT '';
                ALTER TABLE users ALTER COLUMN role SET DEFAULT 'editor';

                CREATE TABLE IF NOT EXISTS organizations (
                    organization_id UUID PRIMARY KEY,
                    name VARCHAR(160) NOT NULL,
                    owner_user_id UUID NOT NULL REFERENCES users(user_id),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS workspaces (
                    workspace_id UUID PRIMARY KEY,
                    organization_id UUID REFERENCES organizations(organization_id)
                        ON DELETE CASCADE,
                    name VARCHAR(160) NOT NULL,
                    encrypted_database_config BYTEA,
                    workspace_type VARCHAR(16) NOT NULL DEFAULT 'organization',
                    db_host TEXT,
                    db_port INTEGER,
                    db_name TEXT,
                    db_user TEXT,
                    db_password_enc BYTEA,
                    db_sslmode TEXT,
                    created_by UUID REFERENCES users(user_id),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (organization_id, name),
                    CHECK (workspace_type IN ('individual', 'organization'))
                );

                ALTER TABLE workspaces ALTER COLUMN organization_id DROP NOT NULL;
                ALTER TABLE workspaces ALTER COLUMN encrypted_database_config DROP NOT NULL;
                ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS workspace_type
                    VARCHAR(16) NOT NULL DEFAULT 'organization';
                ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS db_host TEXT;
                ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS db_port INTEGER;
                ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS db_name TEXT;
                ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS db_user TEXT;
                ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS db_password_enc BYTEA;
                ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS db_sslmode TEXT;
                ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS created_by UUID
                    REFERENCES users(user_id);

                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM pg_constraint
                        WHERE conrelid = 'workspaces'::regclass
                          AND conname = 'workspaces_workspace_type_check'
                    ) THEN
                        ALTER TABLE workspaces
                            ADD CONSTRAINT workspaces_workspace_type_check
                            CHECK (workspace_type IN ('individual', 'organization'));
                    END IF;
                END $$;

                UPDATE workspaces w
                SET created_by = o.owner_user_id
                FROM organizations o
                WHERE w.organization_id = o.organization_id
                  AND w.created_by IS NULL;

                CREATE TABLE IF NOT EXISTS workspace_memberships (
                    membership_id UUID PRIMARY KEY,
                    workspace_id UUID NOT NULL REFERENCES workspaces(workspace_id)
                        ON DELETE CASCADE,
                    user_id UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                    role VARCHAR(16) NOT NULL,
                    status VARCHAR(16) NOT NULL DEFAULT 'active',
                    joined_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (workspace_id, user_id),
                    CHECK (role IN ('owner', 'editor', 'viewer')),
                    CHECK (status IN ('active'))
                );

                ALTER TABLE workspace_memberships ADD COLUMN IF NOT EXISTS status
                    VARCHAR(16) NOT NULL DEFAULT 'active';
                ALTER TABLE workspace_memberships ADD COLUMN IF NOT EXISTS joined_at
                    TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP;

                DO $$
                DECLARE constraint_name TEXT;
                BEGIN
                    FOR constraint_name IN
                        SELECT conname
                        FROM pg_constraint
                        WHERE conrelid = 'workspace_memberships'::regclass
                          AND contype = 'c'
                          AND pg_get_constraintdef(oid) ILIKE '%role%'
                    LOOP
                        EXECUTE format(
                            'ALTER TABLE workspace_memberships DROP CONSTRAINT %I',
                            constraint_name
                        );
                    END LOOP;
                END $$;
                ALTER TABLE workspace_memberships
                    ADD CONSTRAINT workspace_memberships_role_check
                    CHECK (role IN ('owner', 'editor', 'viewer'));
                UPDATE workspace_memberships m
                SET role = 'owner'
                FROM workspaces w
                JOIN organizations o ON o.organization_id = w.organization_id
                WHERE m.workspace_id = w.workspace_id
                  AND m.user_id = o.owner_user_id
                  AND m.role = 'editor';
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM pg_constraint
                        WHERE conrelid = 'workspace_memberships'::regclass
                          AND conname = 'workspace_memberships_status_check'
                    ) THEN
                        ALTER TABLE workspace_memberships
                            ADD CONSTRAINT workspace_memberships_status_check
                            CHECK (status IN ('active'));
                    END IF;
                END $$;

                CREATE TABLE IF NOT EXISTS sessions (
                    session_id UUID PRIMARY KEY,
                    token_hash VARCHAR(64) NOT NULL UNIQUE,
                    session_token VARCHAR(64) UNIQUE,
                    user_id UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                    workspace_id UUID REFERENCES workspaces(workspace_id) ON DELETE SET NULL,
                    active_workspace_id UUID REFERENCES workspaces(workspace_id) ON DELETE SET NULL,
                    expires_at TIMESTAMPTZ NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                ALTER TABLE sessions ADD COLUMN IF NOT EXISTS session_token VARCHAR(64);
                ALTER TABLE sessions ADD COLUMN IF NOT EXISTS active_workspace_id UUID
                    REFERENCES workspaces(workspace_id) ON DELETE SET NULL;
                UPDATE sessions
                SET session_token = token_hash,
                    active_workspace_id = workspace_id
                WHERE session_token IS NULL OR active_workspace_id IS NULL;
                CREATE UNIQUE INDEX IF NOT EXISTS sessions_session_token_idx
                    ON sessions (session_token);
                CREATE INDEX IF NOT EXISTS sessions_expires_at_idx
                    ON sessions (expires_at);

                CREATE TABLE IF NOT EXISTS workspace_invites (
                    invite_id UUID PRIMARY KEY,
                    workspace_id UUID NOT NULL REFERENCES workspaces(workspace_id)
                        ON DELETE CASCADE,
                    invited_email VARCHAR(320) NOT NULL,
                    role VARCHAR(16) NOT NULL CHECK (role IN ('editor', 'viewer')),
                    invite_token VARCHAR(64) NOT NULL UNIQUE,
                    invited_by UUID NOT NULL REFERENCES users(user_id),
                    status VARCHAR(16) NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'accepted', 'expired')),
                    expires_at TIMESTAMPTZ NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS workspace_invites_lookup_idx
                    ON workspace_invites (workspace_id, invited_email, status);

                CREATE TABLE IF NOT EXISTS workspace_invitations (
                    invitation_id UUID PRIMARY KEY,
                    workspace_id UUID NOT NULL REFERENCES workspaces(workspace_id)
                        ON DELETE CASCADE,
                    email VARCHAR(320) NOT NULL,
                    role VARCHAR(16) NOT NULL CHECK (role IN ('viewer', 'editor')),
                    token_hash VARCHAR(64) NOT NULL UNIQUE,
                    expires_at TIMESTAMPTZ NOT NULL,
                    created_by UUID NOT NULL REFERENCES users(user_id),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    accepted_at TIMESTAMPTZ
                );
                CREATE INDEX IF NOT EXISTS workspace_invitations_lookup_idx
                    ON workspace_invitations (workspace_id, email, expires_at);

                INSERT INTO workspaces (
                    workspace_id, organization_id, name, encrypted_database_config,
                    workspace_type, created_by
                ) VALUES (
                    '00000000-0000-4000-8000-000000000001',
                    NULL, 'Default Workspace', NULL, 'individual', NULL
                )
                ON CONFLICT (workspace_id) DO NOTHING;
            """)
        _initialized = True
