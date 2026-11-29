from fastapi import HTTPException

from dagit.auth.service import AuthenticatedSession, get_current_session


def get_current_context(token: str) -> AuthenticatedSession:
    """Resolve the authenticated user and their active workspace membership."""
    return get_current_session(token)


def require_editor(context: AuthenticatedSession | None) -> AuthenticatedSession:
    if context is None:
        raise HTTPException(status_code=401, detail="A signed-in user is required")
    if context.role not in {"owner", "editor"}:
        raise HTTPException(status_code=403, detail="Workspace editor role is required")
    return context
