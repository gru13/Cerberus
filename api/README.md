# Cerberus API

FastAPI backend for Cerberus (initiative 8, #190). Python 3.14, managed with [uv](https://docs.astral.sh/uv/).

## Commands

```bash
uv sync                      # install dependencies
uv run cerberus doctor       # check this machine
uv run cerberus migrate      # upgrade the database, create the local user
uv run cerberus sync         # register the projects of the content repository
uv run cerberus api --reload # start the API on http://127.0.0.1:8000
uv run cerberus backup       # save the database and the data files
uv run cerberus restore FILE # restore a backup (stop the API first)
```

`cerberus worker` is a placeholder until story 8.5.1.

## Projects

`uv run cerberus sync` (task `api: sync-content`) does two steps. Run `cerberus migrate` first.
It needs Docker (`CERBERUS_DOCKER_HOST`).

1. It fetches the `main` branch of the content repository into `<data dir>/content` and registers
   each folder of `projects/`. A failure in this step changes nothing in the database.
2. It builds the image of each new version and runs its tests, one project after another. The
   image is `cerberus-proj-<name>:<first 12 characters of the commit>`. The tests run in a new
   container without network. A missing image is built again from its commit.

- Each project gets one line: `added`, `changed`, `removed`, `broken`, or `unchanged`. The command
  exits with code 1 when a project is broken.
- A new version appears only when the folder of the project changes.
- `registered`: the files are valid, and the build is not finished.
- `available`: the image is built and all its tests pass.
- `broken`: a bad `project.yaml` or `.vscode/tasks.json`, or a build or a test run that fails.
  Each sync tries a failed build again, because a build can fail for a short network problem.
- When Docker does not answer, the sync stops. The versions stay, and the next sync continues.
- A local path must belong to your user. Else git refuses it: add it to the git setting
  `safe.directory`.

`GET /api/v1/projects` lists the projects with their newest version.

## Backup and restore

```bash
uv run cerberus backup                      # <data dir>/backups/cerberus-<UTC time>.tar.gz
uv run cerberus backup --output FILE        # a different new file
uv run cerberus restore FILE                # into an empty database and data directory
uv run cerberus restore FILE --replace      # over existing data
```

`FILE` is a path, or a name in `<data dir>/backups`. Both commands need the Postgres 18 client
tools on `PATH`: `pg_dump`, `pg_restore`, and `psql`.

| In the backup | Not in the backup |
|---|---|
| the database (`database.dump`, custom format) | `secret.key` (issue #409 is open) |
| the blob files in `runs/` and `snapshots/` | certificates, content, logs |
| `manifest.json`: format, versions, totals, checksum | older backups |

Keep your own copy of `secret.key`. The backup file has mode `0600`, but it is not encrypted.

`backup` can run while the API runs. It dumps the database first and copies the files after that.
A blob that the API deletes during the backup can be absent. A file that is not a blob is left
out, and the command gives the count.

`restore`:

- **Stop the API first.** The command refuses to run while another client uses the database.
- It checks the whole archive, the revision, and the free disk space before it changes anything.
- Without `--replace` it refuses a target that holds more than a first `cerberus migrate` makes.
- It replaces all schemas of the database in one transaction. If that step fails, the old database
  and the old files stay.
- After that it upgrades an older backup to the newest revision. It refuses a backup from a newer
  version of Cerberus. If only this upgrade fails, the backup is in place: run `cerberus migrate`.

The database URL gives the connection; `PG*` variables are ignored. When a Postgres tool fails,
the error gives a short reason. The full text of the tool is in
`<data dir>/logs/postgres-tool-error.txt`. It can hold row data, so do not share it unread.

### A restore that did not finish

If the process is killed or the computer stops during a restore, `<data dir>/.restore-*/old/`
keeps the previous blob files. `backup` and `restore` then stop with `backup.restore.interrupted`
and name that directory. Do not delete it first. Move it to a safe place outside the data
directory, then do one of these:

- Run the same restore again with `--replace`. This gives the state of the backup.
- Keep the previous state: if the database still holds your old rows, move `old/runs` and
  `old/snapshots` back into the data directory.

Delete the moved directory when you no longer need it.

### With Docker Compose

```bash
docker compose run --rm --no-deps api cerberus backup

docker compose stop api
docker compose run --rm --no-deps api cerberus restore cerberus-<UTC time>.tar.gz
docker compose start api
```

This restore is for a new computer: start Cerberus one time, copy the backup into
`~/.cerberus/backups`, then run the commands. When the database or the data directory already
holds your data, the command refuses. Add `--replace` to overwrite it. The task
`compose: restore` does not add `--replace`.

The database has no TCP port. `api` reaches it through a Unix socket in the `cerberus-pg-socket`
volume, so these commands must run in the `api` service.

`--no-deps` needs a `db` service that already runs. The data directory is mounted, so the files
appear in `~/.cerberus/backups`.
Do not use `--output` with a path outside the data directory here: that file goes away with the
container.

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
| `CERBERUS_CONTENT_URL` | `https://github.com/gru13/cerberus-content.git` | `https://`, `ssh://`, `file://`, or an absolute path, with no user name |
| `CERBERUS_CONTENT_TOKEN` | none | token for a private repository; only with an `https://` URL |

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
database. The tests in `tests/test_project_images_docker.py` need Docker. Without Docker they
skip; in CI they fail.
