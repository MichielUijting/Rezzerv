#!/usr/bin/env bash
# Only sourced by the disposable GitHub macOS/Linux CI runners.
assert_ci_runtime() {
    [[ "${GITHUB_ACTIONS:-}" == true && -n "${RUNNER_TEMP:-}" && -n "${GITHUB_WORKSPACE:-}" ]] || return 1
    [[ "${RUNNER_OS:-}" == macOS || ( "${RUNNER_OS:-}" == Linux && "${IOS_CI_STARTUP_ONLY:-}" == true ) ]] || return 1
    local ci_temp_root
    ci_temp_root=$(cd "$RUNNER_TEMP" && pwd -P) || return 1
    case "${IOS_CI_TMP:-}" in
        "$ci_temp_root"/inhuis-ios-runtime.*) ;;
        *) echo "Refusing unexpected CI temporary directory"; return 1;;
    esac
}
configure_ci_roles() {
    assert_ci_runtime || return 1
    export POSTGRES_USER=ios_ci_bootstrap POSTGRES_DB=inhuis_ios_ci
    export REZZERV_POSTGRES_MIGRATION_USER=rezzerv_migrator REZZERV_POSTGRES_RUNTIME_USER=rezzerv_app
    export REZZERV_POSTGRES_MIGRATION_PASSWORD REZZERV_POSTGRES_RUNTIME_PASSWORD
    REZZERV_POSTGRES_MIGRATION_PASSWORD=$(openssl rand -hex 24)
    REZZERV_POSTGRES_RUNTIME_PASSWORD=$(openssl rand -hex 24)
    for value in "$REZZERV_POSTGRES_MIGRATION_PASSWORD" "$REZZERV_POSTGRES_RUNTIME_PASSWORD"; do
        echo "::add-mask::$value"
    done
}
pg_admin() {
    assert_ci_runtime || return 1
    [[ "${IOS_CI_PG_ADMIN_HOST:-}" == "$shared" || ( "${RUNNER_OS:-}" == Linux && "${IOS_CI_PG_ADMIN_HOST:-}" == 127.0.0.1 ) ]] || return 1
    PGHOST="$IOS_CI_PG_ADMIN_HOST" PGPORT=15432 PGPASSWORD="${IOS_CI_PG_ADMIN_PASSWORD:-}" "$@"
}
prepare_ci_template() {
    assert_ci_runtime || return 1
    pg_admin sh docker/postgresql/init-roles.sh
    export DATABASE_URL="postgresql://rezzerv_app:$REZZERV_POSTGRES_RUNTIME_PASSWORD@127.0.0.1:15432/inhuis_ios_ci"
    export MIGRATION_DATABASE_URL="postgresql://rezzerv_migrator:$REZZERV_POSTGRES_MIGRATION_PASSWORD@127.0.0.1:15432/inhuis_ios_ci"
    export DATABASE_SSLMODE=disable MIGRATION_DATABASE_SSLMODE=disable REZZERV_DATASTORE_POLICY=postgresql-only
    # The canonical session entrypoint requires household 0 on a fresh CI database.
    # Only this disposable GitHub test runner may enable the existing fixture switch.
    export REZZERV_ENV=test REZZERV_SESSION_COOKIE_SECURE=true REZZERV_PROVISION_TEST_HOUSEHOLD_ZERO=true
    export REZZERV_EMAIL_ENABLED=false REZZERV_RESEND_API_KEY="" REZZERV_GMAIL_CLIENT_ID="" REZZERV_GMAIL_CLIENT_SECRET=""
    export REZZERV_APP_BASE_URL=https://127.0.0.1:18443
    export REZZERV_RECEIPT_STARTUP_REMBG_WARMUP=false REZZERV_RECEIPT_STARTUP_PADDLE_WARMUP=false REZZERV_RECEIPT_STARTUP_OCR_WARMUP=false
    # Mirror the canonical independent raw/sources/debug storage trees.
    export RECEIPT_STORAGE_ROOT="$IOS_CI_TMP/receipts/raw"
    export RETAILER_RECEIPT_STORAGE_ROOT="$IOS_CI_TMP/retailer-receipts/raw"
    mkdir -p "$RECEIPT_STORAGE_ROOT" "$RETAILER_RECEIPT_STORAGE_ROOT"
    # Check the actual application storage authority before starting the backend.
    python - <<'PY'
from app.services.consumer_account_file_deletion_service import _root, _category_roots
roots = [path for _, path in _category_roots(_root())]
assert len(roots) == 6 and len(set(roots)) == 6
assert all(a not in b.parents for a in roots for b in roots if a != b)
print("INHUIS_IOS_RECEIPT_STORAGE_BOUNDARY_GREEN")
PY
    export REZZERV_RETAILER_ACCOUNT_KEY_PATH="$IOS_CI_TMP/retailer.key"
    export REZZERV_RETAILER_ACCOUNT_KEY="" REZZERV_GS1_MPM_SHARE_API_KEY="" REZZERV_IN_HUIS_DEMO_SCANNER_API_KEY=""
    export REZZERV_SUPERGEBRUIKER_PASSWORD
    REZZERV_SUPERGEBRUIKER_PASSWORD=$(openssl rand -hex 24)
    echo "::add-mask::$REZZERV_SUPERGEBRUIKER_PASSWORD"
    (
        cd backend
        python -m app.schema_migration_preflight
        unset MIGRATION_DATABASE_URL REZZERV_POSTGRES_MIGRATION_PASSWORD
        python tests/tp_ci_07_onboarding_verify.py boundary
        python - <<'PY'
from app.db import engine
from app.services.platform_feature_flag_service import set_platform_feature_flag, is_platform_feature_enabled
with engine.begin() as conn:
    for flag in ("retailer_auto_import", "external_product_search"):
        set_platform_feature_flag(conn, flag, enabled=False, updated_by="ios-ci")
        assert not is_platform_feature_enabled(conn, flag)
print("INHUIS_IOS_EXTERNAL_FEATURES_DISABLED_GREEN")
PY
    )
    unset MIGRATION_DATABASE_URL REZZERV_POSTGRES_MIGRATION_PASSWORD REZZERV_POSTGRES_RUNTIME_PASSWORD

    # Migrate exactly once on the disposable cluster. Clone a clean, pre-fixture
    # template for each selected group; no database/session state crosses groups.
    # Both administrative commands explicitly target the socket inside mktemp.
    pg_admin createdb -U "$POSTGRES_USER" -T "$POSTGRES_DB" inhuis_ios_template
}
clone_ci_database() {
    assert_ci_runtime || return 1
    pg_admin dropdb -U "$POSTGRES_USER" --if-exists "$POSTGRES_DB"
    pg_admin createdb -U "$POSTGRES_USER" -T inhuis_ios_template "$POSTGRES_DB"
    pg_admin psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -c 'GRANT CONNECT ON DATABASE inhuis_ios_ci TO rezzerv_app, rezzerv_migrator'
}
configure_group_storage() {
    assert_ci_runtime || return 1
    export RECEIPT_STORAGE_ROOT="$IOS_CI_TMP/receipts/raw"
    export RETAILER_RECEIPT_STORAGE_ROOT="$IOS_CI_TMP/retailer-receipts/raw"
    export REZZERV_RETAILER_ACCOUNT_KEY_PATH="$IOS_CI_TMP/retailer.key"
    mkdir -p "$RECEIPT_STORAGE_ROOT" "$RETAILER_RECEIPT_STORAGE_ROOT"
}
check_group_boundary() {
    (
        cd "$GITHUB_WORKSPACE/backend"
        python tests/tp_ci_07_onboarding_verify.py boundary
    )
}
start_ci_backend() {
    assert_ci_runtime || return 1
    python -u "$probe/fullstack/run_backend.py" > "$IOS_CI_TMP/backend.log" 2>&1 &
    backend_pid=$!
    # Bound each loopback request and the total health wait. Distinguish an
    # unavailable listener from a live HTTP response without logging its body.
    local started=$SECONDS status=000 curl_rc=0
    while (( SECONDS - started < 240 )); do
        curl_rc=0
        status=$(curl --noproxy '*' --silent --connect-timeout 2 --max-time 5 \
            --output "$IOS_CI_TMP/health.json" --write-out '%{http_code}' \
            http://127.0.0.1:18000/api/health) || curl_rc=$?
        if [[ "$curl_rc" == 0 && "$status" == 200 ]]; then
            python -c 'import json,sys; assert json.load(open(sys.argv[1])).get("datastore") == "postgresql", "Unexpected health datastore"' "$IOS_CI_TMP/health.json" || return 1
            echo "INHUIS_IOS_BACKEND_HEALTH_GREEN seconds=$((SECONDS-started))"
            return 0
        fi
        kill -0 "$backend_pid" 2>/dev/null || { echo "Backend exited before health curl_rc=$curl_rc http=$status"; return 1; }
        sleep 2
    done
    echo "Backend health timeout curl_rc=$curl_rc http=$status seconds=$((SECONDS-started))"
    # Registration precedes this exact marker. Request a final structural
    # snapshot, even if a startup handler has cancelled the periodic timer.
    if grep -Fxq 'INHUIS_IOS_BACKEND_STARTUP_STAGE=import' "$IOS_CI_TMP/backend.log" &&
        backend_job_active; then
        kill -USR1 "$backend_pid" 2>/dev/null || true
        sleep 1
    fi
    return 1
}
# Only signal the background child owned by this shell; no process-name or
# port-based discovery. Include suspended children to avoid blocking wait.
backend_job_active() {
    [[ -n "${backend_pid:-}" ]] || return 1
    local child
    for child in $(jobs -pr; jobs -ps); do
        [[ "$child" == "$backend_pid" ]] && return 0
    done
    return 1
}
stop_ci_backend() {
    [[ -n "${backend_pid:-}" ]] || return 0
    assert_ci_runtime || return 1
    if ! backend_job_active; then
        wait "$backend_pid" 2>/dev/null || true
        backend_pid=""
        return 0
    fi
    kill -TERM "$backend_pid" 2>/dev/null || true
    local i
    for i in 1 2 3 4 5; do
        if ! backend_job_active; then
            wait "$backend_pid" 2>/dev/null || true
            backend_pid=""
            return 0
        fi
        sleep 1
    done
    if backend_job_active; then
        echo "INHUIS_IOS_BACKEND_SHUTDOWN_FORCED"
        kill -KILL "$backend_pid" 2>/dev/null || true
        for i in 1 2 3 4 5; do
            if ! backend_job_active; then
                wait "$backend_pid" 2>/dev/null || true
                backend_pid=""
                return 1
            fi
            sleep 1
        done
        # Never turn a failed startup into an unbounded wait.
        echo "INHUIS_IOS_BACKEND_SHUTDOWN_INCOMPLETE"
        return 1
    fi
    wait "$backend_pid" 2>/dev/null || true
    backend_pid=""
}
# Uses the already prepared real test cluster, no UI or functional evidence.
run_macos_startup_smoke() {
    export IOS_CI_TMP="$shared/group-startup"
    mkdir "$IOS_CI_TMP"
    clone_ci_database
    configure_group_storage
    check_group_boundary
    if ! start_ci_backend; then
        python "$probe/fullstack/startup_diagnostics.py" "$IOS_CI_TMP/backend.log" "$RUNNER_TEMP/inhuis-ios-backend-startup-diagnostic.txt"
        return 1
    fi
    # PR763 diagnostic branch only: same disposable backend, no simulator or
    # functional proof. Run the existing Native fixture and concurrent reads.
    if [[ "${IOS_CI_POSTGRES_DIAGNOSTIC:-}" == true ]]; then
        export IOS_CI_GROUP=native
        export IOS_CI_DIAGNOSTIC_BACKEND_PID="$backend_pid"
        python "$probe/fullstack/prepare_fixtures.py"
        python "$probe/fullstack/diagnose_postgres_concurrency.py"
    fi
}
