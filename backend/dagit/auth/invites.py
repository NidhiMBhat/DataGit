import hashlib
import logging
import os
import secrets
import smtplib
import uuid
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any
from urllib.parse import quote

from dagit.auth.passwords import hash_password, verify_password
from dagit.auth.schema import init_auth_tables
from dagit.db.auth_store import get_auth_db_cursor as get_db_cursor

_LOGGER = logging.getLogger(__name__)
_INVITE_LIFETIME = timedelta(days=7)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _send_invite_email(
    invite_link: str,
    invited_email: str,
    workspace_name: str,
    inviter_name: str,
) -> tuple[bool, str | None]:
    smtp_host = os.getenv("SMTP_HOST")
    smtp_user = os.getenv("SMTP_USER")
    smtp_password = os.getenv("SMTP_PASS")
    if not smtp_host or not smtp_user or not smtp_password:
        _LOGGER.info("SMTP is not configured; workspace invitation link: %s", invite_link)
        return False, None

    message = EmailMessage()
    message["Subject"] = f"Invitation to join {workspace_name} on DataGit"
    message["From"] = os.getenv("SMTP_FROM", smtp_user)
    message["To"] = invited_email
    message.set_content(
        f"{inviter_name} invited you to join {workspace_name} on DataGit.\n\n"
        f"Accept the invitation within seven days:\n{invite_link}\n"
    )
    try:
        port = int(os.getenv("SMTP_PORT", "587"))
        with smtplib.SMTP(smtp_host, port, timeout=15) as smtp:
            smtp.starttls()
            smtp.login(smtp_user, smtp_password)
            smtp.send_message(message)
    except (OSError, ValueError, smtplib.SMTPException) as error:
        _LOGGER.exception("Could not send DataGit invitation email")
        return False, str(error)
    return True, None


def create_invite(
    workspace_id: str,
    inviter_user_id: str,
    invited_email: str,
    role: str,
) -> dict[str, Any]:
    email = invited_email.strip().casefold()
    if not email or "@" not in email or len(email) > 320:
        raise ValueError("A valid invitation email is required")
    if role not in {"editor", "viewer"}:
        raise ValueError("Invitation role must be editor or viewer")

    init_auth_tables()
    invite_token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + _INVITE_LIFETIME
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("""
            SELECT w.name, w.workspace_type,
                   COALESCE(NULLIF(u.full_name, ''), u.username) AS inviter_name,
                   m.role AS inviter_role
            FROM workspaces w
            JOIN workspace_memberships m
              ON m.workspace_id = w.workspace_id AND m.user_id = %s
            JOIN users u ON u.user_id = m.user_id
            WHERE w.workspace_id = %s AND m.status = 'active';
        """, (inviter_user_id, workspace_id))
        workspace = cursor.fetchone()
        if workspace is None:
            raise PermissionError("Inviter is not an active member of this workspace")
        if workspace["workspace_type"] != "organization":
            raise ValueError("Invitations are available only for organization workspaces")
        if workspace["inviter_role"] != "owner":
            raise PermissionError("Only the organization owner can invite collaborators")
        cursor.execute("""
            SELECT 1 FROM workspace_memberships m
            JOIN users u ON u.user_id = m.user_id
            WHERE m.workspace_id = %s AND u.email = %s AND m.status = 'active';
        """, (workspace_id, email))
        if cursor.fetchone():
            raise ValueError("This email already has access to the workspace")
        cursor.execute("""
            UPDATE workspace_invites
            SET status = 'expired'
            WHERE workspace_id = %s AND invited_email = %s AND status = 'pending';
        """, (workspace_id, email))
        cursor.execute("""
            INSERT INTO workspace_invites (
                invite_id, workspace_id, invited_email, role, invite_token,
                invited_by, status, expires_at
            ) VALUES (%s, %s, %s, %s, %s, %s, 'pending', %s);
        """, (
            str(uuid.uuid4()), workspace_id, email, role, _token_hash(invite_token),
            inviter_user_id, expires_at,
        ))

    frontend_url = os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/")
    invite_link = f"{frontend_url}/accept-invite?token={quote(invite_token)}"
    email_sent, email_error = _send_invite_email(
        invite_link, email, workspace["name"], workspace["inviter_name"]
    )
    result: dict[str, Any] = {
        "invite_token": invite_token,
        "invited_email": email,
        "role": role,
        "expires_at": expires_at.isoformat(),
        "invite_link": invite_link,
        "email_sent": email_sent,
    }
    if email_error:
        result["email_error"] = "Invitation email could not be sent; share the invite link manually"
    return result


def get_invite_details(invite_token: str) -> dict[str, Any]:
    if not invite_token:
        raise ValueError("Invitation token is required")
    init_auth_tables()
    expired = False
    details = None
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("""
            SELECT i.invite_id, i.invited_email, i.role, i.expires_at, i.status,
                   w.workspace_id, w.name AS workspace_name,
                   COALESCE(NULLIF(u.full_name, ''), u.username) AS inviter_name,
                   EXISTS (SELECT 1 FROM users x WHERE x.email = i.invited_email)
                       AS account_exists
            FROM workspace_invites i
            JOIN workspaces w ON w.workspace_id = i.workspace_id
            JOIN users u ON u.user_id = i.invited_by
            WHERE i.invite_token = %s;
        """, (_token_hash(invite_token),))
        invite = cursor.fetchone()
        if invite is None:
            raise ValueError("Invitation is invalid")
        if invite["status"] != "pending":
            raise ValueError("Invitation is expired or already used")
        expires_at = invite["expires_at"]
        if isinstance(expires_at, str):
            expires_at = datetime.fromisoformat(expires_at)
        if expires_at <= datetime.now(timezone.utc):
            cursor.execute("""
                UPDATE workspace_invites SET status = 'expired'
                WHERE invite_id = %s;
            """, (invite["invite_id"],))
            expired = True
        else:
            details = dict(invite)
            details["account_exists"] = bool(details["account_exists"])
            details.pop("invite_id", None)
            details["expires_at"] = expires_at
    if expired:
        raise ValueError("Invitation is expired or already used")
    if details is None:
        raise RuntimeError("Invitation details could not be loaded")
    return details


def accept_invite(
    invite_token: str,
    full_name: str | None = None,
    password: str | None = None,
    session_token: str | None = None,
    context=None,
) -> dict[str, Any]:
    if not invite_token:
        raise ValueError("Invitation token is required")
    init_auth_tables()
    invite_expired = False
    response: dict[str, Any] | None = None
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("""
            SELECT invite_id, workspace_id, invited_email, role, expires_at, status
            FROM workspace_invites
            WHERE invite_token = %s;
        """, (_token_hash(invite_token),))
        invite = cursor.fetchone()
        if invite is None or invite["status"] != "pending":
            raise ValueError("Invitation is invalid or already used")
        expires_at = invite["expires_at"]
        if isinstance(expires_at, str):
            expires_at = datetime.fromisoformat(expires_at)
        if expires_at <= datetime.now(timezone.utc):
            cursor.execute("""
                UPDATE workspace_invites SET status = 'expired'
                WHERE invite_id = %s;
            """, (invite["invite_id"],))
            invite_expired = True
        else:
            email = invite["invited_email"]
            user = None
            cursor.execute("""
                SELECT user_id, password_hash
                FROM users WHERE email = %s;
            """, (email,))
            user = cursor.fetchone()

            if context is not None:
                if context.email.casefold() != email.casefold():
                    raise PermissionError("Invitation email does not match the signed-in account")
                if user is None or str(user["user_id"]) != str(context.user_id):
                    raise PermissionError("Signed-in account does not match the invitation")
            elif user is not None:
                if not password or not verify_password(password, user["password_hash"]):
                    raise PermissionError("Sign in with the invited email and correct password to accept")
            else:
                name = (full_name or "").strip()
                if not name or len(name) > 160:
                    raise ValueError("Full name is required to create an account")
                password_hash = hash_password(password or "")
                user_id = str(uuid.uuid4())
                cursor.execute("""
                    INSERT INTO users (user_id, email, username, full_name, password_hash, role)
                    VALUES (%s, %s, %s, %s, %s, 'editor')
                    RETURNING user_id;
                """, (user_id, email, name, name, password_hash))
                user = {"user_id": cursor.fetchone()["user_id"]}

            user_id = str(user["user_id"])
            cursor.execute("""
                INSERT INTO workspace_memberships (
                    membership_id, workspace_id, user_id, role, status
                ) VALUES (%s, %s, %s, %s, 'active')
                ON CONFLICT (workspace_id, user_id)
                DO UPDATE SET role = EXCLUDED.role, status = 'active';
            """, (
                str(uuid.uuid4()), invite["workspace_id"], user_id, invite["role"],
            ))
            cursor.execute("""
                UPDATE workspace_invites SET status = 'accepted'
                WHERE invite_id = %s;
            """, (invite["invite_id"],))

            token = session_token
            expires_at = None
            if token:
                token_hash = _token_hash(token)
                cursor.execute("""
                    UPDATE sessions
                    SET workspace_id = %s, active_workspace_id = %s
                    WHERE (session_token = %s OR token_hash = %s)
                      AND user_id = %s AND expires_at > CURRENT_TIMESTAMP
                    RETURNING expires_at;
                """, (
                    invite["workspace_id"], invite["workspace_id"],
                    token_hash, token_hash, user_id,
                ))
                session = cursor.fetchone()
                if session is None:
                    raise PermissionError("A valid signed-in session is required")
                expires_at = session["expires_at"]
            elif context is not None:
                cursor.execute("""
                    UPDATE sessions
                    SET workspace_id = %s, active_workspace_id = %s
                    WHERE session_id = %s
                    RETURNING expires_at;
                """, (
                    invite["workspace_id"], invite["workspace_id"], context.session_id,
                ))
                session = cursor.fetchone()
                if session is None:
                    raise PermissionError("A valid signed-in session is required")
                expires_at = session["expires_at"]
                token = ""
            else:
                token = secrets.token_urlsafe(32)
                hashed = _token_hash(token)
                expires_at = datetime.now(timezone.utc) + timedelta(hours=12)
                cursor.execute("""
                    INSERT INTO sessions (
                        session_id, token_hash, session_token, user_id, workspace_id,
                        active_workspace_id, expires_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s);
                """, (
                    str(uuid.uuid4()), hashed, hashed, user_id,
                    invite["workspace_id"], invite["workspace_id"], expires_at,
                ))

            from dagit.auth.service import _session_response

            response = _session_response(
                cursor, user_id, token, expires_at, str(invite["workspace_id"])
            )
    if invite_expired:
        raise ValueError("Invitation has expired")
    if response is None:
        raise RuntimeError("Invitation acceptance did not create a session")
    return response
