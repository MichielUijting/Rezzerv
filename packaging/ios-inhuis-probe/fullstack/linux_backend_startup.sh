#!/usr/bin/env bash
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_OS:-}" == Linux && "${IOS_CI_STARTUP_ONLY:-}" == true ]]
cd "$GITHUB_WORKSPACE"
umask 077
probe="$GITHUB_WORKSPACE/packaging/ios-inhuis-probe"
export PYTHONPATH="$GITHUB_WORKSPACE/backend"
export IOS_CI_TMP
IOS_CI_TMP=$(mktemp -d "$RUNNER_TEMP/inhuis-ios-runtime.XXXXXX")
IOS_CI_TMP=$(cd "$IOS_CI_TMP" && pwd -P)
shared="$IOS_CI_TMP"
export IOS_CI_PG_ADMIN_HOST=127.0.0.1
IOS_CI_PG_ADMIN_PASSWORD="${IOS_CI_BOOTSTRAP_PASSWORD:?}"
echo "::add-mask::$IOS_CI_PG_ADMIN_PASSWORD"
unset IOS_CI_BOOTSTRAP_PASSWORD
source "$probe/fullstack/backend_runtime.sh"
configure_ci_roles
prepare_ci_template
failed=0
for group in inventory kassa almost; do
    set +e
    (
        set -euo pipefail
        SECONDS=0
        export IOS_CI_GROUP="$group"
        export IOS_CI_TMP="$shared/group-$group"
        mkdir "$IOS_CI_TMP"
        backend_pid=""
        cleanup() {
            rc=$?
            trap - EXIT
            if [[ -n "$backend_pid" ]]; then
                kill "$backend_pid" 2>/dev/null || true
                wait "$backend_pid" 2>/dev/null || true
            fi
            if (( rc != 0 )); then
                python "$probe/fullstack/startup_diagnostics.py" "$IOS_CI_TMP/backend.log" "$IOS_CI_TMP/startup-diagnostic.txt" || true
            fi
            echo "INHUIS_IOS_LINUX_GROUP_EXIT group=$group code=$rc seconds=$SECONDS"
            exit "$rc"
        }
        trap cleanup EXIT
        clone_ci_database
        configure_group_storage
        check_group_boundary
        start_ci_backend
        test "$(pg_admin psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM maintenance_operations WHERE kind='startup' AND finished_at IS NULL")" = 0
        test "$(pg_admin psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM maintenance_operations WHERE kind='startup' AND finished_at IS NOT NULL")" -ge 1
        python "$probe/fullstack/prepare_fixtures.py"
        python "$probe/fullstack/linux_api_contract.py"
    )
    rc=$?
    set -e
    if (( rc != 0 )); then failed=1; fi
done
test "$failed" = 0
echo INHUIS_IOS_LINUX_BACKEND_STARTUP_AND_API_GREEN
