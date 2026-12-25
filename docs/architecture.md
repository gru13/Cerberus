# Architecture

One monorepo with three apps: `web/` (Next.js), `api/` (FastAPI), `agent/` (Rust). Local mode runs with `docker compose up`. The file now has db, api, caddy, and two one-time services: `setup` (gives a new data directory to the API user) and `migrate`. Stories 8.5.1 and 8.10.2 and the web app add worker, the Docker socket proxy, and web.

The database has no network. It listens on a Unix socket only, and the `cerberus-pg-socket` volume shares that socket with `migrate` and `api`. It asks for no password, and on Linux each local process can reach the address of a container, so a TCP port would open the database to all users of the computer.

## Request path

```
Browser (web/)
  │  REST (generated TypeScript client) + one WebSocket
  ▼
Caddy (local HTTPS on cerberus.localhost; later: app, *.localhost previews, MCP)
  ▼
API (api/, FastAPI) + worker  ── Postgres (data, job queue, EventBus; cerberus-pg volume)
  │  Unix socket, protocol/agent.v1.schema.json
  ▼
Agent (agent/, Rust) inside each dev box container

Terminal only:
Browser ──wss://term-<run>.localhost (terminal token)──► Caddy ──► Agent WebSocket
```

The terminal is the one direct path. The API issues a short-lived, single-use terminal token; Caddy and the agent both check it. Files, tests, tasks, ports, and events go through the API and the agent. The editor and the tutor never open the volume directly.

## Repository layout

```
Cerberus/
├── CLAUDE.md · README.md · LICENSE
├── docker-compose.yml          # local mode: setup, db, migrate, api, caddy (later: worker, web, socket proxy)
├── .env.example                # placeholders only
├── .githooks/                  # pre-commit, pre-push
├── .vscode/tasks.json          # one task per developer command (api: run, api: test, api: check, ...)
├── .github/                    # workflows (linked-issue, ci-web, ci-api, ci-agent, ci-compose), CODEOWNERS, PR template
├── docs/                       # decisions/, initiatives/, ontology.md, architecture.md
├── logs/build.jsonl
│
├── web/                        # #1 Next.js (TypeScript)
│   └── src/
│       ├── app/                # routes: /, projects/[id], runs/[runId], author, review, settings
│       ├── components/ui/      # shadcn components (owned by us)
│       ├── components/shell/   # top bar, sidebar, toasts
│       ├── features/           # one folder per epic: workspace, terminal, tasks,
│       │                       # tests-panel, preview, chat, author, review, runs, projects, settings
│       ├── lib/api/            # GENERATED from OpenAPI (do not edit)
│       ├── lib/ws/             # realtime socket
│       ├── lib/query/          # TanStack Query setup
│       └── stores/             # Zustand (layout, tabs, panels)
│
├── api/                        # FastAPI (Python), modular monolith
│   ├── pyproject.toml · alembic.ini
│   ├── migrations/             # Alembic: py/ (revisions), sql/up/ and sql/down/ (schema SQL)
│   ├── src/cerberus/
│   │   ├── main.py · config.py
│   │   ├── runs/               # #190 run orchestration (state machine)
│   │   ├── platform/           # #190: db, providers, queue, realtime, events,
│   │   │                       #     logging (STE100), secrets, store, recovery
│   │   ├── projects/           # #2
│   │   ├── issues/             # #3 (includes mcp/)
│   │   ├── sandbox/            # #4 executor, workspace, testrun, preview proxy, agent client
│   │   ├── llm/                # #5 shared LLM layer: adapters, usage, budgets (used by tutor and issues)
│   │   ├── tutor/              # #5 context, tools, guardrails, hints, docs
│   │   ├── scoring/            # #6
│   │   └── accounts/           # #7
│   └── tests/
│
├── agent/                      # #4.3 Rust, guided (the owner writes it)
├── protocol/agent.v1.schema.json   # shared contract: api <-> agent
├── skills/                     # #3 MCP skill file
├── deploy/                     # api.Dockerfile, caddy/Caddyfile (later: web image, agent build for amd64 + arm64)
└── scripts/                    # trust-local-ca.sh, compose-smoke.sh
```

### Backend module shape

```
issues/
├── router.py      # FastAPI endpoints
├── schemas.py     # Pydantic request/response
├── models.py      # SQLAlchemy tables
├── service.py     # business logic
└── jobs.py        # queue jobs
```

Rules:
- A module may import `platform/`.
- A module calls another module only through its `service.py`, never its tables.
- `platform/` (#190) owns shared parts. Each initiative owns its own endpoints and tables.

### Agent protocol

`protocol/agent.v1.schema.json` defines every message. The owner writes the Rust serde types by hand against it. Python models are generated from it. CI checks that both sides match.

## Other repositories

```
cerberus-content/ (public)
├── projects/<name>/                 # goes into the image
│   ├── Dockerfile · .dockerignore
│   ├── .vscode/tasks.json  (run-project, run-tests)
│   ├── project.yaml · README.md
│   └── src/ · tests/
└── issues/<name>/<bug>/             # read by sync only
    └── issue.yaml · bug.patch
```

## Runtime data (not in git)

```
~/.cerberus/
├── content/                 # clone of cerberus-content, made by `cerberus sync`
├── snapshots/<run_id>/      # changed files at each test run, hibernation, and submit
├── logs/                    # JSON log lines
├── backups/                 # files of `cerberus backup`
└── certs/                   # public root certificate, written by scripts/trust-local-ca.sh

Docker volumes:  cerberus-pg · cerberus-pg-socket · cerberus-caddy (local CA with its private key) · cerberus-run-<run_id>

Inside a dev box:
/workspace                   # run volume, patched and locked (source of truth for learner work)
/opt/cerberus/agent          # Rust binary (copied in)
/opt/cerberus/clean          # authoring sessions only
/run/cerberus/agent.sock     # Unix socket to the API
```

## Work persistence

The run volume is the source of truth. The browser and the snapshots protect it.

| Layer | Where | Survives |
|---|---|---|
| Run volume | `cerberus-run-<id>` | Hibernation, container crash, Docker restart |
| Browser journal | IndexedDB, keyed by run, file, base hash | Refresh, network drop, API or Docker down |
| Snapshot | `~/.cerberus/snapshots/<run>/`, changed files only, content-addressed | Volume loss, Docker reset; part of `cerberus backup` |

| Failure | Lost | Recovery |
|---|---|---|
| Browser refresh | Nothing | Journal replays |
| Network drop | Nothing | Offline badge, replay on reconnect |
| Hibernation, container crash, or OOM | Processes and terminals | New container on the same volume |
| API crash | At most ~1 s in flight (browser keeps it) | Compose restarts the API; browser replays |
| Docker down or reboot | Processes | Startup check marks runs hibernated; Resume reattaches the volume; journal replays |
| Volume lost | Edits after the last snapshot | New volume, patch, restore the last snapshot, traces, lock |
| Host disk lost | Everything local | Out of scope locally; hosted mode uses object storage |

A base-hash conflict shows a diff (Keep mine / Keep server). Grading uses the submit snapshot.
