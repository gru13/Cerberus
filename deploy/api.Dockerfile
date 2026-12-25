# Intent: Build the image that runs the Cerberus API and the migration (story 8.10.1).
#
# The build context is ./api. The package stays an editable install in /app/api, because the code
# finds `migrations/` beside `src/`.
# COPY sets every mode: files in a checkout can be writable by all (for example on an NTFS mount).

FROM ghcr.io/astral-sh/uv:0.11.2@sha256:c4f5de312ee66d46810635ffc5df34a1973ba753e7241ce3a08ef979ddd7bea5 AS uv

FROM python:3.14-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0

# pg_dump, pg_restore, and psql of the same major version as the server, from the PostgreSQL
# apt repository. The Debian script adds the repository with its signing key.
# The package lists go to a temporary mount, so they do not stay in the image.
RUN --mount=type=tmpfs,target=/var/lib/apt/lists \
    apt-get update \
    && apt-get install --yes --no-install-recommends ca-certificates postgresql-common \
    && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
    && apt-get install --yes --no-install-recommends postgresql-client-18

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    PATH=/app/api/.venv/bin:/usr/lib/postgresql/18/bin:$PATH

WORKDIR /app/api

# The dependencies are one layer. It changes only when these two files change.
COPY --chmod=0644 pyproject.toml uv.lock ./
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    uv sync --locked --no-dev --no-install-project --no-cache

COPY --chmod=0644 README.md ./
COPY --chmod=u=rwX,go=rX src ./src
COPY --chmod=u=rwX,go=rX migrations ./migrations
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    uv sync --locked --no-dev --no-cache \
    && python -m compileall -q src migrations

USER 1000:1000
CMD ["cerberus", "api", "--host", "0.0.0.0"]
