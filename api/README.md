# Cerberus API

FastAPI backend for Cerberus (initiative 8, #190). Python 3.14, managed with [uv](https://docs.astral.sh/uv/).

## Commands

```bash
uv sync                      # install dependencies
uv run cerberus doctor       # check this machine
uv run cerberus migrate      # upgrade the database, create the local user
uv run cerberus api --reload # start the API on http://127.0.0.1:8000
```

`cerberus worker` is a placeholder until story 8.5.1.

## Configuration

The API reads these environment variables. It does not read a `.env` file. See `../.env.example`.
A bad value stops the start and names the variable.

| Variable | Default | Value |
|---|---|---|
| `CERBERUS_MODE` | `local` | `local` or `hosted`; `migrate` accepts `hosted`, but it stops `cerberus api` |
| `CERBERUS_DATABASE_URL` | `postgresql://cerberus@127.0.0.1:5432/cerberus` | postgresql URL |
| `CERBERUS_DATA_DIR` | `~/.cerberus` | absolute path (`~` is expanded) |
| `CERBERUS_LOG_LEVEL` | `info` | `debug`, `info`, `warning`, or `error` |
| `CERBERUS_DOCKER_HOST` | `unix:///var/run/docker.sock` | `unix:///path` or `tcp://host:port` |

## Database

Cerberus uses Postgres 18. The task `db: start` runs one in Docker on `127.0.0.1:5432`, with data
in the volume `cerberus-dev-pg`. It matches the default URL and asks for no password, so use it for
development only. The task `db: stop` stops it.

Run `uv run cerberus migrate` (task `api: migrate`) before you start the API. The API does not
migrate at its start; compose runs `cerberus migrate` first. The command is safe to run again and
from two processes. In `local` mode it also creates the org `local` and the user `local`.
The API starts when the database is down, and a request that needs it gets `503`.

Alembic keeps the order and the version of the migrations. You write the schema SQL by hand. Each
migration has three files with the same base name: `migrations/py/<name>.py`,
`migrations/sql/up/<name>.sql`, and `migrations/sql/down/<name>.sql`. To add a migration:

1. Change the models.
2. Make the revision file in `migrations/py/`:

   ```bash
   uv run alembic revision -m "short description" --rev-id 0002
   ```

3. Write `migrations/sql/up/0002_short_description.sql` and
   `migrations/sql/down/0002_short_description.sql`. Start each with a `-- Intent: ...` line.
   Name constraints and indexes as the models do. Do not write `BEGIN` or `COMMIT`: Alembic owns
   the transaction.
4. Run the tests (task `api: test`). They compare the migrated database with the models.

Alembic offline mode (`--sql`) does not work.

Endpoints take a session with `SessionDep` from `cerberus.platform.db`. It commits when the
endpoint returns and rolls back when the endpoint raises.

## Providers

A provider is an object that does one job, such as auth or blob storage, behind a fixed interface.
Each mode can use a different one, and the code that calls it stays the same.

At its start the API builds its providers from the mode (`cerberus.platform.providers`, the only
module that reads the mode). `local` mode gives local auth, where every caller is the local user,
and a blob folder. `hosted` mode stops the start, because local auth gives all roles to every
caller.

A module that owns a provider (images, sandbox, content) gives a builder to the factory:
`create_app(ModuleProviders(images=build_images))`. The builder takes `Settings` and runs once, at
the start. Endpoints take `ProvidersDep` and use `required(providers.images, "images")`; a missing
provider gives `503` with code `providers.missing`.

`BlobStore` keeps bytes under a key such as `runs/<run_id>/files/<sha256>`. `LocalFolder` writes
below the data directory, only in `runs/` and `snapshots/`.

`require_role` limits an endpoint to a user with at least one of the roles. Roles do not include
each other: `admin` does not imply `author`. Without the role the answer is `403` with code
`auth.role_missing`.

```python
AuthorDep = Annotated[Principal, Depends(require_role(Role.AUTHOR, Role.ADMIN))]


@router.post("/issues")
async def create_issue(principal: AuthorDep) -> None: ...
```

## Health

`GET /healthz` answers `200 {"status": "live"}` while the process runs. It checks nothing else.

`GET /readyz` answers `200` when the API can do its work. If not, it answers `503` with code
`health.not_ready`, and `details` gives `pass` or `fail` for each check:

| Check | Passes when |
|---|---|
| `database` | the database answers `SELECT 1` |
| `docker` | the Docker daemon answers `GET /_ping` with `200` |
| `disk` | at least 5 GiB are free at the data directory |
| `data_dir` | the API can create a file in the data directory |

The checks run at the same time. Each one fails after 2 seconds. The API also starts when the
database or Docker is down.

## Errors

Every error response is `application/problem+json` (RFC 9457) with the same keys:

```json
{"type": "/problems/http.not_found", "title": "The server does not find this resource.",
 "status": 404, "code": "http.not_found", "request_id": "…", "details": {}}
```

Clients branch on `code`. Every response has `X-Request-ID`; log lines use it as `trace_id`.
To add an error, subclass `CerberusError` in the module's `errors.py` with a new dotted `code`.

## Logs

JSON lines go to stdout and to `<data dir>/logs/cerberus.jsonl` (10 MiB per file, 5 backups).
Write events with `cerberus.platform.logging.log_event`. Secrets are replaced with `[redacted]`.

## Checks (same as CI)

In VS Code, run the task `api: check`. It runs all of these in order.

```bash
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run python scripts/style_check.py
uv run ../docs/learn/learn.py check
uv run pytest
uv run cerberus doctor
```

The database tests need `CERBERUS_TEST_DATABASE_URL`, the URL of a role that can create databases.
Each test session makes one temporary database and drops it. Without the variable these tests
skip. In CI (`CI` is set) they fail. The task `api: test` sets the variable for the `db: start`
database.
