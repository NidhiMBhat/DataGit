# DataGit User Guide & Feature Walkthrough

Welcome to **DataGit** — the version control system for PostgreSQL databases. DataGit brings Git-like versioning, content-addressed snapshots, branching, relationally aware 3-way merging, schema and row-level diffing, transactional time-travel rollback, analytics reports, and a read-only natural-language assistant to relational databases. Individual users and organizations can create database workspaces and assign collaborators viewer or editor access.

---

## Table of Contents

1. [Quick Start](#quick-start)
- [Accounts, Workspaces & Access](#accounts-workspaces--access)
2. [Interface Overview (Design System)](#interface-overview-design-system)
3. [Walkthrough: Exploring DataGit Features](#walkthrough-exploring-datagit-features)
   - [1. Timeline & Commit Lineage](#1-timeline--commit-lineage)
   - [2. Visual Database Schema Explorer](#2-visual-database-schema-explorer)
   - [3. Snapshot & Commit Creator](#3-snapshot--commit-creator)
   - [4. Branch Management & Switching](#4-branch-management--switching)
   - [5. Snapshot & Schema Diff Inspector](#5-snapshot--schema-diff-inspector)
   - [6. 3-Way Merging & Conflict Resolution](#6-3-way-merging--conflict-resolution)
   - [7. Storage & Performance Benchmark](#7-storage--performance-benchmark)
   - [8. Time-Travel & Rollback Station](#8-time-travel--rollback-station)
   - [9. Live Demo: Real-Time PostgreSQL Manipulation & Instant Detection](#9-live-demo-real-time-postgresql-manipulation--instant-detection)
   - [10. Settings, API Keys & Operational Safeguards](#10-settings-api-keys--operational-safeguards)
   - [11. Reports, Analytics & Ask DataGit](#11-reports-analytics--ask-datagit)
4. [Backend API Reference](#backend-api-reference)
5. [Troubleshooting & FAQ](#troubleshooting--faq)

---

## Quick Start

### 1. Prerequisites
- **Python 3.10+** (with virtualenv)
- **PostgreSQL 14+** running locally or reachable over your network
- **Node.js 18+** & npm

### 2. Install dependencies
From the repository root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm install --prefix frontend
```

If `.venv` already exists, skip the first command.

### 3. Configure persistent account storage
DataGit creates `backend/.datagit_auth.sqlite3` automatically for accounts, sessions, and workspace records. Set `DATAGIT_AUTH_DB_PATH` in `backend/.env` only if you want to place that file elsewhere, such as on a durable volume.

Configure `backend/.env` with the encryption key:
```dotenv
DATAGIT_ENCRYPTION_KEY=your-generated-fernet-key
```
Generate a Fernet key with:

```powershell
.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Keep the encryption key safe and stable; DataGit needs it to decrypt saved workspace database credentials. Back up the SQLite file and encryption key. Each project connection is entered by the user; `DB_*` settings are only needed for legacy/default-database workflows. SQLite storage is for a single backend host; multi-replica deployments need a shared control store.

### 4. Optional: seed demo data
From the repository root:

```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe .\backend\populate_demo_db.py
```

The demo seeder populates:
- **Tables**: `categories`, `customers`, `products`, `orders`, `order_items`, `user_sessions`, `telemetry_events`, `coupon_discounts`
- **Data Types**: `SERIAL`, `VARCHAR`, `TEXT`, `NUMERIC`, `JSONB`, `DATE`, `TIMESTAMPTZ`, `TEXT[]`, `CHECK` constraints, foreign keys
- **Extended Objects**: Sequences (`order_tracking_seq`), indexes, and summary views (`customer_spending_summary`)
- **Branches**: `main` (active, HEAD #7), `feature/discounts` (HEAD #4), `feature/analytics` (HEAD #5), `hotfix/pricing-adjustments` (HEAD #8)

### 5. Launch the application
From the repository root, open two PowerShell terminals:

```powershell
# Terminal 1 - backend
Set-Location backend
..\.venv\Scripts\python.exe -m uvicorn dagit.api.app:app --reload --host 127.0.0.1 --port 8000
```

```powershell
# Terminal 2 - frontend
Set-Location frontend
npm run dev
```

Open the frontend URL shown by Vite (usually **`http://localhost:5173`**). FastAPI's interactive docs are at **`http://127.0.0.1:8000/docs`**.

---

## Accounts, Workspaces & Access

The website opens at a sign-in and registration page. Choose **Sign in**, **Individual**, or **Create organization**:

- **Individual account:** creates a personal workspace and its first PostgreSQL project. You can add more database projects later.
- **Organization account:** creates the organization, its first workspace, and an owner/admin account. Editors and owners can create additional projects/workspaces.
- **Database connection:** enter the PostgreSQL credentials for each project. DataGit validates the connection before saving it, and encrypts the password with `DATAGIT_ENCRYPTION_KEY`.
- **Sign in and switch projects:** use your email and password. If you belong to multiple workspaces, select the active one from the workspace selector.
- **Invite collaborators:** an organization owner opens **Manage team**, enters an email and selects **Editor** or **Viewer**, then creates and copies the invite link. Links are single-use and expire after seven days. Share the link directly; email delivery is optional and requires SMTP configuration.
- **Accept an invite:** open the link. A new collaborator enters their name and creates a password of at least six characters; an existing DataGit user enters their existing password. If a link is expired or already used, ask the owner to generate a new one.

**Roles:** viewers can inspect history, schemas, diffs, reports, and Ask DataGit, but cannot change the database or version history. Editors can perform versioning and database-changing actions. Organization owners can also manage team access; collaborators do not see the team-management controls.

For shareable invitations, set `FRONTEND_URL` to the publicly reachable frontend address before creating links. The default `http://localhost:5173` works only on the inviter's computer.

---

## Interface Overview (Design System)

DataGit features an ultra-modern UI inspired by RonDesignLab / Sugar CRM:
- **Slim Left Icon Rail**: Fast navigation between features with a vertical capsule theme toggle at the bottom.
- **Account & Workspace Header**: Sign-in, registration, project selection, active role display, and owner-only organization team controls.
- **Top Navigation Bar**: Horizontal pill-segmented navigation (including Reports & Analytics), live connection indicator (`Online`), active branch badge (`🌿 main`), current HEAD badge (`HEAD #7`), and quick action buttons.
- **Large Floating Canvas Card**: 28px rounded corners, soft drop shadows, and clean card surfaces.
- **Light & Dark Themes**:
  - **Light Mode**: Crisp white panels (`#ffffff`) over cloud grey canvas (`#edf0f5`).
  - **Neutral Grey-Black Dark Mode**: Deep neutral zinc/black palette (`#09090b` canvas, `#161619` panels, `#1d1d21` cards, `#2e2e34` borders) with **strictly zero blue or navy tint**.

---

## Walkthrough: Exploring DataGit Features

### 1. Timeline & Commit Lineage
**Tab: `Timeline`**

The Timeline view displays the chronological DAG (Directed Acyclic Graph) of commits reachable from the current branch.
- **Commit Cards**: Each card displays the commit sequence number (e.g. `#7`), commit message, author name, timestamp, and active badges (`HEAD`, `🌿 branch`, `3-Way Merge`).
- **Parent Links**: Shows single-parent links (e.g. `🔗 Parent: #6`) or two-parent merge links (e.g. `🔗 Parents: #6, #4`).
- **SHA-256 Hash**: Click the hash pill (e.g. `#a82b01fc...`) to copy the snapshot's 256-bit cryptographic digest.
- **Action Buttons**:
  - `Compare with HEAD`: Instantly opens the Diff Inspector comparing that commit against HEAD.
  - `Diff vs Parent`: Diffs the commit directly against its immediate predecessor.
  - `Checkout (Detached)`: Restores PostgreSQL tables to that exact commit in detached HEAD mode.
  - `Branch from Here`: Navigates to Branches tab with that commit pre-selected.

---

### 2. Visual Database Schema Explorer
**Tab: `Schema`**

The Schema Explorer allows you to inspect the relational schema of any database version.
1. **Context Switcher**:
   - `Live Database`: Shows the real-time structure of your current PostgreSQL working workspace.
   - `Branch HEAD`: Shows the schema at the tip of any branch (`main`, `feature/discounts`, `feature/analytics`, `hotfix/pricing-adjustments`).
   - `Historic Commit`: Select any commit snapshot (#1 to #8) to time-travel inspect historical schemas.
2. **Schema Metrics Grid**:
   - Displays total table count, column count, foreign key count, total row count, and views/sequences.
3. **Table Cards Grid**:
   - Each card represents a table with its row count, column definitions, data types, nullable status, and `🔑 PK` badges.
   - Shows foreign key references at the bottom of the card (e.g. `category_id → categories(id)`).
   - Lists non-primary indexes (e.g. `idx_products_category_price`).
4. **Entity Relationships View**:
   - Switch to the **Entity Relationships** subtab to see visual relational arrows connecting tables via foreign keys.
5. **Views & Sequences View**:
   - Inspect SQL definitions of database views (`customer_spending_summary`) and sequence parameters (`order_tracking_seq`).

---

### 3. Snapshot & Commit Creator
**Tab: `Snapshot`**

Create a new version-controlled commit from the current state of PostgreSQL:
1. Make any change in PostgreSQL (via `psql` or your database GUI), such as inserting a record or creating a table.
2. In the **Snapshot** tab:
   - Enter a **Commit Message** (e.g. *"Add VIP loyalty tier to customers"*).
   - Authenticated sessions attribute the commit to the signed-in user; legacy/API-key integrations may supply an author name.
   - Optionally choose a custom parent commit.
3. Click **Record Snapshot & Create Commit**.
4. DataGit atomically captures all `public` tables, constraints, rows, indexes, triggers, privileges, views, and sequences into a content-addressed snapshot file.

---

### 4. Branch Management & Switching
**Tab: `Branches`**

Manage multiple parallel lines of database development:
1. **View Branches**: View all branches with their current HEAD commit IDs, created timestamps, and the active working branch indicator.
2. **Switch Branches**: Click **Switch to Branch** on any branch (e.g. `feature/discounts`). DataGit transactionally updates the PostgreSQL database to match that branch's HEAD commit.
3. **Create Branch**:
   - Enter a new branch name (e.g. `feature/loyalty-rewards`).
   - Select the starting commit (defaults to current HEAD).
   - Click **Create Branch**.

---

### 5. Snapshot & Schema Diff Inspector
**Tab: `Diff`**

Compare schema modifications and row content deltas between any two commits:
1. **Quick Presets**: Click any preset pill at the top for instant comparisons:
   - `🔀 Pre-Merge vs 3-Way Merge (#6 → #7)`: See the additions introduced by the 3-way merge.
   - `🚀 Initial Schema vs Full DB (#1 → #7)`: See the full evolution from empty tables to seeded database.
   - `📦 Catalog vs Orders & Views (#2 → #3)`: Inspect order creation, indexes, and summary view.
   - `🌿 Main vs Feature/Discounts (#3 → #4)`: Inspect coupon discount tables and customer updates.
   - `🔥 Main vs Hotfix Pricing (#7 → #8)`: Inspect altered columns (`discount_eligible`, `phone_number`) and price changes.
2. **Summary Pills Bar**:
   - Live metrics indicating tables added, tables dropped, tables altered, rows inserted, rows deleted, and rows updated.
3. **Diff Views**:
   - **Schema & Metadata Diff**: Displays added tables (+CREATED), dropped tables (-DROPPED), and column additions/alterations.
   - **Row-Level Content Diff**: Grouped by table, showing green `+` inserted rows, red `-` deleted rows, and amber `~` updated rows with exact before & after values for modified columns.
   - **Raw JSON**: Full machine-readable diff payload.

---

### 6. 3-Way Merging & Conflict Resolution
**Tab: `Merge`**

Combine independent branches with automated common-ancestor resolution:
1. **Execute a Clean Merge**:
   - Select the source branch or commit to merge into your active branch.
   - Enter an author and optional merge message.
   - Click **Execute 3-Way Merge**.
   - If changes are disjoint, DataGit combines table, column, constraint, and row changes and creates a **two-parent commit**.
2. **Conflict Detection & Safeguards**:
   - If two branches modify the same row with conflicting column values or violate foreign keys, DataGit refuses the merge with **HTTP 409 Conflict**.
   - The UI presents a detailed conflict breakdown highlighting the colliding table, row keys, and conflicting columns.
   - The API also supports a read-only preview (`"is_preview": true`) that analyzes the merge without applying changes or creating a commit. The Merge tab's **Execute 3-Way Merge** action performs the actual merge.

---

### 7. Storage & Performance Benchmark
**Tab: `Benchmark`**

Evaluate and compare database version storage strategies in PostgreSQL:
1. **Workload Modes**:
   - **Synthetic Workload**: Generate configurable multi-table workloads (e.g. 3 tables, 50 rows, 8 snapshots, 15% change ratio).
   - **Existing Commits**: Benchmark actual commits from your repository history (e.g. `1, 2, 3, 4, 6, 7`).
2. **Iterations**: Run 1 to 10 iterations to average out timing noise.
3. **Evaluated Strategies**:
   - **Full JSONB Snapshot**: Full document per commit. Instant reconstruction, higher disk storage.
   - **Delta Persistence**: Base snapshot + forward diff chains. Minimal byte payload, CPU reconstruction cost.
   - **Shared Table Storage**: Table-level deduplication across snapshots.
4. **Benchmark Results**:
   - **Recommendation Card**: Automatically suggests the optimal storage strategy based on space savings and TOAST overhead.
   - **Relation Overhead**: Measures true on-disk footprint using `pg_total_relation_size` (heap + TOAST + index pages).
   - **Performance Table**: Compares write time, read time, and reconstruction latency in milliseconds.
   - **100% SHA-256 Integrity Verification**: Confirms that reconstructed snapshots match the original hashes.

---

### 8. Time-Travel & Rollback Station
**Tab: `Rollback`**

Revert the PostgreSQL database safely to any point in history:
1. Select **Previous Commit (HEAD~1)** or specify a **Target Historic Commit**.
2. Check **Allow Dirty Workspace** if you wish to override uncommitted change safeguards.
3. Click **Execute Safe Rollback**.
4. DataGit transactionally replaces all public database objects with the target snapshot and records a new rollback commit for full auditability.

---

### 9. Live Demo: Real-Time PostgreSQL Manipulation & Instant Detection
**Header Button: `⚡ Live Demo` & Floating Live Banner**

During presentations, you can demonstrate DataGit detecting, diffing, and recording live PostgreSQL changes in real-time using either the in-app interactive playground or the CLI script:

#### Method A: Using the In-App Live Demo Playground
1. Click the **`⚡ Live Demo`** button in the top navigation bar.
2. Select any pre-configured e-commerce scenario:
   - **Flash Sale (Price Drop)**: Slashes electronics prices by 25% and updates product tags.
   - **Customer Order & VIP Upgrade**: Inserts order `ORD-99001` ($948.99), deducts product stock, and upgrades customer Alice Chen to *Platinum* tier.
   - **Product Launch & Schema Migration**: Executes `ALTER TABLE products ADD COLUMN warranty_months INT DEFAULT 12`, inserts a *Smart Wearables* category, and creates *Vision Pro AR Glasses*.
   - **Custom SQL**: Type and execute any arbitrary SQL query on `datagit_db`.
3. Notice the immediate reaction across the interface:
   - **Workspace Status Pill**: Changes from `Clean` to amber `● Dirty DB`.
   - **Floating Live Banner**: Appears at the top with badges indicating exact tables and rows changed (e.g., `⚡ Uncommitted Changes Detected (1 Table, 3 Rows Changed)`).
   - **Inspect Live Diff**: Click **Inspect in Diff** to jump directly to the Diff tab with the `⚡ Uncommitted Changes vs HEAD` view active, displaying exact before/after row and schema changes.
   - **1-Click Commit**: Click **Commit Now** to open the Snapshot creator with the scenario's suggested commit message pre-filled.
4. Click **Reset to Clean HEAD** at any time to return the PostgreSQL database back to the exact HEAD state.

#### Method B: Using External SQL / CLI Script
You can also run external commands from your terminal or `psql` while keeping the DataGit UI open:
```bash
# Run pre-packaged scenarios via CLI
npm run demo:live flash_sale
npm run demo:live new_order
npm run demo:live product_launch

# Or directly in psql:
psql -d datagit_db -c "UPDATE products SET price = 19.99 WHERE id = 1;"

# Reset database to HEAD snapshot
npm run demo:live reset
```
The DataGit web UI automatically polls workspace status every 4 seconds and displays the changes live!

---

### 10. Settings, API Keys & Operational Safeguards
**Settings Modal (Gear Icon or Avatar)**

Configure authentication and operational protection:
- **Default Author Profile**: Supplies a display name for legacy/API-key workflows; authenticated actions are attributed to the signed-in user.
- **Admin Write API Key**: Sent in requests as `X-API-Key` or `Authorization: Bearer <key>` when write protection is active.
- **Read-Only API Key**: Grants read access while preventing mutations.
- **Default Allow Dirty**: When unchecked, protects against accidentally overwriting uncommitted working data.

---

### 11. Reports, Analytics & Ask DataGit
**Tab: `Reports & Analytics`**

Use the reports dashboard to explore version history without modifying the database:

1. Choose a report mode:
   - **Activity**: commit volume, contributors, and commit details.
   - **Data & Schema**: row inserts, updates, deletes, and schema operations, with an optional table filter.
   - **Merge & Conflicts**: recorded merge successes, conflicts, and rejections.
2. Select the last 7 days, last 30 days, or a custom date range. Optionally filter by branch; report dates use your local timezone.
3. Use **Refresh**, **Export CSV**, or **Export PDF** to update or download the report.

**Ask DataGit** is a read-only assistant on the same tab. Ask for exact statistics, relevant commits, or an explanation of changes. It uses commit history and snapshot diffs as evidence, applies the current report scope when possible, and lets you open cited commits in the Diff Inspector. Suggested questions are available in the panel.

Merge outcome tracking starts when its metadata is initialized. Earlier successful merge commits can be reconstructed from history, but older rejected attempts cannot be recovered if they were not recorded at the time.

---

## Backend API Reference

Authentication, workspace, versioning, reporting, and assistant endpoints are available under `/api`. Browser sessions use an HTTP-only cookie; API clients may use configured API keys.

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/auth/register` | Register an individual or organization account and create its first workspace |
| `POST` | `/api/auth/login` | Sign in and start a session |
| `POST` | `/api/auth/logout` | Revoke the current session |
| `GET` | `/api/auth/me` or `/api/auth/session` | Read the signed-in user and assigned workspaces |
| `POST` | `/api/auth/select-workspace?workspace_id={id}` | Select an assigned active workspace |
| `GET` / `POST` | `/api/workspaces` | List accessible workspaces or create an organization project |
| `POST` | `/api/workspaces/{workspace_id}/db-config` | Validate and configure the workspace PostgreSQL connection |
| `POST` | `/api/workspaces/{workspace_id}/invitations` | Create an editor/viewer invite link (organization owner only) |
| `GET` | `/api/workspaces/{workspace_id}/members` | List workspace collaborators |
| `PUT` | `/api/workspaces/{workspace_id}/members/{user_id}` | Change a collaborator's role (organization owner only) |
| `GET` | `/api/invites/{token}` | View invitation details |
| `POST` | `/api/invites/accept` | Accept an invite and join its workspace |
| `GET` | `/api/workspace/status` | Detect uncommitted database changes vs current HEAD snapshot |
| `GET` | `/api/demo/scenarios` | List built-in demo scenarios and their SQL scripts |
| `POST` | `/api/demo/simulate` | Execute a demo scenario or arbitrary SQL against PostgreSQL |
| `GET` | `/api/schema` | Inspect live or historical database schema (`?commit_id=X` or `?branch=Y`) |
| `GET` | `/api/history` | List reachable commits (`?branch=X&limit=N`) |
| `GET` | `/api/commits/{commit_id}` | Retrieve specific commit metadata and parent links |
| `POST` | `/api/commits` | Create a snapshot commit (`{ message, author, parent_commit_id }`) |
| `GET` | `/api/branches` | List all branches and active HEADs |
| `POST` | `/api/branches` | Create a new branch (`{ name, from_commit_id }`) |
| `POST` | `/api/checkout/commits/{commit_id}` | Checkout commit in detached HEAD mode (`?allow_dirty=true`) |
| `POST` | `/api/checkout/branches/{name}` | Switch to branch and restore database (`?allow_dirty=true`) |
| `GET` | `/api/diff/{from_id}/{to_id}` | Compute schema and row changes between two commits |
| `POST` | `/api/merge` | Merge a source branch or commit; `"is_preview": true` analyzes without applying |
| `POST` | `/api/storage/benchmark` | Run storage benchmark on commits or synthetic workload |
| `POST` | `/api/rollback` | Rollback to target commit (`{ commit_id, author, allow_dirty }`) |
| `GET` | `/api/reports` | Build an activity, data/schema, or merge/conflict report |
| `GET` | `/api/reports/export/csv` or `/api/reports/export/pdf` | Download the filtered report |
| `POST` | `/api/assistant/ask` | Ask a read-only natural-language question about commit history |
| `GET` | `/api/assistant/suggestions` | Get suggested Ask DataGit questions |

Viewers can call read-only endpoints, while editor/owner sessions are required for writes. A preview merge is read-only and can be requested by a viewer.

---

## Troubleshooting & FAQ

#### Q: The Diff tab shows 0 tables changed and 0 rows changed.
- **Cause**: Both From and To were set to the same commit ID, or the inputs were empty.
- **Fix**: Use the **Quick Presets** at the top of the Diff tab (e.g. `#6 → #7` or `#1 → #7`), or select two different commit IDs from the dropdowns.

#### Q: How do I switch between Light and Dark mode?
- Click the vertical pill switcher at the bottom-left of the icon rail. The top icon is **Sun (Light mode)**, and the bottom icon is **Moon (Dark mode)**.

#### Q: Why is my dark mode pure grey/black instead of navy blue?
- By design, DataGit uses a neutral grey-black zinc palette (`#09090b` / `#161619` / `#1d1d21`) with zero blue or slate cast for improved visual contrast and eye comfort during long database sessions.

#### Q: How do I re-seed or reset the demo database?
- From the repository root in PowerShell, run `$env:PYTHONPATH = "backend"` and then `.\.venv\Scripts\python.exe .\backend\populate_demo_db.py`. This recreates the sample tables, branches, and commits cleanly.

#### Q: Why does an invitation open a `localhost` address for my teammate?
- `localhost` points to the computer opening the link. Set `FRONTEND_URL` to your publicly reachable frontend address before creating the invite, then create a fresh link and share that URL. Invite links are single-use and expire after seven days.

#### Q: Why can a viewer open reports but not create commits or merge?
- That is expected: viewers have read-only access. Ask the organization owner to change the collaborator's role to **Editor** in **Manage team**.

#### Q: Why does a report fail to export as PDF?
- Ensure the Python dependencies are installed from the repository's `requirements.txt`; PDF export uses the `reportlab` package.
