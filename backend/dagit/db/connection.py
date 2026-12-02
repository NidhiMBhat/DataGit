import os
from contextlib import contextmanager
from pathlib import Path
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

from dagit.db.auth_store import get_auth_db_cursor

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "datagit_db")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "password")


def _connect(config: dict):
    conn = psycopg2.connect(
        host=config["host"],
        port=config["port"],
        database=config["database"],
        user=config["user"],
        password=config["password"],
        sslmode=config.get("sslmode", "prefer"),
    )
    return conn


def get_db_connection():
    """Establish a connection to DataGit's control-plane/legacy database."""
    return _connect({
        "host": DB_HOST,
        "port": DB_PORT,
        "database": DB_NAME,
        "user": DB_USER,
        "password": DB_PASSWORD,
        "sslmode": os.getenv("DB_SSLMODE", "prefer"),
    })


def normalize_database_config(config: dict) -> dict:
    required = ("host", "database", "user", "password")
    if any(not isinstance(config.get(field), str) or not config[field].strip()
           for field in required):
        raise ValueError("Database host, name, username, and password are required")
    try:
        port = int(config.get("port", 5432))
    except (TypeError, ValueError) as error:
        raise ValueError("Database port must be an integer") from error
    if not 1 <= port <= 65535:
        raise ValueError("Database port must be between 1 and 65535")
    sslmode = config.get("sslmode", "prefer")
    if sslmode not in {
        "disable", "allow", "prefer", "require", "verify-ca", "verify-full",
    }:
        raise ValueError("Invalid PostgreSQL SSL mode")
    return {
        "host": config["host"].strip(),
        "port": port,
        "database": config["database"].strip(),
        "user": config["user"].strip(),
        "password": config["password"],
        "sslmode": sslmode,
    }


def validate_database_config(config: dict) -> None:
    """Verify credentials without returning driver errors that might contain connection details."""
    normalized = normalize_database_config(config)
    connection = None
    try:
        connection = _connect(normalized)
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1;")
    except psycopg2.Error as error:
        raise ValueError("Could not connect to the target PostgreSQL database") from error
    finally:
        if connection is not None:
            connection.close()


def get_workspace_db_connection(workspace_id: str):
    """Connect to a workspace database override, or fall back to DB_* settings."""
    from dagit.auth.crypto import decrypt_database_config

    with get_auth_db_cursor() as cursor:
        cursor.execute(
            """
            SELECT db_host, db_port, db_name, db_user, db_password_enc, db_sslmode,
                   encrypted_database_config
            FROM workspaces WHERE workspace_id = %s;
            """,
            (workspace_id,),
        )
        workspace = cursor.fetchone()
    if workspace is None:
        raise ValueError(f"Unknown workspace: {workspace_id}")
    if workspace["db_host"] is not None:
        encrypted_password = workspace["db_password_enc"]
        if encrypted_password is None:
            raise RuntimeError("Workspace database password is not configured")
        password = decrypt_database_config(encrypted_password)["password"]
        config = {
            "host": workspace["db_host"],
            "port": workspace["db_port"],
            "database": workspace["db_name"],
            "user": workspace["db_user"],
            "password": password,
            "sslmode": workspace["db_sslmode"] or "prefer",
        }
    elif workspace["encrypted_database_config"] is not None:
        config = decrypt_database_config(workspace["encrypted_database_config"])
    else:
        return get_db_connection()
    return _connect(normalize_database_config(config))


@contextmanager
def get_db_cursor(commit=False):
    """Manage a cursor on the control-plane or legacy default database."""
    conn = get_db_connection()
    cursor = conn.cursor(cursor_factory=RealDictCursor)
    try:
        yield cursor
        if commit:
            conn.commit()
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        cursor.close()
        conn.close()


@contextmanager
def get_workspace_db_cursor(workspace_id: str | None, commit: bool = False):
    """Use a workspace target when scoped, otherwise preserve the legacy DB_* behavior."""
    if workspace_id is None:
        with get_db_cursor(commit=commit) as cursor:
            yield cursor
        return

    conn = get_workspace_db_connection(workspace_id)
    cursor = conn.cursor(cursor_factory=RealDictCursor)
    try:
        yield cursor
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()