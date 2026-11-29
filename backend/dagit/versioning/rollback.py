from dagit.api.security import DirtyWorkspaceError, is_dirty_protection_enabled
from dagit.db.connection import get_workspace_db_cursor
from dagit.versioning.commit import record_commit_in_cursor
from dagit.versioning.metadata import init_metadata_tables
from dagit.versioning.restore import restore_snapshot_in_cursor
from dagit.versioning.snapshot import compute_snapshot_hash, generate_database_snapshot
from dagit.versioning.storage import load_snapshot_from_storage


def rollback(
    commit_id: int | None = None,
    author: str = "DataGit",
    allow_dirty: bool = False,
    require_clean: bool = False,
    workspace_id: str | None = None,
    actor_id: str | None = None,
) -> int:
    """Restore a target state and record the rollback as a new commit."""
    init_metadata_tables(workspace_id=workspace_id)
    with get_workspace_db_cursor(workspace_id, commit=True) as cursor:
        cursor.execute("""
            SELECT w.active_branch, w.detached_commit, b.head_commit
            FROM datagit_workspace w
            LEFT JOIN datagit_branches b ON b.name = w.active_branch
            WHERE w.singleton = TRUE
            FOR UPDATE OF w;
        """)
        workspace = cursor.fetchone()
        active_branch = workspace["active_branch"]
        current_head = (
            workspace["head_commit"]
            if active_branch is not None
            else workspace["detached_commit"]
        )

        if not allow_dirty and (require_clean or is_dirty_protection_enabled()) and current_head is not None:
            cursor.execute(
                "SELECT state_id FROM datagit_commits WHERE commit_id = %s;",
                (current_head,),
            )
            head_row = cursor.fetchone()
            if head_row is not None:
                head_snapshot = load_snapshot_from_storage(head_row["state_id"])
                current_snapshot = generate_database_snapshot(cursor=cursor)
                if compute_snapshot_hash(current_snapshot) != compute_snapshot_hash(head_snapshot):
                    raise DirtyWorkspaceError(
                        "Working database has uncommitted changes; commit or pass allow_dirty=True"
                    )

        if commit_id is None:
            if current_head is None:
                raise ValueError("There is no current commit to roll back")
            cursor.execute(
                "SELECT parent_commit FROM datagit_commits WHERE commit_id = %s;",
                (current_head,),
            )
            commit_id = cursor.fetchone()["parent_commit"]
            if commit_id is None:
                raise ValueError("The current commit has no parent to roll back to")

        cursor.execute(
            "SELECT state_id FROM datagit_commits WHERE commit_id = %s;",
            (commit_id,),
        )
        target = cursor.fetchone()
        if target is None:
            raise ValueError(f"Unknown commit ID: {commit_id}")

        snapshot = load_snapshot_from_storage(target["state_id"])
        restore_snapshot_in_cursor(cursor, snapshot)
        rollback_commit_id = record_commit_in_cursor(
            cursor,
            snapshot,
            f"Rollback to commit {commit_id}",
            author,
            parent_commit_id=current_head,
            actor_id=actor_id,
            workspace_id=workspace_id,
        )
    return rollback_commit_id
