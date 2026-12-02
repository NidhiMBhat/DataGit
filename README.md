# DataGit: PostgreSQL Version Control

DataGit is a PostgreSQL version-control backend. It records content-addressed snapshots and commit history, compares snapshots, and can navigate, restore, and merge database versions.

## Requirements and setup

- Python 3.10+
- PostgreSQL 14+
- Node.js 18+ and npm (for frontend development & building)

From the repository root:

```powershell
python -m pip install -r requirements.txt
python -m pip install -e .\backend
npm install --prefix frontend
```

Create `backend/.env` with a Fernet key:

```dotenv
DATAGIT_ENCRYPTION_KEY=generate-a-unique-fernet-key
```

Account, session, and workspace records are stored in a persistent SQLite file at `backend/.datagit_auth.sqlite3`; set `DATAGIT_AUTH_DB_PATH` to choose another path (for example, a durable volume). PostgreSQL credentials are entered for each project in the UI, so a PostgreSQL control database is not required for registration. Project database passwords are encrypted with `DATAGIT_ENCRYPTION_KEY`; back up both the SQLite file and this key. `DB_*` settings remain available for legacy/default-database workflows but are not needed when each project has its own connection.

Generate the key after installing requirements:

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

## Authentication and operational safeguards

DataGit supports individual and organization accounts. Each registration creates a personal or organization workspace; users can add multiple database projects, each with its own PostgreSQL connection. Account passwords are stored as salted PBKDF2 hashes. Only organization owners can manage collaborators and invite employees as editors or viewers. Invitation links are single-use and expire after seven days. Configure SMTP to send invitations by email; without SMTP, the API returns a link to share manually.

Session tokens are random, stored only as hashes in SQLite, and sent in a 12-hour HTTP-only cookie. Account records persist until removed; users sign in later with the same email and password. Project database credentials are encrypted with `DATAGIT_ENCRYPTION_KEY`; back up this key securely because DataGit cannot decrypt stored credentials without it. The project form defaults to PostgreSQL's `prefer` SSL mode for local development; set project SSL mode to `require` or `verify-full` in production. Provide site TLS and set `DATAGIT_COOKIE_SECURE=true` when TLS terminates at a reverse proxy. SQLite is intended for a single backend host; use a shared control store for multi-replica deployments.

| Variable | Purpose |
|---|---|
| `DATAGIT_AUTH_DB_PATH` | Optional path for the persistent SQLite account/workspace database; defaults to `backend/.datagit_auth.sqlite3` |
| `DATAGIT_ENCRYPTION_KEY` | Required to create projects; Fernet key used to encrypt saved target database credentials |
| `DATAGIT_REQUIRE_AUTH` | Authentication is required by default; set to `false` only for isolated legacy/local development |
| `DATAGIT_API_KEY` | Optional legacy admin API key for non-browser integrations |
| `DATAGIT_READ_API_KEY` | Optional legacy read-only API key; rejected on mutating endpoints |
| `DATAGIT_COOKIE_SECURE` | Set to `true` when the public site uses HTTPS, including TLS termination at a reverse proxy |
| `DATAGIT_CORS_ORIGINS` | Comma-separated allowed browser origins; defaults to localhost Vite development origins |
| `FRONTEND_URL` | Publicly reachable frontend base URL used for invitation links; defaults to `http://localhost:5173` for local development |
| `SMTP_HOST`, `SMTP_USER`, `SMTP_PASS` | Configure authenticated STARTTLS email delivery for workspace invitations; `SMTP_PORT` defaults to `587`, and `SMTP_FROM` defaults to `SMTP_USER` |
| `DATAGIT_READ_ONLY` | Set to `true` to block all mutating API operations |
| `DATAGIT_PROTECT_UNCOMMITTED` | Set to `true` to refuse `checkout` and `rollback` with `409` when uncommitted changes exist unless `allow_dirty=true` is passed |

Viewer sessions can read and analyze their assigned projects. Only editor sessions can create commits, branches, merges, checkouts, rollbacks, or execute database-changing demos. API-key compatibility is intended for trusted integrations; do not expose admin API keys to browsers.

## Backend API

Start the API from the repository root:

```powershell
$env:PYTHONPATH = "backend"
python -m uvicorn dagit.api.app:app --reload
```

FastAPI's interactive API documentation is available at `http://127.0.0.1:8000/docs`.

The complete **DataGit Web UI Dashboard** is served automatically at the root address `http://127.0.0.1:8000/`.

## Full Stack Architecture & Frontend (React + Vite)

DataGit features a full stack architecture combining a FastAPI PostgreSQL engine with a modern **React 19 + TypeScript + Vite** frontend.

### Development workflow

1. **Start the backend API:**
   ```powershell
   $env:PYTHONPATH = "backend"
   python -m uvicorn dagit.api.app:app --reload
   ```
   FastAPI runs on `http://127.0.0.1:8000`.

2. **Seed test database with rich schema, commits, and branches:**
   ```powershell
   python backend/populate_demo_db.py
   # or
   npm run seed
   ```
   Populates `datagit_db` with e-commerce tables (`categories`, `customers`, `products`, `orders`, `order_items`, `user_sessions`, `telemetry_events`, `coupon_discounts`), constraints, sequences, views, indexes, multiple commits, and feature branches (`feature/analytics`, `feature/discounts`, `hotfix/pricing-adjustments`, and a 3-way merge on `main`).

3. **Start the Vite dev server with hot reload:**
   ```powershell
   npm run dev
   ```
   Vite runs on `http://localhost:5173` with automatic reverse proxying of `/api` requests directly to `http://127.0.0.1:8000`.

4. **Production build:**
   ```powershell
   npm run build
   ```
   Compiles the React application into `frontend/dist`. When running `uvicorn dagit.api.app:app`, FastAPI automatically serves this optimized production bundle directly at `http://127.0.0.1:8000/`.

### Dashboard capabilities

- **History & Timeline:** interactive DAG visualization showing chronological commits, author, timestamp, parent lineage, SHA-256 hash copying, and quick-action buttons (compare against HEAD/parent, checkout commit in detached HEAD mode, branch from here, and rollback).
- **Visual Database Schema Explorer:** inspect tables, column types, primary keys, foreign keys, constraints, non-constraint indexes, row counts, entity relationships, views, and sequences across the live workspace, any branch HEAD, or any historical commit snapshot.
- **Snapshot & Commit Creator:** capture PostgreSQL `public` base tables, relational constraints, rows, indexes, user triggers, privileges, views, and standalone sequences into a content-addressed snapshot.
- **Branch Management:** view all branches and their active HEAD commits, switch branches with transactional restoration, and create new branches from active HEAD or a specific commit.
- **Diff Inspector:** inspect schema changes (added, dropped, altered tables/columns/constraints and extended objects) and row changes (inserted, deleted, updated with column-level before/after diffs) between any two commits, complete with 1-click comparison presets.
- **3-Way Merge & Conflict Resolution:** merge a source branch or commit into the active branch with automatic ancestor resolution; displays conflict reports (HTTP `409`) detailing colliding rows, schema incompatibilities, and relational constraints when merges cannot be cleanly combined.
- **Storage & Performance Benchmark Dashboard:** run multi-iteration benchmarks comparing JSONB Full Snapshots, Delta persistence chains, and Shared Tables against existing commits or configurable synthetic workloads; visualizes payload sizes, relation/TOAST overheads (`pg_total_relation_size`), write/read/reconstruction timings, SHA-256 integrity verification, and storage recommendations.
- **Time-Travel & Rollback Station:** atomically revert the live PostgreSQL database to any historical snapshot state with transactional safety guarantees and uncommitted workspace safeguards (`allow_dirty`).
- **Auth & Operational Safeguards Modal:** configure `X-API-Key` or Bearer tokens, view read-only mode warnings, and manage default workspace protection settings directly in the UI.
- **Live Demo Playground & Instant Change Detection:** simulate live PostgreSQL manipulations (Flash Sales, Customer Orders, Schema Migrations, or custom SQL) via the UI or `npm run demo:live`; the interface automatically detects uncommitted changes, alerts with floating live banners, inspects uncommitted diffs vs HEAD, and pre-fills commit snapshots.
- **Light & Neutral Grey-Black Dark Modes:** sleek UI inspired by RonDesignLab / Sugar CRM with slim icon rail, horizontal pill navigation, and strict neutral grey-black dark mode (no blue/navy tint).

> 📖 **Looking for a step-by-step walkthrough of all features?** Check out [USERGUIDE.md](file:///Users/shash/Downloads/DBMS/DataGit/USERGUIDE.md)!

The API is mounted at `/api`:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/auth/register` | Register an individual or organization account |
| `POST` | `/api/auth/organizations` | Register an organization administrator and initialize its first project |
| `POST` | `/api/auth/login` | Sign in and create a browser session |
| `GET` | `/api/auth/session` | Get current user, role, and assigned projects |
| `GET` | `/api/auth/me` | Alias for current session details |
| `POST` | `/api/auth/logout` | Revoke the current session |
| `POST` | `/api/auth/select-workspace` | Select an assigned project |
| `POST` | `/api/auth/invitations/accept` | Accept an invitation while signed in |
| `POST` | `/api/workspaces/{workspace_id}/db-config` | Validate and configure a workspace database or use legacy `DB_*` settings |
| `POST` | `/api/workspaces/{workspace_id}/invites` | Create an editor/viewer invite (organization owner only) |
| `GET` | `/api/invites/{token}` | View invitation details |
| `POST` | `/api/invites/accept` | Accept an invite and register or sign in the invitee |
| `POST` | `/api/workspaces` | Create a project (organization administrator only) |
| `POST` | `/api/workspaces/{workspace_id}/invitations` | Create a single-use viewer/editor invitation (organization owner only) |
| `GET` | `/api/workspaces/{workspace_id}/members` | List collaborators (organization administrator only) |
| `PUT` | `/api/workspaces/{workspace_id}/members/{user_id}` | Change a collaborator's project role |
| `GET` | `/api/schema` | Inspect database schema for live database, a branch HEAD, or a specific commit (`?commit_id=X` or `?branch=Y`) |
| `POST` | `/api/commits` | Snapshot the current database and create a commit |
| `GET` | `/api/commits/{commit_id}` | Retrieve commit metadata |
| `GET` | `/api/history` | Read all commits reachable from HEAD; accepts optional `branch` and `limit` |
| `GET` | `/api/branches` | List branch names, heads, and the active branch |
| `POST` | `/api/branches` | Create a branch from the active head or a selected commit |
| `POST` | `/api/checkout/commits/{commit_id}` | Restore a commit and enter detached-HEAD mode; accepts optional `allow_dirty` query flag |
| `POST` | `/api/checkout/branches/{name}` | Restore and switch to a branch; accepts optional `allow_dirty` query flag |
| `POST` | `/api/rollback` | Restore a target (or previous) commit and record a new rollback commit |
| `GET` | `/api/diff/{from_commit_id}/{to_commit_id}` | Compare row and schema changes with structured summary |
| `POST` | `/api/merge` | Merge exactly one source commit or branch into the active branch |
| `POST` | `/api/storage/benchmark` | Compare JSONB snapshot, delta, and shared-table storage for `commit_ids` or a `synthetic_workload` across 1-20 `iterations` |

Example request bodies:

```json
{"message": "Add customer", "author": "Nidhi"}
```

```json
{"name": "feature/customer"}
```

```json
{"source_branch": "feature/customer", "author": "Nidhi"}
```

```json
{"commit_ids": [1, 2, 3], "iterations": 3}
```

```json
{
  "iterations": 3,
  "synthetic_workload": {
    "table_count": 3,
    "rows_per_table": 50,
    "snapshot_count": 10,
    "change_ratio": 0.1
  }
}
```

Merge conflicts and dirty-workspace rejections are returned with HTTP `409`.

## Snapshot, checkout, and merge behavior

Snapshots cover objects in PostgreSQL's `public` schema, excluding DataGit's own metadata tables. They record base tables (columns, primary/foreign/unique/check constraints, rows, non-constraint indexes, user triggers, and table privileges), views, and standalone sequences (including `last_value` and `is_called` state). SHA-256 hashes identify snapshot contents; JSON snapshot objects are stored under `backend/.datagit_storage/`.

Checkout and rollback use **exact restoration**: all application views, standalone sequences, and base tables in `public` are replaced by the selected snapshot, including dropping objects absent from that snapshot. DataGit metadata tables are preserved. PostgreSQL applies restoration in a transaction, so a failed restore is rolled back. Use a disposable database or back up important data before checking out or rolling back.

Merges use a common ancestor, combine non-overlapping row, schema, index, trigger, privilege, view, and sequence changes, and reject incompatible edits, missing foreign-key dependencies, and primary/unique-key conflicts. The merged state and two-parent commit are applied in one database transaction. A merge is refused if the working database differs from the active branch head.

This is not a full cluster-level backup/restore tool: database roles, extensions, and trigger function bodies are assumed to exist in the target database. A dependent object that prevents replacement causes the transaction to fail rather than being silently dropped.

## Tests

Run the backend tests from the repository root:

```powershell
$env:PYTHONPATH = "backend"
python -m pytest backend\tests -v
```

Diff, merge, delta-reconstruction, and API security/route tests run locally without a live database. The versioning, restoration, storage-benchmark, and end-to-end integration workflow tests require the configured PostgreSQL database.

## Storage evaluation

Normal commits currently store full JSON snapshots as content-addressed local files. The benchmark endpoint and `storage_benchmark` module compare full snapshots, deltas (a base snapshot plus subsequent diffs with full chain reconstruction), and shared table payloads using temporary PostgreSQL JSONB tables. They report `payload_bytes` (`pg_column_size`), `total_relation_bytes` (`pg_total_relation_size` including heap, TOAST, and index overhead), multi-iteration write/read/reconstruction timings, SHA-256 reconstruction verification, compression ratios, and a strategy recommendation; temporary tables are rolled back and do not persist.

## What's done so far

- **Full Stack React + Vite Application:** modern, type-safe React 19 + TypeScript frontend built with Vite, modular custom components, tabbed views, interactive commit DAG timeline, deep visual diff inspector, 3-way merge conflict reporter, real-time storage benchmark visualizations, transactional rollback station, and persistent auth/safeguards management; seamlessly integrated with FastAPI via reverse proxy in development and optimized static asset serving in production.
- **Visual Database Schema Explorer:** dedicated interactive schema viewer rendering PostgreSQL tables, column types, primary keys, foreign keys, constraints, non-constraint indexes, row counts, entity relationships, views, and sequences across live workspace, branch HEADs, or any historical commit snapshot.
- **RonDesignLab / Sugar CRM Design System:** sleek layout featuring a slim left icon rail with vertical sun/moon capsule theme switch, horizontal pill navigation, live connection indicators, status badges, floating 28px radius canvas card, and **both Light Mode and a Neutral Grey-Black Dark Mode** (strictly avoiding blue/navy tones).
- **Comprehensive User Guide:** hands-on, step-by-step walkthrough covering all features in [USERGUIDE.md](file:///Users/shash/Downloads/DBMS/DataGit/USERGUIDE.md).
- **Rich Seed Data & Diffs:** automated multi-branch e-commerce database seeder (`npm run seed`) creating 8 commits across 4 branches (`main`, `feature/analytics`, `feature/discounts`, `hotfix/pricing-adjustments`) with real schema modifications, column additions, row insertions, updates, and deletions, and 1-click comparison presets in the Diff Inspector.
- **Snapshots and commits:** capture `public` tables, supported constraints, rows, non-constraint indexes, user triggers, table privileges, views, and standalone sequences; hash snapshots with SHA-256 and store them as local JSON files.
- **Row and schema diffs:** compare snapshots and report inserts, updates, deletes, table/column/constraint changes, table metadata (indexes, triggers, privileges), views, and sequences.
- **History and branches:** retrieve commit history, create branches, and track active branch heads and merge parents.
- **Checkout and rollback:** restore a selected snapshot transactionally, with exact object replacement while preserving DataGit metadata and optional uncommitted-change protection.
- **Conflict-aware merges:** merge non-overlapping changes across tables, rows, views, sequences, indexes, triggers, and privileges, and report conflicts; successful merges create two-parent commits.
- **Storage evaluation:** support multi-iteration PostgreSQL JSONB benchmarks, relation/index overhead (`pg_total_relation_size`), synthetic workload generation, deterministic delta and shared-table reconstruction with SHA-256 verification, and storage strategy recommendations.
- **API security and safeguards:** add `X-API-Key` / Bearer read vs. write authentication, read-only mode (`DATAGIT_READ_ONLY`), and dirty-workspace protection (`DATAGIT_PROTECT_UNCOMMITTED` / `allow_dirty`).
- **Organization authentication and project access:** organization registration, secure password/session handling, separately configured PostgreSQL projects with encrypted credentials, invitation-based employee onboarding, editor/viewer membership checks, and authenticated commit actor attribution.
- **Project/collaborator onboarding UI:** entry screen for organization registration and sign-in; project creation, project selection, invite-link generation, and collaborator role management are available without changing the existing dashboard tabs.
- **Tests:** unit, API security, frontend root/asset serving, CORS preflight, PostgreSQL restoration, storage-benchmark, and end-to-end PostgreSQL integration workflow coverage across branching, checkout, detached HEAD, rollback, merges, conflicts, and transaction rollbacks.

## What's pending

- **Account recovery and verification:** password reset and email verification are not implemented. Email invitation delivery works when SMTP is configured.
- **Automated auth tests:** add focused tests for organization/project setup, invitations, session expiry/revocation, workspace isolation, editor/viewer access, and actor attribution; validate against PostgreSQL as well as mocked/unit-level cases.
- **Deployment hardening:** configure TLS, secure cookies, a stable secrets manager for the Fernet key, database network restrictions, and production CORS origins before exposing the service publicly.
- **Storage backend migration (optional):** adopt delta or shared-table persistence for normal commits if benchmark findings for target production workloads justify moving beyond content-addressed full JSON files.
