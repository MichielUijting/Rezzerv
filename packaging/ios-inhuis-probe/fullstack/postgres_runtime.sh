#!/usr/bin/env bash
# CI-only PostgreSQL 17 binaries, identical on each disposable macOS runner.
# No Homebrew source builds, global installations, services or existing data.
set -euo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_OS:-}" == macOS && -d "${RUNNER_TEMP:-}" ]]
mode="${1:?expected prepare or install}"
[[ "$mode" == prepare || "$mode" == install ]]
root="$RUNNER_TEMP/inhuis-ios-postgresql-17"
archive="$root/Postgres-2.9.7-17.dmg"
url='https://github.com/PostgresApp/PostgresApp/releases/download/v2.9.7/Postgres-2.9.7-17.dmg'
# Digest published by the upstream GitHub release API for this exact asset.
digest=e1f45cf63f2dfc4120e9ef3caae7ffe70dade56d54b9f0e00235dce347f847c9
if [[ "$mode" == prepare ]]; then
    mkdir -p "$root"
    curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
        --connect-timeout 15 --max-time 180 --retry 2 "$url" -o "$archive"
fi
test -f "$archive"
printf '%s  %s\n' "$digest" "$archive" | shasum -a 256 -c -
mount=$(mktemp -d "$RUNNER_TEMP/inhuis-pg-mount.XXXXXX")
app="$RUNNER_TEMP/inhuis-ios-postgres-app/Postgres.app"
bin="$app/Contents/Versions/17/bin"
mounted=false
smoke=''
cleanup() {
    rc=$?
    trap - EXIT
    if [[ -n "$smoke" && -f "$smoke/data/postmaster.pid" ]]; then
        "$bin/pg_ctl" -D "$smoke/data" -m fast -w -t 25 stop || rc=1
    fi
    if [[ "$mounted" == true ]]; then
        hdiutil detach "$mount" || rc=1
    fi
    exit "$rc"
}
trap cleanup EXIT
test ! -e "$app"
hdiutil attach -readonly -nobrowse -noautoopen -mountpoint "$mount" "$archive"
mounted=true
test -d "$mount/Postgres.app/Contents/Versions/17"
mkdir -p "$(dirname "$app")"
ditto "$mount/Postgres.app" "$app"
hdiutil detach "$mount"
mounted=false
for name in postgres initdb pg_ctl psql createdb dropdb; do
    test -x "$bin/$name"
    lipo "$bin/$name" -verify_arch "$(uname -m)"
done
case "$("$bin/postgres" --version)" in
    'postgres (PostgreSQL) 17.12'|'postgres (PostgreSQL) 17.12 '*) ;;
    *) echo 'Unexpected PostgreSQL version'; exit 1;;
esac
if [[ "$mode" == prepare ]]; then
    # Verify an actual local database from this exact release, before any
    # functional shard is created. The smoke cluster is socket-only and never
    # part of the shared artifact.
    smoke=$(mktemp -d "$RUNNER_TEMP/inhuis-pg-smoke.XXXXXX")
    "$bin/initdb" -D "$smoke/data" -U ios_ci_bootstrap --auth=trust --encoding=UTF8 --locale=en_US.UTF-8
    "$bin/pg_ctl" -D "$smoke/data" -l "$smoke/postgres.log" -o "-h '' -p 15433 -k '$smoke'" -w -t 25 start
    test "$("$bin/psql" -X -h "$smoke" -p 15433 -U ios_ci_bootstrap -d postgres -Atqc 'SHOW server_version_num')" = 170012
    test "$("$bin/psql" -X -h "$smoke" -p 15433 -U ios_ci_bootstrap -d postgres -Atqc 'SELECT 1')" = 1
    "$bin/pg_ctl" -D "$smoke/data" -m fast -w -t 25 stop
    echo "INHUIS_IOS_POSTGRES_RUNTIME_GREEN version=17.12 arch=$(uname -m)"
fi
printf 'IOS_CI_POSTGRES_BIN=%s\n' "$bin" >> "${GITHUB_ENV:?GitHub Actions environment required}"
printf '%s\n' "$bin" >> "${GITHUB_PATH:?GitHub Actions path required}"
