#!/usr/bin/env bash
# Intent: Prove that the compose stack works, in a throwaway project (stories 8.10.1, 8.10.3).
#
# Usage: bash scripts/compose-smoke.sh
# It uses its own project names, volumes, data directories, and ports, and removes only these.
# CERBERUS_SMOKE_HTTP_PORT and CERBERUS_SMOKE_HTTPS_PORT change the ports (18080, 18443).
# CERBERUS_SMOKE_DIR changes where the temporary directory goes (~/.cache). Do not use /tmp:
# the Docker snap has its own /tmp.
# Why: the script has one job, a single run of checks in order, so it stays one file.
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
CA_DIR="/data/caddy/pki/authorities/local"
HTTP_PORT="${CERBERUS_SMOKE_HTTP_PORT:-18080}"
HTTPS_PORT="${CERBERUS_SMOKE_HTTPS_PORT:-18443}"
WAIT_S_MAX=180
PROJECT="cerberus-smoke-$RANDOM$RANDOM"
FIRST_PROJECT="$PROJECT"
# The second computer of the restore check: other volumes and another data directory.
CLEAN_PROJECT="$PROJECT-clean"
HTTPS="https://cerberus.localhost:$HTTPS_PORT"
HTTP="http://cerberus.localhost:$HTTP_PORT"

base_dir="${CERBERUS_SMOKE_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}}"
mkdir -p -- "$base_dir"
work_dir="$(mktemp -d "$base_dir/cerberus-smoke.XXXXXX")"

# Why: shell variables win over a `.env` file, and these keep the run away from real data.
export CERBERUS_DATA_DIR="$work_dir/data"
export CERBERUS_UID="${CERBERUS_UID:-$(id -u)}"
export CERBERUS_GID="${CERBERUS_GID:-$(id -g)}"
export CERBERUS_HTTP_PORT="$HTTP_PORT"
export CERBERUS_HTTPS_PORT="$HTTPS_PORT"
export CERBERUS_LOG_LEVEL="info"
export CERBERUS_NO_NEW_PRIVILEGES=true
# Why: the Docker snap cannot start a container with `no-new-privileges`.
if docker info --format '{{.DockerRootDir}}' | grep -q '^/var/snap/'; then
    export CERBERUS_NO_NEW_PRIVILEGES=false
    echo "NOTE Docker snap: this run does not test no-new-privileges."
fi

# Run docker compose on the current throwaway project only.
compose() {
    docker compose --env-file /dev/null --project-name "$PROJECT" \
        --file "$ROOT_DIR/docker-compose.yml" "$@"
}

# Print one `docker inspect` field of the container of a service, also a finished one.
inspect() {
    docker inspect --format "$2" "$(compose ps --all --quiet "$1")"
}

# Print the logs after a failure, then remove both projects and the temporary directory.
#
# Functional: Removes only the containers, networks, volumes, image tag, and files of this run.
# Technical: Runs on EXIT, so also after a failed check or Ctrl-C.
cleanup() {
    local status=$?
    trap - EXIT
    if [ "$status" -ne 0 ]; then
        compose ps --all || true
        compose logs --no-color --tail=100 || true
    fi
    for PROJECT in "$FIRST_PROJECT" "$CLEAN_PROJECT"; do
        compose down --volumes --remove-orphans --timeout 10 || true
        docker image rm "$PROJECT-api:dev" >/dev/null 2>&1 || true
    done
    rm -rf -- "$work_dir"
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# Print the failed check and stop.
fail() {
    printf 'FAIL %s\n' "$*" >&2
    exit 1
}

# Print one passed check.
pass() {
    printf 'PASS %s\n' "$*"
}

# Fail unless two strings are equal.
expect() {
    [ "$2" = "$3" ] || fail "$1: expected '$3', got '$2'"
}

# Run curl against the stack, with trust in the CA of this run only.
request() {
    curl --silent --show-error --noproxy '*' --max-time 10 --cacert "$work_dir/ca.crt" \
        --resolve "cerberus.localhost:$HTTPS_PORT:127.0.0.1" \
        --resolve "cerberus.localhost:$HTTP_PORT:127.0.0.1" "$@"
}

# Print the status code of one request, and keep the headers and the body.
status_of() {
    request --dump-header "$work_dir/headers" --output "$work_dir/body" \
        --write-out '%{http_code}' "$@"
}

# Print one header of the last `status_of` request.
header_of() {
    tr -d '\r' <"$work_dir/headers" | sed -n "s/^$1: //Ip"
}

# Start the stack and wait until each service is healthy.
start_stack() {
    compose up --detach --wait --wait-timeout "$WAIT_S_MAX" "$@"
}

# Write the root certificate of this run to a file.
read_certificate() {
    compose cp "caddy:$CA_DIR/root.crt" - | tar -xOf - >"$1"
}

# Print the id and the handle of each user in the database.
users() {
    compose exec -T db psql -U cerberus -d cerberus -tAc "SELECT id, handle FROM users"
}

# Check the certificate, the health routes, and the two redirects.
#
# Functional: `docker` must be the only failed readiness check (story 8.10.2 adds Docker).
# Technical: curl verifies the chain against the CA file of this run.
check_routes() {
    expect "healthz status" "$(status_of "$HTTPS/healthz")" 200
    pass "The certificate verifies, and /healthz answers 200."
    if curl --silent --noproxy '*' --max-time 10 --output /dev/null \
        --resolve "cerberus.localhost:$HTTPS_PORT:127.0.0.1" "$HTTPS/healthz"; then
        fail "The certificate verifies without the local CA."
    fi

    expect "readyz status" "$(status_of "$HTTPS/readyz")" 503
    python3 -I -c '
import json, sys
body = json.load(open(sys.argv[1]))
expected = {"database": "pass", "docker": "fail", "disk": "pass", "data_dir": "pass"}
sys.exit(0 if body["details"] == expected else f"FAIL readyz checks: {body}")
' "$work_dir/body"
    pass "/readyz answers 503, and docker is the only failed check."

    expect "root status" "$(status_of "$HTTPS/")" 302
    expect "root target" "$(header_of location)" /readyz
    expect "root cache" "$(header_of cache-control)" no-store
    pass "/ redirects to /readyz without caching."

    expect "http status" "$(status_of "$HTTP/healthz?a=1")" 307
    expect "http target" "$(header_of location)" "https://cerberus.localhost/healthz?a=1"
    pass "HTTP redirects to HTTPS."
}

# Check that /ca.crt gives the root certificate and that no request gives the key.
#
# Functional: Tries path tricks on HTTP and HTTPS.
# Technical: `--path-as-is` stops curl from removing the dots before it sends the path.
check_certificate_authority() {
    local origin path
    for origin in "$HTTP" "$HTTPS"; do
        expect "ca.crt status" "$(status_of "$origin/ca.crt")" 200
        expect "ca.crt type" "$(header_of content-type)" application/x-x509-ca-cert
        cmp -s "$work_dir/body" "$work_dir/ca.crt" || fail "$origin/ca.crt is not the CA."
    done
    openssl x509 -in "$work_dir/ca.crt" -noout -subject | grep -q "Cerberus Local CA" ||
        fail "The CA has a different name."
    pass "/ca.crt is the root certificate of Cerberus Local CA."

    # Why: without the key file, the next check proves nothing.
    compose exec -T caddy test -s "$CA_DIR/root.key" || fail "There is no root.key to protect."
    for origin in "$HTTP" "$HTTPS"; do
        for path in \
            /root.key /root.key/ /ROOT.KEY //root.key /./root.key /intermediate.key \
            /ca.crt/ /ca.crt/root.key /ca.crt/../root.key /ca.crt/%2e%2e/root.key \
            /ca.crt/..%2froot.key /ca.crt%2f..%2froot.key /%2e%2e/root.key \
            /%2e/root.key /ca%2ecrt/../root.key /ca.crt%00/../root.key \
            '/ca.crt?file=root.key' '/ca.crt/..\root.key' /root.key/../ca.crt \
            /pki/authorities/local/root.key /data/caddy/pki/authorities/local/root.key; do
            request --path-as-is --include --output "$work_dir/body" "$origin$path"
            if grep -a -q "PRIVATE KEY" "$work_dir/body"; then
                fail "$origin$path gives a private key."
            fi
        done
    done
    pass "No request gives the CA key."
}

# Check that another host name does not reach the API.
check_unknown_host() {
    local path
    for path in /healthz /ca.crt; do
        expect "unknown host, http" \
            "$(status_of --header 'Host: evil.example' "http://127.0.0.1:$HTTP_PORT$path")" 421
        expect "unknown host, https" \
            "$(status_of --header 'Host: evil.example' "$HTTPS$path")" 421
    done
    if curl --silent --insecure --noproxy '*' --max-time 10 --output /dev/null \
        --resolve "evil.localhost:$HTTPS_PORT:127.0.0.1" \
        "https://evil.localhost:$HTTPS_PORT/healthz"; then
        fail "TLS works for an unknown name."
    fi
    pass "An unknown host name does not reach the API."
}

# Check the published ports of the containers.
#
# Functional: db and api publish no port; caddy publishes on 127.0.0.1 only.
# Technical: Reads the port bindings from `docker inspect`.
check_ports() {
    local service bindings
    for service in db api caddy; do
        bindings="$(inspect "$service" '{{json .HostConfig.PortBindings}}')"
        python3 -I -c '
import json, sys
service, bindings = sys.argv[1], json.loads(sys.argv[2]) or {}
hosts = [item["HostIp"] for items in bindings.values() for item in items]
ok = hosts == ["127.0.0.1", "127.0.0.1"] if service == "caddy" else not bindings
sys.exit(0 if ok else f"FAIL ports of {service}: {bindings}")
' "$service" "$bindings"
    done
    pass "Only caddy publishes ports, and only on 127.0.0.1."

    expect "network of db" "$(inspect db '{{.HostConfig.NetworkMode}}')" none
    expect "network of migrate" "$(inspect migrate '{{.HostConfig.NetworkMode}}')" none
    # Why: 1538 is port 5432 in hex, and 0A is the state LISTEN.
    local sockets
    sockets="$(compose exec -T db cat /proc/net/tcp /proc/net/tcp6)"
    if grep -Eq ':1538 [0-9A-F]+:[0-9A-F]+ 0A ' <<<"$sockets"; then
        fail "The database listens on TCP 5432."
    fi
    expect "listen_addresses" "$(compose exec -T db psql -U cerberus -d cerberus -tAc \
        "SHOW listen_addresses")" ""
    pass "The database has no network and no TCP listener."
}

# Check the hardening of each long-running container.
#
# Functional: Read-only root, all capabilities dropped, and `no-new-privileges` unless snap.
# Technical: Reads the host configuration from `docker inspect`.
check_hardening() {
    local service found
    for service in db api caddy; do
        found="$(inspect "$service" '{{.HostConfig.ReadonlyRootfs}} {{json .HostConfig.CapDrop}}')"
        expect "hardening of $service" "$found" 'true ["ALL"]'
        found="$(inspect "$service" '{{json .HostConfig.SecurityOpt}}')"
        expect "security options of $service" "$found" \
            "[\"no-new-privileges:$CERBERUS_NO_NEW_PRIVILEGES\"]"
    done
    pass "Each service has a read-only root and no extra privileges."
}

# Check the database user, the data directory, and the API container.
#
# Functional: The data directory belongs to the API user; the source is not writable by others.
# Technical: Reads the host directory with `os.stat`, so it works on Linux and macOS.
check_state() {
    expect "local user" "$(users | cut -d'|' -f2)" local
    pass "The database has the local user."

    expect "role over the socket" "$(compose exec -T api psql -h /var/run/postgresql \
        -U cerberus -d cerberus -tAc "SELECT current_user")" cerberus
    pass "User $CERBERUS_UID connects to the database socket."

    python3 -I -c '
import os, stat, sys
found = os.stat(sys.argv[1])
actual = (found.st_uid, found.st_gid, stat.S_IMODE(found.st_mode))
expected = (int(sys.argv[2]), int(sys.argv[3]), 0o700)
sys.exit(0 if actual == expected else f"FAIL data directory: {actual}, expected {expected}")
' "$CERBERUS_DATA_DIR" "$CERBERUS_UID" "$CERBERUS_GID"
    [ -s "$CERBERUS_DATA_DIR/logs/cerberus.jsonl" ] || fail "There is no log file."
    pass "The data directory has the right owner and mode, and holds the log."

    expect "api user" "$(compose exec -T api id -u)" "$CERBERUS_UID"
    expect "writable source files" \
        "$(compose exec -T api find /app/api/src /app/api/migrations -perm /022 -print -quit)" ""
    local tool
    for tool in psql pg_dump pg_restore; do
        compose exec -T api "$tool" --version | grep -q " 18\." || fail "$tool is not 18."
    done
    pass "The API runs as the user, with read-only source and the Postgres 18 tools."
}

# Check that a stop and a start keep the data and the CA.
check_restart() {
    local before
    before="$(users)"
    compose down --timeout 10
    start_stack
    expect "users after restart" "$(users)" "$before"
    read_certificate "$work_dir/ca-after.crt"
    cmp -s "$work_dir/ca.crt" "$work_dir/ca-after.crt" || fail "The CA changed."
    expect "healthz after restart" "$(status_of "$HTTPS/healthz")" 200
    pass "A restart keeps the data and the same CA."
}

# Check that the database starts again after a kill.
#
# Functional: The socket and the lock file of the old server stay in the volume.
# Technical: `docker kill` sends SIGKILL, so the server cannot remove them.
check_kill() {
    local before left
    before="$(users)"
    docker kill "$(compose ps --quiet db)" >/dev/null
    left="$(compose run --rm --no-deps -T api ls -A /var/run/postgresql)"
    grep -qx '.s.PGSQL.5432.lock' <<<"$left" || fail "The kill left no lock file: $left"
    start_stack
    expect "users after kill" "$(users)" "$before"
    expect "readyz after kill" "$(status_of "$HTTPS/readyz")" 503
    grep -q '"database": *"pass"' "$work_dir/body" || fail "The API does not reach the database."
    pass "The database starts again after a kill, with a stale socket in the volume."
}

# Print the value of the marker row.
marker() {
    compose exec -T db psql -U cerberus -d cerberus -tAc \
        "SELECT value #>> '{}' FROM settings WHERE key = 'smoke.marker'"
}

# Run `cerberus restore` while the API is stopped.
restore() {
    compose run --rm --no-deps -T api cerberus restore "$1"
}

# Check that a backup restores on a clean computer (story 8.2.5).
#
# Functional: The row, the blob, and the user come back without `--replace`; a second restore
#     is refused.
# Technical: The clean computer is a second project with new volumes and a new data directory.
#     The first project is stopped, so the ports are free.
check_clean_restore() {
    local before output name blob="runs/smoke-run/files/blob"
    compose exec -T db psql -U cerberus -d cerberus -q -v ON_ERROR_STOP=1 -c \
        "INSERT INTO settings (id, org_id, user_id, key, value)
         SELECT gen_random_uuid(), org_id, user_id, 'smoke.marker', to_jsonb('$PROJECT'::text)
         FROM memberships"
    head -c 65536 /dev/urandom >"$work_dir/blob"
    mkdir -p -- "$CERBERUS_DATA_DIR/$(dirname -- "$blob")"
    cp -- "$work_dir/blob" "$CERBERUS_DATA_DIR/$blob"
    before="$(users)"
    output="$(compose run --rm --no-deps -T api cerberus backup)"
    name="$(printf '%s\n' "$output" | sed -n 's|^The backup is in /data/backups/\(.*\)\.$|\1|p')"
    [ -n "$name" ] || fail "The backup gives no file name: $output"
    mv -- "$CERBERUS_DATA_DIR/backups/$name" "$work_dir/$name"
    compose down --timeout 10

    PROJECT="$CLEAN_PROJECT"
    export CERBERUS_DATA_DIR="$work_dir/data-clean"
    start_stack --build
    read_certificate "$work_dir/ca.crt"
    [ "$(users)" != "$before" ] || fail "The clean stack has the old user."
    expect "marker on the clean stack" "$(marker)" ""
    [ ! -e "$CERBERUS_DATA_DIR/$blob" ] || fail "The clean stack has the old blob."
    mkdir -p -- "$CERBERUS_DATA_DIR/backups"
    mv -- "$work_dir/$name" "$CERBERUS_DATA_DIR/backups/$name"
    compose stop api
    restore "$name"
    compose start api
    start_stack
    expect "marker after restore" "$(marker)" "$FIRST_PROJECT"
    cmp -- "$work_dir/blob" "$CERBERUS_DATA_DIR/$blob" || fail "The blob is different."
    expect "users after restore" "$(users)" "$before"
    expect "healthz after restore" "$(status_of "$HTTPS/healthz")" 200
    pass "A backup restores on a clean stack without --replace."

    compose stop api
    if output="$(restore "$name" 2>&1)"; then
        fail "A second restore without --replace runs."
    fi
    grep -q "The target has data" <<<"$output" || fail "Another error stops the restore: $output"
    expect "marker after the refusal" "$(marker)" "$FIRST_PROJECT"
    compose start api
    pass "A second restore without --replace is refused."
}

echo "Project $PROJECT, ports $HTTP_PORT and $HTTPS_PORT."
start_stack --build
read_certificate "$work_dir/ca.crt"
check_routes
check_certificate_authority
check_unknown_host
check_ports
check_hardening
check_state
check_restart
check_kill
check_clean_restore
echo "All compose checks pass."
