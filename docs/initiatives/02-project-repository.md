**Level:** Initiative · **Status:** Designed

**Purpose:** A growing library of correct, versioned projects in any stack, with their bugs in a separate folder. `cerberus sync` fetches them from one git address, builds local Docker images, and registers each version in the database.

**Out of scope:** issues and patches (#3), patch apply and trace removal (#4), grading (#6), tutor tools and docs/RAG (#5).

See also: [0001 — Deployment modes](../decisions/0001-deployment-modes.md).

## Project contract

The repo has two folders. Only `projects/<name>/` goes into the image. `issues/` shows the answers. The repo is public, so a learner can read them there. In Cerberus, no image, container, or learner screen gets `issues/` before submit.

For an exam, the teacher makes a private repo with the same layout and runs the Cerberus server. `CERBERUS_CONTENT_URL` names that repo. Learners never get the token.

```
issues/<name>/<bug>/
├── issue.yaml              # title, report, category, difficulty, hints, expected failures
└── bug.patch               # the diff that adds the bug
```

```
projects/<name>/
├── Dockerfile              # full environment, project-owned (no shared base)
├── .vscode/tasks.json      # required labels: run-project, run-tests
├── project.yaml            # platform metadata (editable allow-list etc.)
├── README.md               # what the app is, how to run
└── …any structure (source, tests, seed data)…
```

- Seed data is the project creator's responsibility.
- Tests are visible to the user and read-only.
- `run-tests` writes JUnit XML. The platform calls only `run-project` and `run-tests`.
- **Servers bind to `0.0.0.0`**, not `127.0.0.1`. The preview proxy reaches the container over the network.
- **Frontends call backends by a relative path** (`/api/...`) through the dev-server proxy (for example Vite `server.proxy`). Never `http://localhost:<port>`: in the browser, `localhost` is the user's machine, not the container.
- `project.yaml` `preview_port` (optional) names the main app port. The preview opens it automatically. An app that opens a port must have it. Without it, `run-project` must finish without an error (a command line app, or `true` for a library).
- Patterns (`editable`, `readonly_extra`, `test_report`, `grading_tests`) use the `.gitignore` rules, without `!` exceptions.
- `name` is the folder name and is permanent: lowercase letters, digits, and hyphens.
- `project.yaml` `grading_tests` (optional) lists held-out tests. The dev box does not have them; only grading runs them (#6).

---

## Epic 2.1 — Content repo

| Story | Description | Done when |
|---|---|---|
| 2.1.1 Create `cerberus-content` | Public repo, with the bugs: the goal is to learn, so a learner may read the answers there. Same safety rules: protected main, linked-issue check (also accepts `Closes gru13/Cerberus#n`), hooks, CODEOWNERS, PR template | Push to main is rejected; PR without issue fails; fake key is blocked |
| 2.1.2 Repo layout | `projects/<name>/`, `projects/_template/`, `issues/<name>/<bug>/`, `tools/validate/`, `tools/schema/`, `docs/`, `.github/workflows/validate.yml` | Layout is in the README |
| 2.1.3 Contributor guide and template | `CONTRIBUTING.md` step by step and a working `_template` project | A hello-world project is added with the guide only |

## Epic 2.2 — Project contract and validator

| Story | Description | Done when |
|---|---|---|
| 2.2.1 `project.yaml` schema | name, title, description, languages, **editable allow-list**, `readonly_extra` (optional), `test_report` glob, workdir, difficulty, tags, `preview_port` (optional), `grading_tests` (optional held-out test patterns, #6.1.2) | JSON Schema in `tools/schema/` |
| 2.2.2 `tasks.json` contract | A small part of the VS Code format; anything else is an error. Required labels **`run-project`** (compound allowed; `true` for libraries) and **`run-tests`** (JUnit XML, no network, ≤ 120 s, non-zero exit on failure). Prefix `cerberus-` is reserved. Other tasks are optional. Servers bind to `0.0.0.0`; frontends reach backends by relative path through the dev-server proxy | Validator enforces exact labels and the bind rule |
| 2.2.3 Dockerfile rules `guided` | Project-owned; deps installed at build time (offline run); non-root user; `patch`, `ls`, `grep`, `find`, `cat` present; `.dockerignore` excludes `.git`; base pinned by digest; installed packages are outside `workdir`, because each run copies `workdir` into its volume; no copy of the project source is outside `workdir`, because it would show the correct code; image ≤ 2 GB (warn > 1 GB); no secrets | Validator checks each rule |
| 2.2.4 Default read-only patterns | Test files, test/build config, lock files, `Dockerfile`, `.vscode/**`, `project.yaml`, README. Editable = in `editable` and not read-only. All tools read one data file | List in `tools/schema/readonly.json`, explained in `docs/project-contract.md` |
| 2.2.5 Validator CLI | Static: files, schema, tasks, Dockerfile rules, secrets. Dynamic: build; `run-tests` passes 100 % with `--network none`, same result 3 times; `run-project` opens `preview_port` in 30 s **on `0.0.0.0`**, or finishes without an error when there is no `preview_port`; tools present; non-root. Warning on `localhost:<port>` or `127.0.0.1:<port>` URLs in frontend source. With `grading_tests`: `run-tests` passes with and without them, and its JUnit report includes them | `uv run --project tools/validate validate projects/<name>` gives a pass/fail report with STE100 log lines |
| 2.2.6 PR validation in CI | `validate.yml` runs the validator on PRs that touch `projects/**` | A broken project cannot merge |

## Epic 2.3 — Sync, build, and register (`ImageProvider`)

| Story | Description | Done when |
|---|---|---|
| 2.3.1 Content sync | `cerberus sync` fetches `main` from one git address (any host) into `~/.cerberus/content`. It compares with the last synced commit, for each folder on its own. Projects come first: a new or changed `projects/<name>/` starts 2.3.2. Then bugs: a new or changed `issues/<name>/<bug>/` starts 3.9.3, and builds no image and no project version. The first sync into an empty database loads everything. The app start and the "Sync" button run the same code. Settings: `CERBERUS_CONTENT_URL`, and `CERBERUS_CONTENT_TOKEN` for a private repo (read-only, for this repo only). The token never goes into the URL, a log, or the database. If the host cannot be reached, sync stops with a clear error and changes nothing; projects and runs that exist still work | A second sync with no change does nothing. Sync reports added, changed, and removed projects and bugs. A failed fetch changes nothing |
| 2.3.2 Local build (`LocalBuild`) | For each changed project: `docker build` with only `projects/<name>/` as input, never the whole repo or `.git` (network at build only) → `run-tests` with `--network none` → keep image `cerberus-proj-<name>:<short-sha>`. One build at a time, progress in the UI. When a run needs an image that is missing, build it from the location of its project version (repo, folder, commit); the sync keeps the full git history | A synced project becomes a local image with passing tests. A missing image of an old version is built again |
| 2.3.3 Registry tables | `projects`, `project_versions`: `org_id`, version_no (auto +1), location (**repo_url**, **repo_path** such as `projects/minidb`, **commit_sha**), image id/digest, tasks, editable, test_count, test_runtime_s, status, built_at. The location columns are in `project_versions`, so when a project moves to another repo or folder, old versions still point to where they came from. `repo_url` never has a token. Idempotent on project and commit | Same commit twice does not duplicate |
| 2.3.4 Version status | available / broken / deprecated. When a new version fails its checks, new runs stay on the last available version. A project that is removed from the repo is hidden from new runs. Nothing is deleted automatically | Status shows in the project list |
| 2.3.5 Image cleanup | Keep latest available + versions used by saved runs. "Free disk space" action | Disk use stays under control |
| 2.3.6 Re-validation trigger | Emit `project.version.build` so the issue engine (#3) re-validates issues | Event is logged |
| 2.3.7 Registry provider (`RegistryPull`) — **parked** | Hosted mode: CI builds, pushes to a registry, workers pull by digest | Placeholder until hosted mode |

## Epic 2.4 — Seed projects

| Story | Description | Done when |
|---|---|---|
| 2.4.1 Specs | `SPEC.md` per project: features, modules, size, bug areas | Specs approved |
| 2.4.2 A — `flask-notes` (Python) | Python 3.14, uv, Flask, Jinja, SQLAlchemy, SQLite. List, create, edit, delete, search, tags, dates, JSON API, health. ~600–800 lines, 40–60 pytest tests | Passes validator; builds and runs locally |
| 2.4.3 C — `shop-api` (Node) | Node 22, TypeScript, pnpm, Fastify/Express, vitest. Products, cart, orders, stock, discounts | Passes validator |
| 2.4.4 B — `taskboard` (full stack) | FastAPI + React/Vite. Boards, columns, cards, drag to move, labels, due dates. Compound `run-project`, pytest + vitest, several JUnit files. Vite proxies `/api` to the backend; `preview_port: 5173` | Passes validator; the app works in the preview with no CORS setup |

**Order:** 2.1.1 → 2.1.2 → 2.2.1, 2.2.4 → 2.1.3 template, 2.2.2 → 2.2.5–2.2.6 → 2.1.3 guide → 2.2.3 → 2.4.1 → 2.4.2 → 2.3.1–2.3.6 → 2.4.3 → 2.4.4

## Decisions

- Git monorepo `cerberus-content` is the source of truth for projects and for the issues in `issues/`. Postgres holds versions, status, and patches, not project files.
- Each project owns its Dockerfile. No shared base image.
- `tasks.json` has two required labels: `run-project`, `run-tests`. Results are JUnit XML.
- Servers bind to `0.0.0.0`. Frontends call backends by relative path through the dev-server proxy.
- Versions are automatic: merge → build → register with commit SHA. Merge to main is the publish step.
- Registry is parked until hosted mode.
- Library-only projects are allowed. Image ≤ 2 GB. Tests: target 30 s, max 120 s.
- Outside contributors come later.
