# Cerberus

A debugging practice and exam platform.

The user opens a web IDE (like VS Code). The IDE loads a correct base project with one injected bug. The user finds and fixes the bug. Tests check the fix: the project tests (visible, read-only) and optional held-out grading tests. An AI tutor helps with questions and documentation, but it does not give the fix.

**Start here: [design index](docs/README.md)**: all initiatives, architecture, decisions, and the proposed build order.

## Status

Design phase is complete: 8 initiatives, 65 epics, 283 stories on the [workboard](https://github.com/users/gru13/projects/4). The build has started with the platform backend: the API, the database, and a local compose stack with HTTPS. There is no web app yet.

## Run it

You need Docker with Compose, on Linux or macOS. Your user ID must be 1000, or set `CERBERUS_UID` and `CERBERUS_GID` in a `.env` file (see [.env.example](.env.example)). If Docker is a snap, also set `CERBERUS_NO_NEW_PRIVILEGES=false` there.

```bash
docker compose up --detach --wait     # build and start
bash scripts/trust-local-ca.sh        # one time: trust the local certificate authority
```

Then open https://cerberus.localhost. It goes to the health page (`/readyz`), which shows Docker as failed until story 8.10.2 gives the API a safe way to reach Docker. All other checks pass. Data is in `~/.cerberus` and in the `cerberus-pg` volume. `docker compose down` stops Cerberus and keeps the data.

The trust step needs `certutil` (`libnss3-tools` or `nss-tools`). `--browsers-only` trusts the authority in the browsers without `sudo`.

**Security:** the private key of the local authority is in the `cerberus-caddy` volume. Anyone who has that key can sign a certificate for any web site, and this computer accepts it. Keep the volume private. To remove the trust, run `bash scripts/trust-local-ca.sh --remove`.

## Key decisions

- **Stack:** Next.js + Monaco + xterm.js (web), FastAPI on Python 3.14 (api), Rust (in-container agent, built by the owner), Postgres only (data, job queue, events). No Kafka or Redis.
- **Install:** `docker compose up` (local mode). Hosted mode for colleges and companies is designed and parked ([decision 0001](docs/decisions/0001-deployment-modes.md)).
- **Projects:** any stack. Each project gives a Dockerfile and `tasks.json` with `run-project` and `run-tests`. A merge to `cerberus-content` builds a new version (commit SHA).
- **Issues:** a versioned diff on one project version. Created in the UI or through MCP, validated (tests fail before the fix, pass after), and reviewed before use.
- **Dev box:** Docker container per run. Patch applied, traces removed, read-only files locked, no internet, app previews at `https://<port>-<run>.localhost`.
- **Work survives crashes:** each run has its own Docker volume (source of truth). The browser keeps edits that are not saved yet, and snapshots keep the changed files.
- **Grading:** clean copy, optional held-out tests. Score: correctness 60, time 15, hints 15, change size 10.
- **Tutor:** the user's own LLM key (OpenAI-compatible or Anthropic). Socratic, docs-based, server-side guardrails. Never the fix. Hints work without a key.
- **Modes:** practice and exam (self-exam locally; assigned exams in hosted mode).

## Repository layout

| Path | Contents |
|------|----------|
| `CLAUDE.md` | Rules for AI coding sessions: STE100 logging, build log, git safety, guided work |
| `docs/README.md` | Design index (start here) |
| `docs/architecture.md` | Planned layout: `web/`, `api/`, `agent/`, `protocol/`; persistence |
| `docs/initiatives/` | One design doc per initiative (1–8; initiative 8 is issue #190) |
| `docs/decisions/` | Long-form design decisions |
| `docs/ontology.md` | Entity types and verbs for logs and the knowledge graph |
| `brand/` | Logo, icons, loaders, colours, font, and the name animation ([guide](brand/README.md)) |
| `logs/build.jsonl` | Build log: decisions, status changes, failures |
| `LICENSE`, `LICENSE-docs`, `NOTICE`, `CITATION.cff` | Apache-2.0 (code), CC BY 4.0 (docs, dataset), credit notice, citation |
| `.githooks/`, `.github/` | Commit and push hooks, linked-issue check, PR template, CODEOWNERS |

## License and credit

- **Code:** [Apache License 2.0](LICENSE).
- **Docs and the issue dataset (`issues/` in `cerberus-content`):** [CC BY 4.0](LICENSE-docs).
- If you use or build on Cerberus, keep the [NOTICE](NOTICE) file and credit it: *"Based on Cerberus © 2026 gru13 (https://github.com/gru13/Cerberus)"*. Contact: guruprasath1302@gmail.com. GitHub's "Cite this repository" button uses [CITATION.cff](CITATION.cff).

## Contributing

Only the owner merges. Every change goes through a pull request that closes an open issue (`Closes #n`). See `CLAUDE.md` for the rules.

## Logging

All logs use ASD-STE100 Simplified Technical English and JSON lines with subject–predicate–object triples. See `CLAUDE.md`.
