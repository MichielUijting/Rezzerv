#!/usr/bin/env bash
# Only disposable GitHub-hosted macOS CI. No PO laptop or production data.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_OS:-}" == macOS && -n "${RUNNER_TEMP:-}" ]]
cd "$GITHUB_WORKSPACE"
umask 077
SECONDS=0
probe="$GITHUB_WORKSPACE/packaging/ios-inhuis-probe"
export PYTHONPATH="$GITHUB_WORKSPACE/backend"
export PATH="$(brew --prefix postgresql@17)/bin:$PATH"
test -x "$(command -v initdb)"
export IOS_CI_TMP
IOS_CI_TMP=$(mktemp -d "$RUNNER_TEMP/inhuis-ios-runtime.XXXXXX")
IOS_CI_TMP=$(cd "$IOS_CI_TMP" && pwd -P)
shared="$IOS_CI_TMP"
evidence="$RUNNER_TEMP/inhuis-ios-fullstack-evidence"
mkdir -p "$evidence"
# A validated, ordered list; never evaluate shell strings from workflow inputs.
export IOS_CI_GROUPS_JSON="${IOS_CI_GROUPS_JSON:-}"
if [[ -z "$IOS_CI_GROUPS_JSON" ]]; then
    IOS_CI_GROUPS_JSON=$(python -c 'import json,os; print(json.dumps([os.environ.get("IOS_CI_GROUP","full")]))')
fi
groups=$(python - <<'PY'
import json,os
groups=json.loads(os.environ["IOS_CI_GROUPS_JSON"])
allowed={"account","shopping","inventory","kassa","almost","native"}
assert isinstance(groups,list) and groups and all(isinstance(g,str) for g in groups)
assert len(groups)==len(set(groups))
assert groups==["full"] or set(groups)<=allowed
print(" ".join(groups))
PY
)
cleanup_shared() {
    rc=$?
    trap - EXIT
    if [[ -f "$shared/pgdata/postmaster.pid" ]]; then
        pg_ctl -D "$shared/pgdata" -m fast -w stop || rc=1
    fi
    exit "$rc"
}
trap cleanup_shared EXIT
# Fresh, explicitly isolated local PostgreSQL with the official split-role initializer.
source "$probe/fullstack/backend_runtime.sh"
configure_ci_roles
bootstrap_password=$(openssl rand -hex 24)
echo "::add-mask::$bootstrap_password"
printf '%s\n' "$bootstrap_password" > "$IOS_CI_TMP/bootstrap-password"
initdb -D "$IOS_CI_TMP/pgdata" -U "$POSTGRES_USER" --auth-local=trust --auth-host=scram-sha-256 --pwfile="$IOS_CI_TMP/bootstrap-password"
pg_ctl -D "$IOS_CI_TMP/pgdata" -l "$IOS_CI_TMP/postgres.log" -o "-h 127.0.0.1 -p 15432 -k $IOS_CI_TMP" -w start
export IOS_CI_PG_ADMIN_HOST="$shared"
pg_admin createdb -U "$POSTGRES_USER" "$POSTGRES_DB"
prepare_ci_template
unset bootstrap_password
postgres_init_seconds=$SECONDS
# Prepare the simulator/CA once, but every group gets a fresh app container.
# Exercise the real software keyboard on this disposable macOS runner.
defaults write com.apple.iphonesimulator ConnectHardwareKeyboard -bool NO
# Trust only a new temporary CA in this disposable simulator. No ATS bypass.
cat > "$IOS_CI_TMP/ca.cnf" <<'CONF'
[req]
distinguished_name=dn
[dn]
[v3_ca]
basicConstraints=critical,CA:TRUE
keyUsage=critical,keyCertSign,cRLSign
subjectKeyIdentifier=hash
CONF
cat > "$IOS_CI_TMP/leaf.cnf" <<'CONF'
[req]
distinguished_name=dn
[dn]
[server]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=IP:127.0.0.1,DNS:localhost
CONF
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=Inhuis ephemeral simulator CA' -config "$IOS_CI_TMP/ca.cnf" -extensions v3_ca -keyout "$IOS_CI_TMP/ca.key" -out "$IOS_CI_TMP/ca.crt"
openssl req -newkey rsa:2048 -nodes -subj '/CN=127.0.0.1' -config "$IOS_CI_TMP/leaf.cnf" -keyout "$IOS_CI_TMP/server.key" -out "$IOS_CI_TMP/server.csr"
openssl x509 -req -days 1 -in "$IOS_CI_TMP/server.csr" -CA "$IOS_CI_TMP/ca.crt" -CAkey "$IOS_CI_TMP/ca.key" -CAcreateserial -extfile "$IOS_CI_TMP/leaf.cnf" -extensions server -out "$IOS_CI_TMP/server.crt"

export IOS_CI_DEVICE
IOS_CI_DEVICE=$(xcrun simctl list devices available -j | node -e 'let s="";process.stdin.on("data",x=>s+=x);process.stdin.on("end",()=>{const d=Object.entries(JSON.parse(s).devices).filter(([k])=>k.includes("iOS-26")).flatMap(([,v])=>v).find(x=>x.isAvailable&&x.name.startsWith("iPhone"));if(!d)process.exit(1);console.log(d.udid)})')
test -n "$IOS_CI_DEVICE"
xcrun simctl boot "$IOS_CI_DEVICE"
xcrun simctl bootstatus "$IOS_CI_DEVICE" -b
xcrun simctl keychain "$IOS_CI_DEVICE" add-root-cert "$IOS_CI_TMP/ca.crt"
simulator_prep_end_seconds=$SECONDS
# Generate a CI-only config in the disposable checkout; the committed app
# remains the offline probe. No remote host, arbitrary URL or retailer bridge.
cd "$probe"
APP_VERSION=$(node -p "require('./package.json').version")
test -n "$APP_VERSION"
# The shared build has only a public CI-loopback URL; no secrets or sessions.
# Native/full also generate a project to compile the real XCUITest target.
if [[ -z "${IOS_CI_PREBUILT_APP_ZIP:-}" || " $groups " == *" native "* || " $groups " == *" full "* ]]; then
    INHUIS_IOS_ENV=test INHUIS_IOS_TEST_SERVER_URL=https://127.0.0.1:18443 INHUIS_IOS_TEST_SERVER_HOST=127.0.0.1 INHUIS_IOS_CI_LOOPBACK=true node configure-test-server.mjs
    INHUIS_IOS_CI_LOOPBACK=true npm run build
    npx --no-install cap add ios --packagemanager SPM
    npx --no-install cap sync ios
    bash prepare-native-assets.sh
fi
if [[ -n "${IOS_CI_PREBUILT_APP_ZIP:-}" ]]; then
    test -f "$IOS_CI_PREBUILT_APP_ZIP"
    mkdir -p "$shared/verified-app"
    ditto -x -k "$IOS_CI_PREBUILT_APP_ZIP" "$shared/verified-app"
    app="$shared/verified-app/App.app"
else
    xcodebuild -project ios/App/App.xcodeproj -scheme App -configuration Debug -sdk iphonesimulator -destination 'generic/platform=iOS Simulator' -derivedDataPath "$shared/native" CODE_SIGNING_ALLOWED=NO MARKETING_VERSION="$APP_VERSION" CURRENT_PROJECT_VERSION="${GITHUB_RUN_NUMBER:-1}" build
    app="$shared/native/Build/Products/Debug-iphonesimulator/App.app"
fi
test -f "$app/Info.plist"
test "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$app/Info.plist")" = nl.inhuis.iosprobe
test "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$app/Info.plist")" = "$APP_VERSION"

shared_setup_seconds=$SECONDS
echo "INHUIS_IOS_SHARED_SETUP_SECONDS=$shared_setup_seconds"
echo "INHUIS_IOS_PHASE_SECONDS postgres=$postgres_init_seconds simulator_and_ca=$((simulator_prep_end_seconds-postgres_init_seconds)) app_prep=$((shared_setup_seconds-simulator_prep_end_seconds))"
run_group() (
    set -euo pipefail
    SECONDS=0
    export IOS_CI_GROUP="$1"
    export IOS_CI_TMP="$shared/group-$IOS_CI_GROUP"
    export IOS_CI_EVIDENCE="$evidence/$IOS_CI_GROUP"
    mkdir "$IOS_CI_TMP"
    mkdir -p "$IOS_CI_EVIDENCE"
    cd "$GITHUB_WORKSPACE"
    backend_pid=""
    proxy_pid=""
    database_ready_seconds=0
    backend_ready_seconds=0
    fixtures_ready_seconds=0
    https_ready_seconds=0
    functional_start=0
    active_phase=database
    phase_started=0
    group_cleanup() {
        rc=$?
        trap - EXIT
        xcrun simctl terminate "$IOS_CI_DEVICE" nl.inhuis.iosprobe 2>/dev/null || true
        if [[ -n "$proxy_pid" ]]; then kill "$proxy_pid" 2>/dev/null || true; wait "$proxy_pid" 2>/dev/null || true; fi
        if [[ -n "$backend_pid" ]]; then kill "$backend_pid" 2>/dev/null || true; wait "$backend_pid" 2>/dev/null || true; fi
        if (( rc != 0 )); then
            echo "INHUIS_IOS_FAILED_PHASE group=$IOS_CI_GROUP phase=$active_phase seconds=$((SECONDS-phase_started))"
            grep -E '^INHUIS_IOS_(BOOT_PHASE=(html|driver|fixture)|NATIVE_STAGE=[a-z-]+|API_RESULT scope=(inventory_write|kassa_write) status=[1-5][0-9][0-9])
            python "$probe/fullstack/startup_diagnostics.py" "$IOS_CI_TMP/backend.log" "$IOS_CI_EVIDENCE/backend-startup-diagnostic.txt" || true
            echo "iOS group $IOS_CI_GROUP failed; completed checkpoints:"
            cat "$IOS_CI_EVIDENCE/native-checkpoints.json" 2>/dev/null || true
            cat "$IOS_CI_EVIDENCE/native-stage-trace.txt" 2>/dev/null || true
            if [[ -f "$IOS_CI_TMP/failed" ]]; then cat "$IOS_CI_TMP/failed"; fi
        fi
        printf '{"group":"%s","exit_code":%d,"total_seconds":%d}\n' "$IOS_CI_GROUP" "$rc" "$SECONDS" > "$IOS_CI_EVIDENCE/group-result.json"
        printf '{"group":"%s","exit_code":%d,"database_seconds":%d,"backend_seconds":%d,"fixtures_seconds":%d,"https_seconds":%d,"simulator_install_seconds":%d,"functional_and_verify_seconds":%d,"total_seconds":%d}\n' \
            "$IOS_CI_GROUP" "$rc" "$database_ready_seconds" "$((backend_ready_seconds > database_ready_seconds ? backend_ready_seconds-database_ready_seconds : 0))" "$((fixtures_ready_seconds > backend_ready_seconds ? fixtures_ready_seconds-backend_ready_seconds : 0))" "$((https_ready_seconds > fixtures_ready_seconds ? https_ready_seconds-fixtures_ready_seconds : 0))" "$((functional_start > https_ready_seconds ? functional_start-https_ready_seconds : 0))" "$((functional_start > 0 ? SECONDS-functional_start : 0))" "$SECONDS" > "$IOS_CI_EVIDENCE/group-timing.json"
        exit "$rc"
    }
    trap group_cleanup EXIT
    # Only this CI cluster and its fixed test database are touched. Do not
    # force-drop active connections: a leak is an infrastructure failure.
    clone_ci_database
    database_ready_seconds=$SECONDS
    # Per-group storage and retailer encryption material; no cross-run cache.
    configure_group_storage
    ln -s "$shared/ca.crt" "$IOS_CI_TMP/ca.crt"
    ln -s "$shared/server.crt" "$IOS_CI_TMP/server.crt"
    ln -s "$shared/server.key" "$IOS_CI_TMP/server.key"
    # Clear browser storage and app data, not the simulator or trusted CA.
    xcrun simctl terminate "$IOS_CI_DEVICE" nl.inhuis.iosprobe 2>/dev/null || true
    xcrun simctl uninstall "$IOS_CI_DEVICE" nl.inhuis.iosprobe 2>/dev/null || true
    if xcrun simctl get_app_container "$IOS_CI_DEVICE" nl.inhuis.iosprobe >/dev/null 2>&1; then
        echo 'Failed to remove previous group app container'; exit 1
    fi
    check_group_boundary
    active_phase=backend
    phase_started=$SECONDS
    start_ci_backend
backend_ready_seconds=$SECONDS
active_phase=fixtures
phase_started=$SECONDS
python "$probe/fullstack/prepare_fixtures.py"
fixtures_ready_seconds=$SECONDS
active_phase=https
phase_started=$SECONDS

python "$probe/fullstack/serve.py" > "$IOS_CI_TMP/proxy.log" 2>&1 &
proxy_pid=$!
for i in $(seq 1 30); do
    if curl --silent --fail --cacert "$IOS_CI_TMP/ca.crt" https://127.0.0.1:18443/__ios_probe/health >/dev/null; then break; fi
    if [[ "$i" == 30 ]]; then echo 'Trusted HTTPS test server unavailable'; exit 1; fi
    sleep 1
done
# Assert that a live shop launch is denied before it reaches the backend.
test "$(curl --silent --output /dev/null --write-out '%{http_code}' --cacert "$IOS_CI_TMP/ca.crt" https://127.0.0.1:18443/api/receipts/retailers/ah/connect)" = 403
test "$(curl --silent --output /dev/null --write-out '%{http_code}' --cacert "$IOS_CI_TMP/ca.crt" -X POST https://127.0.0.1:18443/api/receipts/retailers/ah/connect)" = 403
https_ready_seconds=$SECONDS
active_phase=simulator_install
phase_started=$SECONDS

xcrun simctl install "$IOS_CI_DEVICE" "$app"
xcrun simctl launch --terminate-running-process "$IOS_CI_DEVICE" nl.inhuis.iosprobe
functional_start=$SECONDS
active_phase=functional_and_verify
phase_started=$SECONDS
# A stage that no longer advances is an actionable failure, not an eight-minute
# generic timeout. Never print the DOM, cookies or application API responses.
last_progress=""
unchanged_polls=0
for i in $(seq 1 240); do
    checkpoint_count=0
    if [[ -f "$IOS_CI_EVIDENCE/native-checkpoints.json" ]]; then
        checkpoint_count=$(wc -l < "$IOS_CI_EVIDENCE/native-checkpoints.json")
    fi
    current_progress="$(tail -n 1 "$IOS_CI_EVIDENCE/native-stage-trace.txt" 2>/dev/null || true):$checkpoint_count"
    if [[ "$current_progress" == "$last_progress" ]]; then
        unchanged_polls=$((unchanged_polls + 1))
    else
        last_progress="$current_progress"
        unchanged_polls=0
    fi
    if (( unchanged_polls >= 75 )); then
        echo "Native functional progress stalled after stage/checkpoint marker: $last_progress"
        xcrun simctl io "$IOS_CI_DEVICE" screenshot "$IOS_CI_EVIDENCE/native-stall.png" || true
        exit 1
    fi
    if [[ -f "$IOS_CI_TMP/failed" ]]; then echo 'Native test driver failed'; exit 1; fi
    if [[ -f "$IOS_CI_TMP/done" ]]; then break; fi
    kill -0 "$proxy_pid" 2>/dev/null || { echo 'HTTPS server stopped'; exit 1; }
    if [[ "$i" == 240 ]]; then echo 'Native checkpoint timeout'; exit 1; fi
    sleep 2
done
echo "INHUIS_IOS_GROUP_RUNTIME group=$IOS_CI_GROUP setup_s=$functional_start ui_s=$((SECONDS-functional_start))"
cat "$IOS_CI_TMP/proxy.log"
screens_full="01-login 02-registration 03-onboarding 04-login-after-logout 05-dashboard 06-voorraad 07-bijna-op 08-instellingen 09-winkelen 10-instellingen-opslaan 11-meer 12-gevulde-voorraad 13-artikeldetail 14-uitpakken 15-uitpakken-verwerkt 16-kassa-bonnen 17-kassa-regel 18-kassa-goedgekeurd 19-bijna-op-gevuld 20-bijna-op-herberekend 21-netwerk-herstel"
case "$IOS_CI_GROUP" in
  full) screenshots="$screens_full";;
  account) screenshots="01-login 02-registration 03-onboarding 04-login-after-logout 05-dashboard 06-voorraad 07-bijna-op 08-instellingen";;
  shopping) screenshots="09-winkelen 10-instellingen-opslaan 11-meer";;
  inventory) screenshots="12-gevulde-voorraad 13-artikeldetail 14-uitpakken 15-uitpakken-verwerkt";;
  kassa) screenshots="16-kassa-bonnen 17-kassa-regel 18-kassa-goedgekeurd";;
  almost) screenshots="19-bijna-op-gevuld 20-bijna-op-herberekend 21-netwerk-herstel";;
  native) screenshots="00-native-ready";;
esac
for name in $screenshots; do
    test -s "$IOS_CI_EVIDENCE/$name.png"
done
# Verify each group's own canonical PostgreSQL end state; no dependency
# on having successfully run another functional group on this runner.
cd "$GITHUB_WORKSPACE/backend"
if [[ "$IOS_CI_GROUP" == full || "$IOS_CI_GROUP" == account ]]; then
# Reuse the existing real PostgreSQL authority to prove persisted onboarding.
cd "$GITHUB_WORKSPACE/backend"
export L4_EMAIL L4_HOUSEHOLD_NAME
L4_EMAIL=$(python -c 'import json,os; print(json.load(open(os.environ["IOS_CI_TMP"]+"/fixture.json"))["email"])')
L4_HOUSEHOLD_NAME='Inhuis iOS CI test'
python tests/tp_ci_07_onboarding_verify.py verify | tee "$IOS_CI_EVIDENCE/postgresql-proof.txt"
grep -F 'P0_L4_01_POSTGRESQL_END_STATE_GREEN' "$IOS_CI_EVIDENCE/postgresql-proof.txt"
python - <<'PY'
from app.db import engine
from app.services.platform_feature_flag_service import is_platform_feature_enabled
with engine.begin() as conn:
    assert not is_platform_feature_enabled(conn, "retailer_auto_import")
    assert not is_platform_feature_enabled(conn, "external_product_search")
print("INHUIS_IOS_EXTERNAL_FEATURES_REMAIN_DISABLED_GREEN")
PY
fi
if [[ "$IOS_CI_GROUP" == full || "$IOS_CI_GROUP" == inventory ]]; then
python tests/p0_unpacking_fixture.py verify | tee "$IOS_CI_EVIDENCE/unpacking-proof.txt"
grep -F P0_UNPACKING_POSTGRESQL_GREEN "$IOS_CI_EVIDENCE/unpacking-proof.txt"
python - <<'PY' | tee "$IOS_CI_EVIDENCE/inventory-history-proof.txt"
from sqlalchemy import text
from app.db import engine
expected = {
  'Voorraad verhoogd via mobiel artikeldetail.': 1,
  'Voorraad verlaagd via mobiel artikeldetail.': 1,
  'Exact aantal aangepast via mobiel artikeldetail.': 2,
}
with engine.begin() as conn:
  rows = conn.execute(text("""
    SELECT note,COUNT(*) AS n FROM inventory_events
    WHERE household_id='p0-unpacking-household'
      AND household_article_id='canonical-day-bananas'
      AND note IN (:a,:b,:c)
    GROUP BY note
  """),{'a':list(expected)[0],'b':list(expected)[1],'c':list(expected)[2]}).mappings().all()
  actual={row['note']:int(row['n']) for row in rows}
  assert actual == expected, {'expected':expected,'actual':actual}
print('INHUIS_IOS_INVENTORY_HISTORY_POSTGRESQL_GREEN')
PY
grep -F INHUIS_IOS_INVENTORY_HISTORY_POSTGRESQL_GREEN "$IOS_CI_EVIDENCE/inventory-history-proof.txt"
fi
if [[ "$IOS_CI_GROUP" == full || "$IOS_CI_GROUP" == kassa ]]; then
export P0_KASSA_REVIEW_UNCERTAIN_LINE_ID
P0_KASSA_REVIEW_UNCERTAIN_LINE_ID=$(python -c 'import json,os; print(json.load(open(os.environ["IOS_CI_TMP"]+"/fixture.json"))["kassa"]["uncertain_line_id"])')
python tests/p0_kassa_review_fixture.py verify | tee "$IOS_CI_EVIDENCE/kassa-proof.txt"
grep -F P0_KASSA_REVIEW_POSTGRESQL_GREEN "$IOS_CI_EVIDENCE/kassa-proof.txt"
python - <<'PY'
from sqlalchemy import text
from app.db import engine
with engine.begin() as conn:
    items = conn.execute(text("""
        SELECT rtl.is_validated, rtl.quantity
        FROM receipt_table_lines rtl
        JOIN receipt_tables rt ON rt.id = rtl.receipt_table_id
        WHERE rt.id = 'f3-kassa-receipt-l4-review-financial'
          AND rtl.raw_label = 'Inhuis iOS synthetische kassaregel'
    """)).mappings().all()
    assert len(items) == 1 and bool(items[0]['is_validated']) and float(items[0]['quantity']) == 1, items
print('INHUIS_IOS_KASSA_MANUAL_LINE_POSTGRESQL_GREEN')
PY
fi
if [[ "$IOS_CI_GROUP" == full || "$IOS_CI_GROUP" == almost ]]; then
# Verify the canonical P0 almost-out historical replay using the actual
# production mobile-action note rather than the desktop browser-action note.
python - <<'PY' | tee "$IOS_CI_EVIDENCE/almost-out-proof.txt"
from decimal import Decimal
from sqlalchemy import text
from app.db import engine
import sys
sys.path.insert(0,'tests')
from p0_almost_out_recalculation_fixture import (
    HOUSEHOLD_ID, ARTICLE_ID, INVENTORY_ID,
    PURCHASE_EVENT_ID, CONSUME_EVENT_ID, TARGET_QUANTITY,
)
with engine.begin() as conn:
    stock = conn.execute(text("""
        SELECT aantal FROM inventory WHERE household_id=:h AND
        household_article_id=:a AND id=:i
    """), {'h':HOUSEHOLD_ID,'a':ARTICLE_ID,'i':INVENTORY_ID}).scalar_one()
    assert Decimal(str(stock)) == TARGET_QUANTITY
    rows = conn.execute(text("""
        SELECT id,event_type,source,note,old_quantity,new_quantity
        FROM inventory_events WHERE household_id=:h AND household_article_id=:a
        ORDER BY effective_at,event_priority,COALESCE(source_reference,''),
                 COALESCE(source_line_id,''),id
    """),{'h':HOUSEHOLD_ID,'a':ARTICLE_ID}).mappings().all()
    assert len(rows) == 3, rows
    correction,purchase,consume = rows
    assert correction['event_type'] == 'manual_adjustment'
    assert correction['source'] == 'manual_inventory_api'
    assert correction['note'] == 'Exact aantal aangepast via mobiel artikeldetail.'
    assert Decimal(str(correction['old_quantity'])) == 0
    assert Decimal(str(correction['new_quantity'])) == 3
    assert purchase['id'] == PURCHASE_EVENT_ID
    assert Decimal(str(purchase['old_quantity'])) == 3
    assert Decimal(str(purchase['new_quantity'])) == 6
    assert consume['id'] == CONSUME_EVENT_ID
    assert Decimal(str(consume['old_quantity'])) == 6
    assert Decimal(str(consume['new_quantity'])) == 4
print('INHUIS_IOS_ALMOST_OUT_CANONICAL_POSTGRESQL_GREEN')
PY
grep -F INHUIS_IOS_ALMOST_OUT_CANONICAL_POSTGRESQL_GREEN "$IOS_CI_EVIDENCE/almost-out-proof.txt"
fi
if [[ "$IOS_CI_GROUP" == full || "$IOS_CI_GROUP" == native ]]; then
# Now switch off the JavaScript driver in this temporary server and exercise
# native UI controls with XCTest against the SAME isolated, authenticated app.
touch "$IOS_CI_TMP/native-ui-mode"
gem list --installed --exact xcodeproj --version 1.27.0 >/dev/null ||
  gem install --user-install xcodeproj --version 1.27.0 --no-document
export IOS_CI_NATIVE_FIXTURE_SOURCE="$IOS_CI_TMP/NativeFixture.swift"
python - <<'PY'
import json, os
from pathlib import Path
fixture = json.loads((Path(os.environ['IOS_CI_TMP']) / 'fixture.json').read_text())['almost_out']
quantity = fixture['target_quantity'] if os.environ['IOS_CI_GROUP'] == 'full' else fixture['initial_quantity']
values = {'email': fixture['email'], 'password': fixture['password'], 'quantity': quantity}
assert all(isinstance(v, str) and v.isascii() and '\n' not in v and '\r' not in v for v in values.values())
Path(os.environ['IOS_CI_NATIVE_FIXTURE_SOURCE']).write_text('enum NativeFixture {\n' + ''.join('    static let '+k+' = '+json.dumps(v)+'\n' for k,v in values.items())+'}\n')
PY
ruby "$probe/fullstack/generate-xcuitest.rb"
xcodebuild test -project "$probe/ios/App/App.xcodeproj" -scheme InhuisNativeUITests \
  -destination "platform=iOS Simulator,id=$IOS_CI_DEVICE" \
  -derivedDataPath "$shared/native" \
  -resultBundlePath "$IOS_CI_EVIDENCE/native-physical-keyboard.xcresult" \
  CODE_SIGNING_ALLOWED=NO -parallel-testing-enabled NO \
  -only-testing:InhuisNativeUITests/InhuisNativeUITests/testNativeKeyboardAndSessionResume \
  | tee "$IOS_CI_EVIDENCE/native-xcuitest-output.txt"
grep -F '** TEST SUCCEEDED **' "$IOS_CI_EVIDENCE/native-xcuitest-output.txt"
echo INHUIS_IOS_NATIVE_XCUITEST_KEYBOARD_LIFECYCLE_GREEN
fi
echo "INHUIS_IOS_GROUP_GREEN group=$IOS_CI_GROUP elapsed_seconds=$SECONDS"
# group_cleanup always persists phase timing, including on a failing group.


)
# Independent group failures are recorded; a bad group does not cancel later
# groups. Each group runs with its own errexit/pipefail and isolated clone.
batch_failed=0
for group in $groups; do
    set +e
    run_group "$group"
    rc=$?
    set -e
    if (( rc != 0 )); then batch_failed=1; fi
    echo "INHUIS_IOS_GROUP_EXIT group=$group code=$rc"
done
export IOS_CI_SHARED_SETUP_SECONDS="$shared_setup_seconds"
export IOS_CI_BATCH_SECONDS="$SECONDS"
export IOS_CI_BATCH_EVIDENCE="$evidence"
python - <<'PY'
import json,os,subprocess
from pathlib import Path
root=Path(os.environ["IOS_CI_BATCH_EVIDENCE"])
selected=json.loads(os.environ["IOS_CI_GROUPS_JSON"])
carried=[]  # Carried groups are independently attested by the aggregate job.
allowed={"account","shopping","inventory","kassa","almost","native"}
assert isinstance(carried,list) and len(carried)==len(set(carried)) and set(carried)<=allowed and not set(carried)&set(selected)
results={}
for group in selected:
    path=root/group/"group-result.json"
    if not path.is_file():
        results[group]={"exit_code":1,"missing":True}
        continue
    result=json.loads(path.read_text())
    assert result["group"]==group and type(result["exit_code"]) is int
    results[group]=result
summary={"head":subprocess.check_output(["git","rev-parse","HEAD"],text=True,cwd=os.environ["GITHUB_WORKSPACE"]).strip(),
    "run_id":os.environ["GITHUB_RUN_ID"],"run_attempt":int(os.environ["GITHUB_RUN_ATTEMPT"]),
    "slot":int(os.environ["IOS_CI_RUNNER_SLOT"]),"selected":selected,"carried":carried,"results":results,
    "shared_setup_seconds":int(os.environ["IOS_CI_SHARED_SETUP_SECONDS"]),
    "batch_seconds":int(os.environ["IOS_CI_BATCH_SECONDS"]),
    "timings":{g:json.loads((root/g/"group-timing.json").read_text()) for g in selected
               if (root/g/"group-timing.json").is_file()}}
(root/"group-results.json").write_text(json.dumps(summary,indent=2)+"\n")
print("INHUIS_IOS_BATCH_SUMMARY",json.dumps(summary))
if any(r["exit_code"] for r in results.values()):
    raise SystemExit(1)
PY
test "$batch_failed" = 0
 "$IOS_CI_TMP/proxy.log" 2>/dev/null || true
            python "$probe/fullstack/startup_diagnostics.py" "$IOS_CI_TMP/backend.log" "$IOS_CI_EVIDENCE/backend-startup-diagnostic.txt" || true
            echo "iOS group $IOS_CI_GROUP failed; completed checkpoints:"
            cat "$IOS_CI_EVIDENCE/native-checkpoints.json" 2>/dev/null || true
            cat "$IOS_CI_EVIDENCE/native-stage-trace.txt" 2>/dev/null || true
            if [[ -f "$IOS_CI_TMP/failed" ]]; then cat "$IOS_CI_TMP/failed"; fi
        fi
        printf '{"group":"%s","exit_code":%d,"total_seconds":%d}\n' "$IOS_CI_GROUP" "$rc" "$SECONDS" > "$IOS_CI_EVIDENCE/group-result.json"
        printf '{"group":"%s","exit_code":%d,"database_seconds":%d,"backend_seconds":%d,"fixtures_seconds":%d,"https_seconds":%d,"simulator_install_seconds":%d,"functional_and_verify_seconds":%d,"total_seconds":%d}\n' \
            "$IOS_CI_GROUP" "$rc" "$database_ready_seconds" "$((backend_ready_seconds > database_ready_seconds ? backend_ready_seconds-database_ready_seconds : 0))" "$((fixtures_ready_seconds > backend_ready_seconds ? fixtures_ready_seconds-backend_ready_seconds : 0))" "$((https_ready_seconds > fixtures_ready_seconds ? https_ready_seconds-fixtures_ready_seconds : 0))" "$((functional_start > https_ready_seconds ? functional_start-https_ready_seconds : 0))" "$((functional_start > 0 ? SECONDS-functional_start : 0))" "$SECONDS" > "$IOS_CI_EVIDENCE/group-timing.json"
        exit "$rc"
    }
    trap group_cleanup EXIT
    # Only this CI cluster and its fixed test database are touched. Do not
    # force-drop active connections: a leak is an infrastructure failure.
    clone_ci_database
    database_ready_seconds=$SECONDS
    # Per-group storage and retailer encryption material; no cross-run cache.
    configure_group_storage
    ln -s "$shared/ca.crt" "$IOS_CI_TMP/ca.crt"
    ln -s "$shared/server.crt" "$IOS_CI_TMP/server.crt"
    ln -s "$shared/server.key" "$IOS_CI_TMP/server.key"
    # Clear browser storage and app data, not the simulator or trusted CA.
    xcrun simctl terminate "$IOS_CI_DEVICE" nl.inhuis.iosprobe 2>/dev/null || true
    xcrun simctl uninstall "$IOS_CI_DEVICE" nl.inhuis.iosprobe 2>/dev/null || true
    if xcrun simctl get_app_container "$IOS_CI_DEVICE" nl.inhuis.iosprobe >/dev/null 2>&1; then
        echo 'Failed to remove previous group app container'; exit 1
    fi
    check_group_boundary
    active_phase=backend
    phase_started=$SECONDS
    start_ci_backend
backend_ready_seconds=$SECONDS
active_phase=fixtures
phase_started=$SECONDS
python "$probe/fullstack/prepare_fixtures.py"
fixtures_ready_seconds=$SECONDS
active_phase=https
phase_started=$SECONDS

python "$probe/fullstack/serve.py" > "$IOS_CI_TMP/proxy.log" 2>&1 &
proxy_pid=$!
for i in $(seq 1 30); do
    if curl --silent --fail --cacert "$IOS_CI_TMP/ca.crt" https://127.0.0.1:18443/__ios_probe/health >/dev/null; then break; fi
    if [[ "$i" == 30 ]]; then echo 'Trusted HTTPS test server unavailable'; exit 1; fi
    sleep 1
done
# Assert that a live shop launch is denied before it reaches the backend.
test "$(curl --silent --output /dev/null --write-out '%{http_code}' --cacert "$IOS_CI_TMP/ca.crt" https://127.0.0.1:18443/api/receipts/retailers/ah/connect)" = 403
test "$(curl --silent --output /dev/null --write-out '%{http_code}' --cacert "$IOS_CI_TMP/ca.crt" -X POST https://127.0.0.1:18443/api/receipts/retailers/ah/connect)" = 403
https_ready_seconds=$SECONDS
active_phase=simulator_install
phase_started=$SECONDS

xcrun simctl install "$IOS_CI_DEVICE" "$app"
xcrun simctl launch --terminate-running-process "$IOS_CI_DEVICE" nl.inhuis.iosprobe
functional_start=$SECONDS
active_phase=functional_and_verify
phase_started=$SECONDS
# A stage that no longer advances is an actionable failure, not an eight-minute
# generic timeout. Never print the DOM, cookies or application API responses.
last_progress=""
unchanged_polls=0
for i in $(seq 1 240); do
    checkpoint_count=0
    if [[ -f "$IOS_CI_EVIDENCE/native-checkpoints.json" ]]; then
        checkpoint_count=$(wc -l < "$IOS_CI_EVIDENCE/native-checkpoints.json")
    fi
    current_progress="$(tail -n 1 "$IOS_CI_EVIDENCE/native-stage-trace.txt" 2>/dev/null || true):$checkpoint_count"
    if [[ "$current_progress" == "$last_progress" ]]; then
        unchanged_polls=$((unchanged_polls + 1))
    else
        last_progress="$current_progress"
        unchanged_polls=0
    fi
    if (( unchanged_polls >= 75 )); then
        echo "Native functional progress stalled after stage/checkpoint marker: $last_progress"
        xcrun simctl io "$IOS_CI_DEVICE" screenshot "$IOS_CI_EVIDENCE/native-stall.png" || true
        exit 1
    fi
    if [[ -f "$IOS_CI_TMP/failed" ]]; then echo 'Native test driver failed'; exit 1; fi
    if [[ -f "$IOS_CI_TMP/done" ]]; then break; fi
    kill -0 "$proxy_pid" 2>/dev/null || { echo 'HTTPS server stopped'; exit 1; }
    if [[ "$i" == 240 ]]; then echo 'Native checkpoint timeout'; exit 1; fi
    sleep 2
done
echo "INHUIS_IOS_GROUP_RUNTIME group=$IOS_CI_GROUP setup_s=$functional_start ui_s=$((SECONDS-functional_start))"
cat "$IOS_CI_TMP/proxy.log"
screens_full="01-login 02-registration 03-onboarding 04-login-after-logout 05-dashboard 06-voorraad 07-bijna-op 08-instellingen 09-winkelen 10-instellingen-opslaan 11-meer 12-gevulde-voorraad 13-artikeldetail 14-uitpakken 15-uitpakken-verwerkt 16-kassa-bonnen 17-kassa-regel 18-kassa-goedgekeurd 19-bijna-op-gevuld 20-bijna-op-herberekend 21-netwerk-herstel"
case "$IOS_CI_GROUP" in
  full) screenshots="$screens_full";;
  account) screenshots="01-login 02-registration 03-onboarding 04-login-after-logout 05-dashboard 06-voorraad 07-bijna-op 08-instellingen";;
  shopping) screenshots="09-winkelen 10-instellingen-opslaan 11-meer";;
  inventory) screenshots="12-gevulde-voorraad 13-artikeldetail 14-uitpakken 15-uitpakken-verwerkt";;
  kassa) screenshots="16-kassa-bonnen 17-kassa-regel 18-kassa-goedgekeurd";;
  almost) screenshots="19-bijna-op-gevuld 20-bijna-op-herberekend 21-netwerk-herstel";;
  native) screenshots="00-native-ready";;
esac
for name in $screenshots; do
    test -s "$IOS_CI_EVIDENCE/$name.png"
done
# Verify each group's own canonical PostgreSQL end state; no dependency
# on having successfully run another functional group on this runner.
cd "$GITHUB_WORKSPACE/backend"
if [[ "$IOS_CI_GROUP" == full || "$IOS_CI_GROUP" == account ]]; then
# Reuse the existing real PostgreSQL authority to prove persisted onboarding.
cd "$GITHUB_WORKSPACE/backend"
export L4_EMAIL L4_HOUSEHOLD_NAME
L4_EMAIL=$(python -c 'import json,os; print(json.load(open(os.environ["IOS_CI_TMP"]+"/fixture.json"))["email"])')
L4_HOUSEHOLD_NAME='Inhuis iOS CI test'
python tests/tp_ci_07_onboarding_verify.py verify | tee "$IOS_CI_EVIDENCE/postgresql-proof.txt"
grep -F 'P0_L4_01_POSTGRESQL_END_STATE_GREEN' "$IOS_CI_EVIDENCE/postgresql-proof.txt"
python - <<'PY'
from app.db import engine
from app.services.platform_feature_flag_service import is_platform_feature_enabled
with engine.begin() as conn:
    assert not is_platform_feature_enabled(conn, "retailer_auto_import")
    assert not is_platform_feature_enabled(conn, "external_product_search")
print("INHUIS_IOS_EXTERNAL_FEATURES_REMAIN_DISABLED_GREEN")
PY
fi
if [[ "$IOS_CI_GROUP" == full || "$IOS_CI_GROUP" == inventory ]]; then
python tests/p0_unpacking_fixture.py verify | tee "$IOS_CI_EVIDENCE/unpacking-proof.txt"
grep -F P0_UNPACKING_POSTGRESQL_GREEN "$IOS_CI_EVIDENCE/unpacking-proof.txt"
python - <<'PY' | tee "$IOS_CI_EVIDENCE/inventory-history-proof.txt"
from sqlalchemy import text
from app.db import engine
expected = {
  'Voorraad verhoogd via mobiel artikeldetail.': 1,
  'Voorraad verlaagd via mobiel artikeldetail.': 1,
  'Exact aantal aangepast via mobiel artikeldetail.': 2,
}
with engine.begin() as conn:
  rows = conn.execute(text("""
    SELECT note,COUNT(*) AS n FROM inventory_events
    WHERE household_id='p0-unpacking-household'
      AND household_article_id='canonical-day-bananas'
      AND note IN (:a,:b,:c)
    GROUP BY note
  """),{'a':list(expected)[0],'b':list(expected)[1],'c':list(expected)[2]}).mappings().all()
  actual={row['note']:int(row['n']) for row in rows}
  assert actual == expected, {'expected':expected,'actual':actual}
print('INHUIS_IOS_INVENTORY_HISTORY_POSTGRESQL_GREEN')
PY
grep -F INHUIS_IOS_INVENTORY_HISTORY_POSTGRESQL_GREEN "$IOS_CI_EVIDENCE/inventory-history-proof.txt"
fi
if [[ "$IOS_CI_GROUP" == full || "$IOS_CI_GROUP" == kassa ]]; then
export P0_KASSA_REVIEW_UNCERTAIN_LINE_ID
P0_KASSA_REVIEW_UNCERTAIN_LINE_ID=$(python -c 'import json,os; print(json.load(open(os.environ["IOS_CI_TMP"]+"/fixture.json"))["kassa"]["uncertain_line_id"])')
python tests/p0_kassa_review_fixture.py verify | tee "$IOS_CI_EVIDENCE/kassa-proof.txt"
grep -F P0_KASSA_REVIEW_POSTGRESQL_GREEN "$IOS_CI_EVIDENCE/kassa-proof.txt"
python - <<'PY'
from sqlalchemy import text
from app.db import engine
with engine.begin() as conn:
    items = conn.execute(text("""
        SELECT rtl.is_validated, rtl.quantity
        FROM receipt_table_lines rtl
        JOIN receipt_tables rt ON rt.id = rtl.receipt_table_id
        WHERE rt.id = 'f3-kassa-receipt-l4-review-financial'
          AND rtl.raw_label = 'Inhuis iOS synthetische kassaregel'
    """)).mappings().all()
    assert len(items) == 1 and bool(items[0]['is_validated']) and float(items[0]['quantity']) == 1, items
print('INHUIS_IOS_KASSA_MANUAL_LINE_POSTGRESQL_GREEN')
PY
fi
if [[ "$IOS_CI_GROUP" == full || "$IOS_CI_GROUP" == almost ]]; then
# Verify the canonical P0 almost-out historical replay using the actual
# production mobile-action note rather than the desktop browser-action note.
python - <<'PY' | tee "$IOS_CI_EVIDENCE/almost-out-proof.txt"
from decimal import Decimal
from sqlalchemy import text
from app.db import engine
import sys
sys.path.insert(0,'tests')
from p0_almost_out_recalculation_fixture import (
    HOUSEHOLD_ID, ARTICLE_ID, INVENTORY_ID,
    PURCHASE_EVENT_ID, CONSUME_EVENT_ID, TARGET_QUANTITY,
)
with engine.begin() as conn:
    stock = conn.execute(text("""
        SELECT aantal FROM inventory WHERE household_id=:h AND
        household_article_id=:a AND id=:i
    """), {'h':HOUSEHOLD_ID,'a':ARTICLE_ID,'i':INVENTORY_ID}).scalar_one()
    assert Decimal(str(stock)) == TARGET_QUANTITY
    rows = conn.execute(text("""
        SELECT id,event_type,source,note,old_quantity,new_quantity
        FROM inventory_events WHERE household_id=:h AND household_article_id=:a
        ORDER BY effective_at,event_priority,COALESCE(source_reference,''),
                 COALESCE(source_line_id,''),id
    """),{'h':HOUSEHOLD_ID,'a':ARTICLE_ID}).mappings().all()
    assert len(rows) == 3, rows
    correction,purchase,consume = rows
    assert correction['event_type'] == 'manual_adjustment'
    assert correction['source'] == 'manual_inventory_api'
    assert correction['note'] == 'Exact aantal aangepast via mobiel artikeldetail.'
    assert Decimal(str(correction['old_quantity'])) == 0
    assert Decimal(str(correction['new_quantity'])) == 3
    assert purchase['id'] == PURCHASE_EVENT_ID
    assert Decimal(str(purchase['old_quantity'])) == 3
    assert Decimal(str(purchase['new_quantity'])) == 6
    assert consume['id'] == CONSUME_EVENT_ID
    assert Decimal(str(consume['old_quantity'])) == 6
    assert Decimal(str(consume['new_quantity'])) == 4
print('INHUIS_IOS_ALMOST_OUT_CANONICAL_POSTGRESQL_GREEN')
PY
grep -F INHUIS_IOS_ALMOST_OUT_CANONICAL_POSTGRESQL_GREEN "$IOS_CI_EVIDENCE/almost-out-proof.txt"
fi
if [[ "$IOS_CI_GROUP" == full || "$IOS_CI_GROUP" == native ]]; then
# Now switch off the JavaScript driver in this temporary server and exercise
# native UI controls with XCTest against the SAME isolated, authenticated app.
touch "$IOS_CI_TMP/native-ui-mode"
gem list --installed --exact xcodeproj --version 1.27.0 >/dev/null ||
  gem install --user-install xcodeproj --version 1.27.0 --no-document
export IOS_CI_NATIVE_FIXTURE_SOURCE="$IOS_CI_TMP/NativeFixture.swift"
python - <<'PY'
import json, os
from pathlib import Path
fixture = json.loads((Path(os.environ['IOS_CI_TMP']) / 'fixture.json').read_text())['almost_out']
quantity = fixture['target_quantity'] if os.environ['IOS_CI_GROUP'] == 'full' else fixture['initial_quantity']
values = {'email': fixture['email'], 'password': fixture['password'], 'quantity': quantity}
assert all(isinstance(v, str) and v.isascii() and '\n' not in v and '\r' not in v for v in values.values())
Path(os.environ['IOS_CI_NATIVE_FIXTURE_SOURCE']).write_text('enum NativeFixture {\n' + ''.join('    static let '+k+' = '+json.dumps(v)+'\n' for k,v in values.items())+'}\n')
PY
ruby "$probe/fullstack/generate-xcuitest.rb"
xcodebuild test -project "$probe/ios/App/App.xcodeproj" -scheme InhuisNativeUITests \
  -destination "platform=iOS Simulator,id=$IOS_CI_DEVICE" \
  -derivedDataPath "$shared/native" \
  -resultBundlePath "$IOS_CI_EVIDENCE/native-physical-keyboard.xcresult" \
  CODE_SIGNING_ALLOWED=NO -parallel-testing-enabled NO \
  -only-testing:InhuisNativeUITests/InhuisNativeUITests/testNativeKeyboardAndSessionResume \
  | tee "$IOS_CI_EVIDENCE/native-xcuitest-output.txt"
grep -F '** TEST SUCCEEDED **' "$IOS_CI_EVIDENCE/native-xcuitest-output.txt"
echo INHUIS_IOS_NATIVE_XCUITEST_KEYBOARD_LIFECYCLE_GREEN
fi
echo "INHUIS_IOS_GROUP_GREEN group=$IOS_CI_GROUP elapsed_seconds=$SECONDS"
# group_cleanup always persists phase timing, including on a failing group.


)
# Independent group failures are recorded; a bad group does not cancel later
# groups. Each group runs with its own errexit/pipefail and isolated clone.
batch_failed=0
for group in $groups; do
    set +e
    run_group "$group"
    rc=$?
    set -e
    if (( rc != 0 )); then batch_failed=1; fi
    echo "INHUIS_IOS_GROUP_EXIT group=$group code=$rc"
done
export IOS_CI_SHARED_SETUP_SECONDS="$shared_setup_seconds"
export IOS_CI_BATCH_SECONDS="$SECONDS"
export IOS_CI_BATCH_EVIDENCE="$evidence"
python - <<'PY'
import json,os,subprocess
from pathlib import Path
root=Path(os.environ["IOS_CI_BATCH_EVIDENCE"])
selected=json.loads(os.environ["IOS_CI_GROUPS_JSON"])
carried=[]  # Carried groups are independently attested by the aggregate job.
allowed={"account","shopping","inventory","kassa","almost","native"}
assert isinstance(carried,list) and len(carried)==len(set(carried)) and set(carried)<=allowed and not set(carried)&set(selected)
results={}
for group in selected:
    path=root/group/"group-result.json"
    if not path.is_file():
        results[group]={"exit_code":1,"missing":True}
        continue
    result=json.loads(path.read_text())
    assert result["group"]==group and type(result["exit_code"]) is int
    results[group]=result
summary={"head":subprocess.check_output(["git","rev-parse","HEAD"],text=True,cwd=os.environ["GITHUB_WORKSPACE"]).strip(),
    "run_id":os.environ["GITHUB_RUN_ID"],"run_attempt":int(os.environ["GITHUB_RUN_ATTEMPT"]),
    "slot":int(os.environ["IOS_CI_RUNNER_SLOT"]),"selected":selected,"carried":carried,"results":results,
    "shared_setup_seconds":int(os.environ["IOS_CI_SHARED_SETUP_SECONDS"]),
    "batch_seconds":int(os.environ["IOS_CI_BATCH_SECONDS"]),
    "timings":{g:json.loads((root/g/"group-timing.json").read_text()) for g in selected
               if (root/g/"group-timing.json").is_file()}}
(root/"group-results.json").write_text(json.dumps(summary,indent=2)+"\n")
print("INHUIS_IOS_BATCH_SUMMARY",json.dumps(summary))
if any(r["exit_code"] for r in results.values()):
    raise SystemExit(1)
PY
test "$batch_failed" = 0
