#!/usr/bin/env bash
# Intent: Trust the local Cerberus CA on this computer, or remove that trust (story 8.10.3).
#
# Usage: bash scripts/trust-local-ca.sh [--remove] [--browsers-only]
#   --remove         Undo every change of this script.
#   --browsers-only  Do not change the Linux system store, so sudo is not necessary.
#                    macOS has no effect: the login keychain does not need sudo.
# Why: the script must run with the bash 3.2 of macOS, so it uses no arrays or mapfile.
set -euo pipefail

REPO_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
CA_NAME="Cerberus Local CA"
CA_IN_CONTAINER="/data/caddy/pki/authorities/local/root.crt"
SYSTEM_FILE_NAME="cerberus-local-ca.crt"
NSS_DELETE_COUNT_MAX=16
OS_NAME="$(uname -s)"

remove=false
browsers_only=false
temporary_cert=""

# Print the reason to stderr and stop.
fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

# Delete the temporary certificate file.
cleanup() {
    if [ -n "$temporary_cert" ]; then
        rm -f -- "$temporary_cert"
    fi
}

# Run docker compose on the project of this repository.
compose() {
    docker compose --project-directory "$REPO_DIR" -f "$REPO_DIR/docker-compose.yml" "$@"
}

# Print the data directory that compose uses.
#
# Functional: Reads CERBERUS_DATA_DIR from the shell or the `.env` file, else ~/.cerberus.
# Technical: `compose config --environment` prints the variables that compose interpolates.
#     Without Docker, only the shell variable counts.
data_dir() {
    local value
    value="$(compose config --environment 2>/dev/null |
        sed -n 's/^CERBERUS_DATA_DIR=//p')" || value=""
    value="${value:-${CERBERUS_DATA_DIR:-$HOME/.cerberus}}"
    # A `.env` file can hold a literal tilde, so match the character.
    # shellcheck disable=SC2088
    case "$value" in
        "~") value="$HOME" ;;
        "~/"*) value="$HOME/${value#"~/"}" ;;
        /*) ;;
        *) value="$REPO_DIR/$value" ;;
    esac
    printf '%s\n' "$value"
}

# Print each Firefox profile that has a certificate database.
#
# Functional: Covers the package, snap, and flatpak installs, and the macOS path.
# Technical: A profile is a directory with `cert9.db`.
firefox_profiles() {
    local root database
    for root in \
        "$HOME/.mozilla/firefox" \
        "$HOME/.config/mozilla/firefox" \
        "$HOME/snap/firefox/common/.mozilla/firefox" \
        "$HOME/.var/app/org.mozilla.firefox/.mozilla/firefox" \
        "$HOME/Library/Application Support/Firefox/Profiles"; do
        for database in "$root"/*/cert9.db; do
            if [ -f "$database" ]; then
                dirname -- "$database"
            fi
        done
    done
}

# Print each NSS database that a browser of this user reads.
#
# Functional: On Linux, ~/.pki/nssdb is in the list even before it exists, for Chrome.
# Technical: macOS Chrome and Safari use the keychain, so only Firefox profiles remain there.
nss_databases() {
    local database
    if [ "$OS_NAME" = "Linux" ]; then
        printf '%s\n' "$HOME/.pki/nssdb"
        for database in \
            "$HOME/.local/share/pki/nssdb" \
            "$HOME/snap/chromium/current/.pki/nssdb"; do
            if [ -d "$database" ]; then
                printf '%s\n' "$database"
            fi
        done
    fi
    firefox_profiles
}

# Print the system store file of this Linux, or nothing when the store is unknown.
system_store_file() {
    if command -v update-ca-certificates >/dev/null; then
        printf '/usr/local/share/ca-certificates/%s\n' "$SYSTEM_FILE_NAME"
    elif command -v update-ca-trust >/dev/null; then
        printf '/etc/pki/ca-trust/source/anchors/%s\n' "$SYSTEM_FILE_NAME"
    fi
}

# Run one command as root.
as_root() {
    if [ "$(id -u)" -eq 0 ]; then
        "$@"
    else
        sudo "$@"
    fi
}

# Build the Linux system store again from its files.
refresh_system_store() {
    if command -v update-ca-certificates >/dev/null; then
        as_root update-ca-certificates --fresh >/dev/null
    else
        as_root update-ca-trust extract
    fi
}

# Delete the CA from one NSS database.
#
# Functional: Does nothing when the database does not have the CA.
# Technical: `certutil -D` deletes one entry of the name for each call.
# Limits: 16 entries of the same name.
nss_delete() {
    local database="$1" count=0
    while [ "$count" -lt "$NSS_DELETE_COUNT_MAX" ] &&
        certutil -L -d "sql:$database" -n "$CA_NAME" >/dev/null 2>&1; do
        certutil -D -d "sql:$database" -n "$CA_NAME"
        count=$((count + 1))
    done
}

# Add the CA to one NSS database, as an authority for web sites.
#
# Functional: Makes the database when it is not there. An older Cerberus CA goes away first.
# Technical: Trust flags `C,,` trust the CA for TLS servers only.
nss_add() {
    local database="$1" cert="$2"
    if [ ! -f "$database/cert9.db" ]; then
        (umask 077 && mkdir -p -- "$database")
        certutil -N --empty-password -d "sql:$database"
    fi
    nss_delete "$database"
    certutil -A -d "sql:$database" -n "$CA_NAME" -t "C,," -i "$cert"
}

# Stop before any change when certutil is necessary and missing.
#
# Functional: Names the package to install.
# Technical: macOS needs certutil only for a Firefox profile.
require_certutil() {
    if command -v certutil >/dev/null; then
        return
    fi
    if [ "$OS_NAME" = "Linux" ]; then
        fail "certutil is missing. Install libnss3-tools (Debian, Ubuntu) or nss-tools" \
            "(Fedora). Then run this script again. The script changed nothing."
    fi
    if [ -n "$(firefox_profiles)" ]; then
        fail "certutil is missing. Install it with: brew install nss." \
            "Then run this script again. The script changed nothing."
    fi
}

# Copy the root certificate of the running caddy container to a temporary file.
#
# Functional: Stops when the stack does not run or the file is not one certificate.
# Technical: `compose cp` writes a tar stream to stdout, so the Docker CLI needs no access
#     to the target directory (the Docker snap has none for /tmp).
# Errors: exit 1 (no container, or a bad file).
fetch_certificate() {
    temporary_cert="$(mktemp)"
    compose cp "caddy:$CA_IN_CONTAINER" - | tar -xOf - >"$temporary_cert" ||
        fail "Cannot read the certificate. Start Cerberus first: docker compose up --wait"
    grep -q "BEGIN CERTIFICATE" "$temporary_cert" || fail "The file is not a certificate."
    if grep -q "PRIVATE KEY" "$temporary_cert"; then
        fail "The file holds a private key. The script stops."
    fi
}

# Trust the certificate in each store.
#
# Functional: Prints the fingerprint and each change before it makes the change. Safe to run again.
# Technical: Saves the certificate in the data directory, then writes NSS, system, or keychain.
# Errors: exit 1 (unknown system store, or a store command fails).
add_trust() {
    local data cert store="" database
    if [ "$OS_NAME" = "Linux" ] && [ "$browsers_only" = false ]; then
        store="$(system_store_file)"
        [ -n "$store" ] || fail "This system store is unknown. Use --browsers-only."
    fi
    fetch_certificate
    data="$(data_dir)"
    cert="$data/certs/cerberus-ca.crt"

    openssl x509 -in "$temporary_cert" -noout -fingerprint -sha256
    echo "This script makes these changes:"
    echo "  save the certificate: $cert"
    while IFS= read -r database; do
        [ -z "$database" ] || echo "  trust it in the browser database: $database"
    done <<<"$(nss_databases)"
    [ -z "$store" ] || echo "  trust it in the system store (sudo): $store"
    [ "$OS_NAME" != "Darwin" ] || echo "  trust it in the login keychain."

    mkdir -p -- "$data/certs"
    cp -- "$temporary_cert" "$cert"
    chmod 0644 "$cert"
    while IFS= read -r database; do
        [ -z "$database" ] || nss_add "$database" "$cert"
    done <<<"$(nss_databases)"
    if [ -n "$store" ]; then
        as_root cp -- "$cert" "$store"
        as_root chmod 0644 "$store"
        refresh_system_store
    fi
    if [ "$OS_NAME" = "Darwin" ]; then
        security add-trusted-cert -r trustRoot \
            -k "$HOME/Library/Keychains/login.keychain-db" "$cert"
    fi
    echo "Done. Close and open the browser, then go to https://cerberus.localhost"
}

# Delete the CA from the macOS login keychain.
remove_from_keychain() {
    local keychain="$HOME/Library/Keychains/login.keychain-db" hash
    for hash in $(security find-certificate -a -c "$CA_NAME" -Z "$keychain" 2>/dev/null |
        awk '/SHA-1 hash:/ {print $3}'); do
        security delete-certificate -t -Z "$hash" "$keychain"
    done
}

# Undo each change of `add_trust`.
#
# Functional: Works while the stack does not run. Safe to run again.
# Technical: Finds each entry by its fixed name, not by the certificate file.
# Errors: exit 1 (a store command fails).
remove_trust() {
    local database store
    while IFS= read -r database; do
        if [ -f "$database/cert9.db" ]; then
            nss_delete "$database"
            echo "Removed from the browser database: $database"
        fi
    done <<<"$(command -v certutil >/dev/null && nss_databases)"
    if [ "$OS_NAME" = "Linux" ] && [ "$browsers_only" = false ]; then
        store="$(system_store_file)"
        if [ -n "$store" ] && [ -e "$store" ]; then
            as_root rm -f -- "$store"
            refresh_system_store
            echo "Removed from the system store: $store"
        fi
    fi
    if [ "$OS_NAME" = "Darwin" ]; then
        remove_from_keychain
        echo "Removed from the login keychain."
    fi
    rm -f -- "$(data_dir)/certs/cerberus-ca.crt"
    echo "Done. Close and open the browser."
}

# Read the options, check the tools, then add or remove the trust.
#
# Functional: Refuses `sudo bash ...`, because HOME would then be the home of root.
# Technical: The script calls sudo itself, only for the system store.
# Errors: exit 1 (unknown option, unknown system, or a missing tool).
main() {
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --remove) remove=true ;;
            --browsers-only) browsers_only=true ;;
            *) fail "Unknown option: $1. Use --remove or --browsers-only." ;;
        esac
        shift
    done
    case "$OS_NAME" in
        Linux | Darwin) ;;
        *) fail "This script supports Linux and macOS only." ;;
    esac
    if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ]; then
        fail "Run this script without sudo. It asks for sudo when it is necessary."
    fi
    command -v openssl >/dev/null || fail "openssl is missing. Install it."
    require_certutil
    trap cleanup EXIT
    if [ "$remove" = true ]; then
        remove_trust
    else
        add_trust
    fi
}

main "$@"
