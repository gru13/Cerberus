# Cerberus API

FastAPI backend for Cerberus (initiative 8, #190). Python 3.14, managed with [uv](https://docs.astral.sh/uv/).

## Commands

```bash
uv sync                      # install dependencies
uv run cerberus doctor       # check this machine
uv run cerberus api --reload # start the API on http://127.0.0.1:8000
```

`cerberus worker` and `cerberus migrate` are placeholders until stories 8.5.1 and 8.2.3.

## Configuration

The API reads these environment variables. It does not read a `.env` file. See `../.env.example`.
A bad value stops the start and names the variable.

| Variable | Default | Value |
|---|---|---|
| `CERBERUS_MODE` | `local` | `local` or `hosted` |
| `CERBERUS_DATABASE_URL` | `postgresql://cerberus@127.0.0.1:5432/cerberus` | postgresql URL |
| `CERBERUS_DATA_DIR` | `~/.cerberus` | absolute path (`~` is expanded) |
| `CERBERUS_LOG_LEVEL` | `info` | `debug`, `info`, `warning`, or `error` |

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
