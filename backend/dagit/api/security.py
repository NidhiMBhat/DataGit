import hmac
import os

from fastapi import HTTPException, Request

from dagit.auth.dependencies import get_current_context, require_editor
from dagit.auth.service import AuthenticatedSession

_TRUTHY = {"1", "true", "yes", "on"}


class DirtyWorkspaceError(ValueError):
    """Raised when a destructive workspace operation is blocked by uncommitted DB changes."""


def _is_truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in _TRUTHY


def is_read_only_mode() -> bool:
    return _is_truthy(os.getenv("DATAGIT_READ_ONLY"))


def is_dirty_protection_enabled() -> bool:
    return _is_truthy(os.getenv("DATAGIT_PROTECT_UNCOMMITTED"))


def _extract_token(request: Request) -> str | None:
    api_key = request.headers.get("X-API-Key")
    if api_key:
        return api_key.strip()
    auth = request.headers.get("Authorization")
    if auth and auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


def _extract_session_token(request: Request) -> str | None:
    cookie_token = request.cookies.get("datagit_session")
    if cookie_token:
        return cookie_token
    authorization = request.headers.get("Authorization", "")
    if authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def _auth_config() -> tuple[bool, str | None, str | None]:
    write_key = os.getenv("DATAGIT_API_KEY") or None
    read_key = os.getenv("DATAGIT_READ_API_KEY") or None
    auth_setting = os.getenv("DATAGIT_REQUIRE_AUTH")
    require_auth = bool(write_key or read_key) or (
        True if auth_setting is None else _is_truthy(auth_setting)
    )
    return require_auth, write_key, read_key


def _matches(token: str | None, expected: str | None) -> bool:
    if not token or not expected:
        return False
    return hmac.compare_digest(token, expected)


def _request_session(request: Request) -> AuthenticatedSession | None:
    cookie_token = request.cookies.get("datagit_session")
    if cookie_token:
        try:
            return get_current_context(cookie_token)
        except ValueError as error:
            raise HTTPException(status_code=401, detail="Invalid or expired user session") from error

    session_token = _extract_session_token(request)
    if session_token:
        try:
            return get_current_context(session_token)
        except ValueError:
            pass

    require_auth, write_key, read_key = _auth_config()
    token = _extract_token(request)
    if _matches(token, write_key) or _matches(token, read_key):
        return None
    if not require_auth:
        return None
    raise HTTPException(status_code=401, detail="Invalid or missing API key")


def verify_read_access(request: Request) -> AuthenticatedSession | None:
    """Require a user session or an explicitly configured read/write API key."""
    return _request_session(request)


def verify_write_access(request: Request) -> AuthenticatedSession | None:
    """Allow editors and admin API keys to perform mutations."""
    if is_read_only_mode():
        raise HTTPException(status_code=403, detail="DataGit API is in read-only mode")
    cookie_token = request.cookies.get("datagit_session")
    if cookie_token:
        try:
            actor = get_current_context(cookie_token)
        except ValueError as error:
            raise HTTPException(status_code=401, detail="Invalid or expired user session") from error
        return require_editor(actor)

    session_token = _extract_session_token(request)
    if session_token:
        try:
            actor = get_current_context(session_token)
        except ValueError:
            actor = None
        if actor is not None:
            return require_editor(actor)

    require_auth, write_key, read_key = _auth_config()
    token = _extract_token(request)
    if _matches(token, write_key):
        return None
    if _matches(token, read_key):
        raise HTTPException(status_code=403, detail="Write access requires an admin API key")
    if not require_auth:
        return None
    raise HTTPException(status_code=401, detail="Invalid or missing API key")
