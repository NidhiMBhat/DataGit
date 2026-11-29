import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from dagit.api.security import (
    DirtyWorkspaceError,
    verify_read_access,
    verify_write_access,
)
from dagit.assistant.assistant_service import ask_datagit, get_suggested_questions
from dagit.auth.service import (
    AuthenticatedSession,
    accept_invitation,
    configure_workspace_db,
    create_invitation,
    create_organization,
    create_workspace,
    get_session_info,
    login,
    list_workspace_members,
    logout,
    register_invitation,
    register_user,
    select_workspace,
    update_workspace_member_role,
)
from dagit.auth.dependencies import get_current_context
from dagit.auth.invites import accept_invite, create_invite, get_invite_details
from dagit.db.connection import get_workspace_db_cursor
from dagit.diff.diff_service import compare_commits, compare_snapshots
from dagit.reports.merge_events import get_tracking_start_date
from dagit.reports.report_service import (
    generate_csv_report,
    generate_pdf_report,
    generate_report,
)
from dagit.versioning.branch import create_branch, list_branches
from dagit.versioning.checkout import checkout_branch, checkout_commit
from dagit.versioning.commit import create_commit
from dagit.versioning.demo_scenarios import DEMO_SCENARIOS, execute_demo_scenario
from dagit.versioning.history import get_commit, get_history
from dagit.versioning.merge import MergeConflictError, merge_branch, merge_commits
from dagit.versioning.metadata import init_metadata_tables
from dagit.versioning.rollback import rollback
from dagit.versioning.snapshot import compute_snapshot_hash, generate_database_snapshot
from dagit.versioning.storage import load_snapshot_from_storage
from dagit.versioning.storage_benchmark import (
    benchmark_commits,
    benchmark_snapshots,
    generate_synthetic_snapshots,
)


router = APIRouter(prefix="/api")


class CommitRequest(BaseModel):
    message: str = Field(min_length=1)
    author: str | None = Field(default=None, min_length=1, max_length=100)
    parent_commit_id: int | None = None


class BranchRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    from_commit_id: int | None = None


class RollbackRequest(BaseModel):
    commit_id: int | None = None
    author: str = Field(default="DataGit", min_length=1, max_length=100)
    allow_dirty: bool = False


class MergeRequest(BaseModel):
    source_commit_id: int | None = None
    source_branch: str | None = None
    author: str = Field(default="DataGit", min_length=1, max_length=100)
    message: str | None = None
    is_preview: bool = False
    workspace_id: str = "default"


class SyntheticWorkloadRequest(BaseModel):
    table_count: int = Field(default=3, ge=1, le=20)
    rows_per_table: int = Field(default=50, ge=1, le=1000)
    snapshot_count: int = Field(default=10, ge=1, le=100)
    change_ratio: float = Field(default=0.1, ge=0.0, le=1.0)


class StorageBenchmarkRequest(BaseModel):
    commit_ids: list[int] | None = Field(default=None, min_length=1, max_length=100)
    iterations: int = Field(default=1, ge=1, le=20)
    synthetic_workload: SyntheticWorkloadRequest | None = None


class OrganizationRegistrationRequest(BaseModel):
    organization_name: str = Field(min_length=1, max_length=160)
    username: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=6, max_length=256)
    workspace_name: str = Field(default="Default Workspace", min_length=1, max_length=160)
    database_host: str = Field(min_length=1, max_length=255)
    database_port: int = Field(default=5432, ge=1, le=65535)
    database_name: str = Field(min_length=1, max_length=63)
    database_username: str = Field(min_length=1, max_length=128)
    database_password: str = Field(min_length=1, max_length=256)
    database_sslmode: str = "prefer"


class UserRegistrationRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=160)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=6, max_length=256)
    account_type: str = "individual"
    organization_name: str | None = Field(default=None, max_length=160)
    db_config: dict | None = None
    use_default_db: bool = False
    token: str | None = None
    username: str | None = None


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)
    workspace_id: str | None = None


class InvitationAcceptRequest(BaseModel):
    token: str = Field(min_length=1)


class InvitationRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    role: str


class MemberRoleRequest(BaseModel):
    role: str


class WorkspaceCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    database_host: str = Field(min_length=1, max_length=255)
    database_port: int = Field(default=5432, ge=1, le=65535)
    database_name: str = Field(min_length=1, max_length=63)
    database_username: str = Field(min_length=1, max_length=128)
    database_password: str = Field(min_length=1, max_length=256)
    database_sslmode: str = "prefer"


class WorkspaceDatabaseConfigRequest(BaseModel):
    host: str | None = None
    port: int | None = Field(default=None, ge=1, le=65535)
    dbname: str | None = None
    user: str | None = None
    password: str | None = None
    sslmode: str = "prefer"
    use_default_env: bool = False


class WorkspaceInviteRequest(BaseModel):
    invited_email: str = Field(min_length=3, max_length=320)
    role: str


class InviteAcceptRequest(BaseModel):
    token: str = Field(min_length=1)
    full_name: str | None = Field(default=None, max_length=160)
    password: str | None = Field(default=None, max_length=256)


def _workspace_id(actor: AuthenticatedSession | None) -> str | None:
    if actor is None:
        return None
    if actor.workspace_id is None:
        raise HTTPException(status_code=409, detail="Select a project before using the API")
    return actor.workspace_id


def _session_token(request: Request) -> str:
    cookie = request.cookies.get("datagit_session")
    if cookie:
        return cookie
    authorization = request.headers.get("Authorization", "")
    return authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""


def _set_session_cookie(request: Request, response: Response, payload: dict) -> dict:
    result = dict(payload)
    token = result.pop("token")
    secure_override = os.getenv("DATAGIT_COOKIE_SECURE")
    secure = (
        secure_override.strip().lower() in {"1", "true", "yes", "on"}
        if secure_override is not None
        else request.url.scheme == "https"
    )
    response.set_cookie(
        "datagit_session",
        token,
        max_age=12 * 60 * 60,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/api",
    )
    return result


@router.post("/auth/organizations", status_code=201)
def post_create_organization(
    request: OrganizationRegistrationRequest,
    response: Response,
    http_request: Request,
):
    try:
        payload = create_organization(
            request.organization_name,
            request.username,
            request.email,
            request.password,
            request.workspace_name,
            request.database_host,
            request.database_port,
            request.database_name,
            request.database_username,
            request.database_password,
            request.database_sslmode,
        )
        return _set_session_cookie(http_request, response, payload)
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post("/auth/login")
def post_login(request: LoginRequest, response: Response, http_request: Request):
    try:
        payload = login(request.email, request.password, request.workspace_id)
        return _set_session_cookie(http_request, response, payload)
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error


@router.post("/auth/register")
def post_auth_register(
    request: UserRegistrationRequest,
    response: Response,
    http_request: Request,
):
    try:
        if request.token:
            payload = register_invitation(
                request.token,
                request.full_name or request.username or "",
                request.password,
            )
        else:
            if not request.full_name:
                raise ValueError("Full name is required")
            payload = register_user(
                request.full_name,
                request.email,
                request.password,
                request.account_type,
                organization_name=request.organization_name,
                db_config=request.db_config,
                use_default_db=request.use_default_db,
            )
        return _set_session_cookie(http_request, response, payload)
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/auth/me")
@router.get("/auth/session")
def read_auth_session(actor: AuthenticatedSession | None = Depends(verify_read_access)):
    if actor is None:
        raise HTTPException(status_code=401, detail="A user session is required")
    return get_session_info(actor)


@router.get("/invites/{token}")
def read_invite(token: str):
    try:
        return get_invite_details(token)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post("/invites/accept")
def post_accept_invite(
    request: InviteAcceptRequest,
    http_request: Request,
    response: Response,
):
    session_token = _session_token(http_request)
    actor = None
    if session_token:
        try:
            actor = get_current_context(session_token)
        except ValueError:
            session_token = ""
    try:
        payload = accept_invite(
            request.token,
            full_name=request.full_name,
            password=request.password,
            session_token=session_token or None,
            context=actor,
        )
        if payload.get("token"):
            return _set_session_cookie(http_request, response, payload)
        payload.pop("token", None)
        return payload
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/workspaces/{workspace_id}/db-config")
def post_workspace_database_config(
    workspace_id: str,
    request: WorkspaceDatabaseConfigRequest,
    actor: AuthenticatedSession | None = Depends(verify_write_access),
):
    if actor is None:
        raise HTTPException(status_code=401, detail="A signed-in workspace editor is required")
    try:
        return configure_workspace_db(
            workspace_id,
            actor.user_id,
            host=request.host,
            port=request.port,
            dbname=request.dbname,
            user=request.user,
            password=request.password,
            use_default_env=request.use_default_env,
            sslmode=request.sslmode,
        )
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/workspaces/{workspace_id}/invites", status_code=201)
def post_create_workspace_invite(
    workspace_id: str,
    request: WorkspaceInviteRequest,
    actor: AuthenticatedSession | None = Depends(verify_write_access),
):
    if actor is None:
        raise HTTPException(status_code=401, detail="A signed-in workspace editor is required")
    try:
        return create_invite(
            workspace_id, actor.user_id, request.invited_email, request.role
        )
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/workspaces")
def read_workspaces(actor: AuthenticatedSession | None = Depends(verify_read_access)):
    if actor is None:
        raise HTTPException(status_code=401, detail="A user session is required")
    return get_session_info(actor)["workspaces"]


@router.post("/auth/logout")
def post_logout(
    request: Request,
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    if actor is None:
        raise HTTPException(status_code=401, detail="A user session is required")
    logout(_session_token(request))
    response = Response(status_code=204)
    response.delete_cookie("datagit_session", path="/api", samesite="lax")
    return response


@router.post("/auth/select-workspace")
def post_select_workspace(
    workspace_id: str,
    request: Request,
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    if actor is None:
        raise HTTPException(status_code=401, detail="A user session is required")
    try:
        return select_workspace(_session_token(request), workspace_id)
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error


@router.post("/auth/invitations/accept")
def post_accept_invitation(
    request_body: InvitationAcceptRequest,
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    if actor is None:
        raise HTTPException(status_code=401, detail="Log in before accepting this invitation")
    try:
        accept_invitation(request_body.token, actor)
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"accepted": True}


@router.post("/workspaces", status_code=201)
def post_create_workspace(
    request: WorkspaceCreateRequest,
    actor: AuthenticatedSession | None = Depends(verify_write_access),
):
    if actor is None:
        raise HTTPException(status_code=401, detail="A signed-in organization administrator is required")
    try:
        return create_workspace(
            actor,
            request.name,
            request.database_host,
            request.database_port,
            request.database_name,
            request.database_username,
            request.database_password,
            request.database_sslmode,
        )
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post("/workspaces/{workspace_id}/invitations", status_code=201)
def post_invite_collaborator(
    workspace_id: str,
    request: InvitationRequest,
    actor: AuthenticatedSession | None = Depends(verify_write_access),
):
    if actor is None:
        raise HTTPException(status_code=401, detail="A signed-in organization administrator is required")
    try:
        return create_invitation(actor, workspace_id, request.email, request.role)
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/workspaces/{workspace_id}/members")
def read_workspace_members(
    workspace_id: str,
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    if actor is None:
        raise HTTPException(status_code=401, detail="A user session is required")
    try:
        return list_workspace_members(actor, workspace_id)
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error


@router.put("/workspaces/{workspace_id}/members/{user_id}")
def put_workspace_member_role(
    workspace_id: str,
    user_id: str,
    request: MemberRoleRequest,
    actor: AuthenticatedSession | None = Depends(verify_write_access),
):
    if actor is None:
        raise HTTPException(status_code=401, detail="A signed-in organization administrator is required")
    try:
        update_workspace_member_role(actor, workspace_id, user_id, request.role)
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"updated": True, "role": request.role}


class DemoSimulateRequest(BaseModel):
    scenario: str = Field(default="flash_sale")
    custom_sql: str | None = None


@router.post("/commits", status_code=201)
def post_commit(
    request: CommitRequest,
    actor: AuthenticatedSession | None = Depends(verify_write_access),
):
    try:
        if actor is not None:
            commit_id = create_commit(
                request.message,
                actor.username,
                request.parent_commit_id,
                workspace_id=_workspace_id(actor),
                actor_id=actor.user_id,
            )
        else:
            if request.author is None:
                raise HTTPException(status_code=422, detail="author is required for API-key access")
            commit_id = create_commit(request.message, request.author, request.parent_commit_id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"commit_id": commit_id}


@router.get("/commits/{commit_id}")
def read_commit(
    commit_id: int,
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    try:
        return get_commit(commit_id, workspace_id=_workspace_id(actor))
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.get("/history")
def read_history(
    branch: str | None = None,
    limit: int | None = None,
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    try:
        return get_history(branch, limit, workspace_id=_workspace_id(actor))
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/branches")
def read_branches(actor: AuthenticatedSession | None = Depends(verify_read_access)):
    return list_branches(workspace_id=_workspace_id(actor))


@router.post("/branches", status_code=201)
def post_branch(
    request: BranchRequest,
    actor: AuthenticatedSession | None = Depends(verify_write_access),
):
    try:
        return create_branch(
            request.name, request.from_commit_id, workspace_id=_workspace_id(actor)
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/checkout/commits/{commit_id}")
def post_checkout_commit(
    commit_id: int,
    allow_dirty: bool = False,
    actor: AuthenticatedSession | None = Depends(verify_write_access),
):
    try:
        checkout_commit(
            commit_id, allow_dirty=allow_dirty, workspace_id=_workspace_id(actor)
        )
    except DirtyWorkspaceError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return {"commit_id": commit_id, "detached": True}


@router.post("/checkout/branches/{name:path}")
def post_checkout_branch(
    name: str,
    allow_dirty: bool = False,
    actor: AuthenticatedSession | None = Depends(verify_write_access),
):
    try:
        head_commit = checkout_branch(
            name, allow_dirty=allow_dirty, workspace_id=_workspace_id(actor)
        )
    except DirtyWorkspaceError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return {"branch": name, "head_commit": head_commit}


@router.post("/rollback")
def post_rollback(
    request: RollbackRequest,
    actor: AuthenticatedSession | None = Depends(verify_write_access),
):
    try:
        if actor is not None:
            commit_id = rollback(
                request.commit_id,
                actor.username,
                allow_dirty=request.allow_dirty,
                workspace_id=_workspace_id(actor),
                actor_id=actor.user_id,
            )
        else:
            commit_id = rollback(
                request.commit_id, request.author, allow_dirty=request.allow_dirty
            )
    except DirtyWorkspaceError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"rollback_commit_id": commit_id}


@router.get("/diff/{from_commit_id}/{to_commit_id}")
def read_diff(
    from_commit_id: int,
    to_commit_id: int,
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    try:
        return compare_commits(
            from_commit_id, to_commit_id, workspace_id=_workspace_id(actor)
        )
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.get("/schema")
def read_schema(
    commit_id: int | None = None,
    branch: str | None = None,
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    """Inspect the database schema, tables, constraints, indexes, and views for any branch, commit, or current database."""
    try:
        workspace_id = _workspace_id(actor)
        if commit_id is not None:
            commit_meta = get_commit(commit_id, workspace_id=workspace_id)
            state_id = commit_meta["state_id"]
            snapshot = load_snapshot_from_storage(state_id)
            target = f"Commit #{commit_id}: {commit_meta.get('message', '')}"
        elif branch is not None:
            branches = {
                b["name"]: b for b in list_branches(workspace_id=workspace_id)
            }
            if branch not in branches:
                raise ValueError(f"Unknown branch: {branch}")
            head_id = branches[branch]["head_commit"]
            if head_id is None:
                return {
                    "target": f"Branch '{branch}' (Empty)",
                    "branch": branch,
                    "tables": {},
                    "views": {},
                    "sequences": {},
                    "total_tables": 0,
                    "total_views": 0,
                    "total_sequences": 0,
                }
            commit_meta = get_commit(head_id, workspace_id=workspace_id)
            state_id = commit_meta["state_id"]
            snapshot = load_snapshot_from_storage(state_id)
            target = f"Branch '{branch}' (HEAD #{head_id})"
        else:
            snapshot = generate_database_snapshot(workspace_id=workspace_id)
            target = "Current Working Database (Live Workspace)"

        tables_summary = {}
        for tbl_name, tbl_data in snapshot.get("tables", {}).items():
            cols = tbl_data.get("columns", [])
            constrs = tbl_data.get("constraints", [])
            pk_cols = set()
            fk_links = []
            for c in constrs:
                if c.get("type") == "p":
                    pk_cols.update(c.get("columns") or [])
                elif c.get("type") == "f":
                    fk_links.append({
                        "name": c.get("name"),
                        "columns": c.get("columns", []),
                        "referenced_table": c.get("referenced_table"),
                        "referenced_columns": c.get("referenced_columns", []),
                    })

            enriched_cols = []
            for col in cols:
                enriched_cols.append({
                    **col,
                    "is_pk": col.get("name") in pk_cols,
                })

            tables_summary[tbl_name] = {
                "columns": enriched_cols,
                "constraints": constrs,
                "foreign_keys": fk_links,
                "indexes": tbl_data.get("indexes", []),
                "row_count": len(tbl_data.get("rows", [])),
            }

        return {
            "target": target,
            "commit_id": commit_id,
            "branch": branch,
            "tables": tables_summary,
            "views": snapshot.get("views", {}),
            "sequences": snapshot.get("sequences", {}),
            "total_tables": len(tables_summary),
            "total_views": len(snapshot.get("views", {})),
            "total_sequences": len(snapshot.get("sequences", {})),
        }
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/merge")
def post_merge(
    request: MergeRequest,
    http_request: Request,
):
    actor = (
        verify_read_access(http_request)
        if request.is_preview
        else verify_write_access(http_request)
    )
    if (request.source_commit_id is None) == (request.source_branch is None):
        raise HTTPException(
            status_code=422,
            detail="Provide exactly one of source_commit_id or source_branch",
        )
    if actor is not None:
        workspace_id = _workspace_id(actor)
    else:
        workspace_id = (
            None if request.workspace_id == "default" else request.workspace_id
        )
    author = actor.username if actor is not None else request.author
    actor_id = actor.user_id if actor is not None else None
    try:
        if request.source_branch is not None:
            commit_id = merge_branch(
                request.source_branch,
                author,
                request.message,
                workspace_id=workspace_id,
                actor_id=actor_id,
                is_preview=request.is_preview,
            )
        elif request.source_commit_id is not None:
            commit_id = merge_commits(
                request.source_commit_id,
                author,
                request.message,
                source_branch=request.source_branch,
                workspace_id=workspace_id,
                actor_id=actor_id,
                is_preview=request.is_preview,
            )
        else:
            raise HTTPException(
                status_code=422,
                detail="Provide exactly one of source_commit_id or source_branch",
            )
    except MergeConflictError as error:
        raise HTTPException(
            status_code=409,
            detail={"message": str(error), "conflicts": error.conflicts},
        ) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"merge_commit_id": commit_id, "preview": request.is_preview}


@router.post("/storage/benchmark")
def post_storage_benchmark(
    request: StorageBenchmarkRequest,
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    if (request.commit_ids is None) == (request.synthetic_workload is None):
        raise HTTPException(
            status_code=422,
            detail="Provide exactly one of commit_ids or synthetic_workload",
        )
    try:
        if request.commit_ids is not None:
            return benchmark_commits(
                request.commit_ids,
                iterations=request.iterations,
                workspace_id=_workspace_id(actor),
            )
        workload = request.synthetic_workload
        snapshots = generate_synthetic_snapshots(
            table_count=workload.table_count,
            rows_per_table=workload.rows_per_table,
            snapshot_count=workload.snapshot_count,
            change_ratio=workload.change_ratio,
        )
        result = benchmark_snapshots(
            snapshots,
            iterations=request.iterations,
            workspace_id=_workspace_id(actor),
        )
        return {"synthetic_workload": workload.model_dump(), **result}
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/workspace/status")
def read_workspace_status(
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    """Detect if uncommitted changes exist in PostgreSQL compared to active branch HEAD."""
    workspace_id = _workspace_id(actor)
    init_metadata_tables(workspace_id=workspace_id)
    with get_workspace_db_cursor(workspace_id) as cursor:
        cursor.execute("""
            SELECT w.active_branch, w.detached_commit, b.head_commit
            FROM datagit_workspace w
            LEFT JOIN datagit_branches b ON b.name = w.active_branch
            WHERE w.singleton = TRUE;
        """)
        workspace = cursor.fetchone()
        current_head = (
            workspace["head_commit"]
            if workspace and workspace["active_branch"] is not None
            else (workspace["detached_commit"] if workspace else None)
        )
        active_branch = workspace["active_branch"] if workspace else None

        if current_head is None:
            return {
                "is_dirty": False,
                "current_head": None,
                "active_branch": active_branch,
                "summary": None,
                "schema_changes": [],
                "row_changes": [],
            }

        cursor.execute(
            "SELECT state_id FROM datagit_commits WHERE commit_id = %s;",
            (current_head,),
        )
        head_row = cursor.fetchone()
        if head_row is None:
            return {
                "is_dirty": False,
                "current_head": current_head,
                "active_branch": active_branch,
                "summary": None,
                "schema_changes": [],
                "row_changes": [],
            }

        head_snapshot = load_snapshot_from_storage(head_row["state_id"])
        current_snapshot = generate_database_snapshot(cursor=cursor)
        import json
        current_snapshot_norm = json.loads(json.dumps(current_snapshot, default=str))

        diff_res = compare_snapshots(head_snapshot, current_snapshot_norm)
        is_dirty = bool(
            (diff_res.get("schema_changes") and len(diff_res["schema_changes"]) > 0) or
            (diff_res.get("row_changes") and len(diff_res["row_changes"]) > 0)
        )
        head_hash = compute_snapshot_hash(head_snapshot)
        current_hash = compute_snapshot_hash(current_snapshot_norm)

        return {
            "is_dirty": is_dirty,
            "current_head": current_head,
            "active_branch": active_branch,
            "head_hash": head_hash,
            "current_hash": current_hash,
            "summary": diff_res["summary"] if diff_res else {
                "tables_added": 0, "tables_dropped": 0, "tables_altered": 0,
                "rows_inserted": 0, "rows_deleted": 0, "rows_updated": 0,
            },
            "schema_changes": diff_res["schema_changes"] if diff_res else [],
            "row_changes": diff_res["row_changes"] if diff_res else [],
        }


@router.get("/demo/scenarios")
def read_demo_scenarios(
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    """List available e-commerce database manipulation scenarios for live demonstrations."""
    scenarios = []
    for key, item in DEMO_SCENARIOS.items():
        scenarios.append({
            "key": key,
            "title": item["title"],
            "description": item["description"],
            "suggested_commit_message": item["suggested_commit_message"],
            "sql": item["sql"].strip(),
        })
    return {
        "scenarios": scenarios,
        "can_reset": actor is None or actor.role in {"owner", "editor"},
    }


@router.post("/demo/simulate")
def post_demo_simulate(
    request: DemoSimulateRequest,
    actor: AuthenticatedSession | None = Depends(verify_write_access),
):
    """Execute a live demo manipulation scenario or custom SQL on PostgreSQL."""
    try:
        result = execute_demo_scenario(
            request.scenario,
            custom_sql=request.custom_sql,
            workspace_id=_workspace_id(actor),
        )
        status = read_workspace_status(actor)
        return {**result, "workspace_status": status}
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/reports")
def read_report(
    mode: str = Query("activity", pattern="^(activity|data_schema|merge_conflict)$"),
    date_range: str = Query("monthly", pattern="^(weekly|monthly|custom)$"),
    start_date: str | None = None,
    end_date: str | None = None,
    branch: str | None = None,
    table: str | None = None,
    timezone: str = "UTC",
    workspace_id: str = "default",
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    """Generate dynamic analytics report for activity, data/schema changes, or merge outcomes."""
    try:
        return generate_report(
            mode=mode,
            date_range=date_range,
            start_date=start_date,
            end_date=end_date,
            branch=branch,
            table=table,
            workspace_id=_workspace_id(actor) if actor is not None else workspace_id,
            tz_label=timezone,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/reports/export/csv")
def export_report_csv(
    mode: str = Query("activity", pattern="^(activity|data_schema|merge_conflict)$"),
    date_range: str = Query("monthly", pattern="^(weekly|monthly|custom)$"),
    start_date: str | None = None,
    end_date: str | None = None,
    branch: str | None = None,
    table: str | None = None,
    timezone: str = "UTC",
    workspace_id: str = "default",
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    """Export the dynamic report as CSV reconciling with the dashboard query."""
    try:
        report_data = generate_report(
            mode=mode,
            date_range=date_range,
            start_date=start_date,
            end_date=end_date,
            branch=branch,
            table=table,
            workspace_id=_workspace_id(actor) if actor is not None else workspace_id,
            tz_label=timezone,
        )
        csv_content, filename = generate_csv_report(report_data)
        return Response(
            content=csv_content,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/reports/export/pdf")
def export_report_pdf(
    mode: str = Query("activity", pattern="^(activity|data_schema|merge_conflict)$"),
    date_range: str = Query("monthly", pattern="^(weekly|monthly|custom)$"),
    start_date: str | None = None,
    end_date: str | None = None,
    branch: str | None = None,
    table: str | None = None,
    timezone: str = "UTC",
    workspace_id: str = "default",
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    """Export the dynamic report as PDF with active filters, summary totals, charts, and details."""
    try:
        report_data = generate_report(
            mode=mode,
            date_range=date_range,
            start_date=start_date,
            end_date=end_date,
            branch=branch,
            table=table,
            workspace_id=_workspace_id(actor) if actor is not None else workspace_id,
            tz_label=timezone,
        )
        pdf_bytes, filename = generate_pdf_report(report_data)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/reports/meta")
def read_reports_metadata(
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    """Retrieve metadata about report capabilities and historical tracking start date."""
    return {
        "modes": ["activity", "data_schema", "merge_conflict"],
        "date_ranges": ["weekly", "monthly", "custom"],
        "merge_outcome_tracking_started_at": get_tracking_start_date(
            _workspace_id(actor) if actor is not None else "default"
        ),
    }


class AssistantAskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    context_filters: dict[str, Any] | None = None
    workspace_id: str = "default"
    timezone: str = "UTC"


@router.post("/assistant/ask")
def post_assistant_ask(
    request: AssistantAskRequest,
    actor: AuthenticatedSession | None = Depends(verify_read_access),
):
    """Ask DataGit: Read-only RAG assistant for repository statistics, evidence, and explanations."""
    try:
        return ask_datagit(
            question=request.question,
            context_filters=request.context_filters,
            workspace_id=(
                _workspace_id(actor) if actor is not None else request.workspace_id
            ),
            tz_label=request.timezone,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/assistant/suggestions", dependencies=[Depends(verify_read_access)])
def read_assistant_suggestions():
    """Return categorized suggested questions for Ask DataGit."""
    return {"suggestions": get_suggested_questions()}
