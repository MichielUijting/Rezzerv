"""Cheap contract tests for code embedded in the shared iOS runner."""
from pathlib import Path
import re
import subprocess
import signal
import tempfile
import os
import unittest

RUNNER = Path(__file__).with_name("run.sh")

class SharedRunnerTests(unittest.TestCase):
    def test_bash_and_embedded_python_syntax(self):
        count = 0
        for path in (RUNNER, RUNNER.with_name("backend_runtime.sh"), RUNNER.with_name("linux_backend_startup.sh")):
            source = path.read_text()
            subprocess.run(["bash", "-n", str(path)], check=True)
            fragments = re.findall(r"<<'PY'[^\n]*\n(.*?)\nPY(?:\n|$)", source, re.S)
            for i, fragment in enumerate(fragments):
                compile(fragment, f"{path.name} python block {i+1}", "exec")
            count += len(fragments)
        self.assertGreaterEqual(count, 9)
        compile(RUNNER.with_name("prepare_fixtures.py").read_text(), "prepare_fixtures.py", "exec")

    def test_independent_failures_do_not_cancel_later_groups(self):
        source=RUNNER.read_text()
        begin=source.index("batch_failed=0\n")
        end=source.index("export IOS_CI_SHARED_SETUP_SECONDS",begin)
        script="""set -euo pipefail
groups='account shopping inventory'
run_group() (
  set -euo pipefail
  echo "started=$1"
  if [[ "$1" == shopping ]]; then false; fi
  echo "finished=$1"
)
"""+source[begin:end]+'test "$batch_failed" = 1\n'
        result=subprocess.run(["bash","-c",script],capture_output=True,text=True,check=True)
        self.assertIn("INHUIS_IOS_GROUP_EXIT group=shopping code=1",result.stdout)
        self.assertNotIn("finished=shopping",result.stdout)
        self.assertIn("finished=inventory",result.stdout)

    def test_cold_launch_retry_is_bounded_and_pre_driver_only(self):
        source = RUNNER.read_text()
        block = source.split('cold_launch_retried=0', 1)[1].split('checkpoint_count=0', 1)[0]
        self.assertNotIn('"$IOS_CI_GROUP" == almost', block)
        self.assertIn('"$cold_launch_retried" == 0', block)
        self.assertIn("! grep -q '^INHUIS_IOS_BOOT_PHASE='", block)
        self.assertIn('! -e "$IOS_CI_EVIDENCE/native-stage-trace.txt"', block)
        self.assertIn('! -e "$IOS_CI_TMP/failed"', block)
        self.assertIn('! -e "$IOS_CI_TMP/done"', block)
        self.assertIn('cold_launch_retried=1', block)
        self.assertIn('(( i >= 20 ))', block)
        self.assertNotIn('--terminate-running-process', block)
        self.assertNotIn('simctl terminate', block)
        launch = 'xcrun simctl launch "$IOS_CI_DEVICE" nl.inhuis.iosprobe'
        self.assertEqual(block.count(launch), 1)
        screenshot = block.index('xcrun simctl io "$IOS_CI_DEVICE" screenshot')
        self.assertLess(block.index('cold_launch_retried=1'), screenshot)
        self.assertLess(screenshot, block.index(launch))
        # Progress can arrive while screenshot capture blocks. Every original
        # stop condition must be checked again before the non-destructive launch.
        for guard in ("! grep -q '^INHUIS_IOS_BOOT_PHASE='",
                      '! -e "$IOS_CI_EVIDENCE/native-stage-trace.txt"',
                      '! -e "$IOS_CI_TMP/failed"', '! -e "$IOS_CI_TMP/done"'):
            self.assertEqual(block.count(guard), 2)
            self.assertLess(block.index(guard), screenshot)
            self.assertLess(screenshot, block.rindex(guard))
            self.assertLess(block.rindex(guard), block.index(launch))
        self.assertIn('for i in $(seq 1 240)', block)
        self.assertNotIn('unchanged_polls=0', block)

        # Execute the actual recovery block on Linux with a fake simctl;
        # no application, simulator, network or production data is involved.
        retry = block[block.index('    if [['):block.rindex('    fi') + len('    fi')]
        harness = r'''set -euo pipefail
cold_launch_retried="$ALREADY"
IOS_CI_GROUP=account
IOS_CI_DEVICE=unit-device
: > "$IOS_CI_TMP/proxy.log"
mark_progress() {
    case "$1" in
      none) ;;
      boot) printf 'INHUIS_IOS_BOOT_PHASE=ready\n' >> "$IOS_CI_TMP/proxy.log" ;;
      trace) touch "$IOS_CI_EVIDENCE/native-stage-trace.txt" ;;
      failed|done) touch "$IOS_CI_TMP/$1" ;;
      *) exit 98 ;;
    esac
}
xcrun() {
    case "$*" in
      "simctl io unit-device screenshot "*)
        echo "mock=screenshot"
        mark_progress "$DURING"
        return "$SCREENSHOT_STATUS"
        ;;
      "simctl launch unit-device nl.inhuis.iosprobe")
        echo "mock=launch"
        ;;
      *)
        echo "Unexpected simulator command: $*" >&2
        exit 99
        ;;
    esac
}
mark_progress "$BEFORE"
for i in "$START" "$(( START + 1 ))"; do
''' + retry + '''
done
'''
        scenarios = [
            ("none", "none", 20, 0, 0, ["mock=screenshot", "mock=launch"]),
            ("none", "none", 20, 0, 1, ["mock=screenshot", "mock=launch"]),
            ("none", "none", 18, 0, 0, []),
            ("none", "none", 20, 1, 0, []),
        ]
        for marker in ("boot", "trace", "failed", "done"):
            scenarios.extend([
                (marker, "none", 20, 0, 0, []),
                ("none", marker, 20, 0, 0, ["mock=screenshot"]),
            ])
        for before, during, start, already, screenshot_status, expected in scenarios:
            with self.subTest(before=before, during=during, start=start,
                              already=already, screenshot_status=screenshot_status):
                with tempfile.TemporaryDirectory() as work:
                    env = dict(os.environ, IOS_CI_TMP=work, IOS_CI_EVIDENCE=work,
                               BEFORE=before, DURING=during, START=str(start),
                               ALREADY=str(already), SCREENSHOT_STATUS=str(screenshot_status))
                    result = subprocess.run(["bash", "-c", harness], env=env,
                                            capture_output=True, text=True, check=True)
                    self.assertEqual([line for line in result.stdout.splitlines()
                                      if line.startswith("mock=")], expected)

    def test_shared_macos_startup_probe_precedes_simulator(self):
        source = RUNNER.read_text()
        helper = RUNNER.with_name("backend_runtime.sh").read_text()
        workflow = (RUNNER.parents[3] / ".github/workflows/ios-inhuis-feasibility.yml").read_text()
        self.assertLess(source.index("run_macos_startup_smoke"), source.index("xcrun simctl boot"))
        probe = helper.split("run_macos_startup_smoke() {", 1)[1]
        for marker in ("clone_ci_database", "configure_group_storage", "check_group_boundary", "start_ci_backend", "return 1"):
            self.assertIn(marker, probe)
        self.assertNotIn("prepare_fixtures", probe)
        self.assertIn("IOS_CI_MACOS_BACKEND_ONLY: 'true'", workflow)
        self.assertIn("needs: [preflight, backend-startup, native-app, native-dependencies]", workflow)
        self.assertLess(workflow.index("Prove real backend startup"), workflow.index("native-fullstack:"))
        self.assertLess(workflow.index("Fail early on missing downloaded artifacts"),
                        workflow.index("Verify exact shared public frontend artifact before execution"))
        self.assertLess(workflow.index("Verify exact shared public frontend artifact before execution"),
                        workflow.index("Install native and server test dependencies"))
        self.assertLess(workflow.index("Package exact run public frontend artifact"),
                        workflow.index("native-fullstack:"))
        self.assertIn("--noproxy '*' --silent --connect-timeout 2 --max-time 5", helper)
        self.assertIn("SECONDS - started < 240", helper)

    def test_bounded_backend_shutdown(self):
        helper = RUNNER.with_name("backend_runtime.sh")
        with tempfile.TemporaryDirectory() as temp:
            # macOS TMPDIR may be a symlink (/var -> /private/var).
            # Exercise that case on every platform and canonicalize the runtime
            # exactly as the real runner does before calling its strict guard.
            root = Path(temp).resolve() / "physical"
            root.mkdir()
            alias = Path(temp) / "alias"
            alias.symlink_to(root, target_is_directory=True)
            runtime = alias / "inhuis-ios-runtime.test"
            runtime.mkdir()
            env = dict(os.environ, GITHUB_ACTIONS="true", RUNNER_OS="Linux",
                       IOS_CI_STARTUP_ONLY="true", RUNNER_TEMP=str(alias),
                       GITHUB_WORKSPACE=str(RUNNER.parents[3]),
                       IOS_CI_TMP=str(runtime.resolve()))
            script = r"""set -euo pipefail
source "$1"
# Test the original strict isolation check before creating a child.
if IOS_CI_TMP="$RUNNER_TEMP/inhuis-ios-runtime.test" assert_ci_runtime; then
    echo "guard incorrectly accepted noncanonical runtime"; exit 1
fi
assert_ci_runtime
owned=""
cleanup_test_child() {
    if [[ -n "$owned" ]]; then
        kill -KILL "$owned" 2>/dev/null || true
        wait "$owned" 2>/dev/null || true
    fi
}
trap cleanup_test_child EXIT
# Neither child may keep the captured test stdout/stderr pipes open.
python -c 'import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); print("ready", flush=True); time.sleep(60)' > "$IOS_CI_TMP/ready" 2>&1 &
backend_pid=$!
owned=$backend_pid
for i in 1 2 3 4 5; do
    [[ -s "$IOS_CI_TMP/ready" ]] && break
    sleep 1
done
grep -Fxq ready "$IOS_CI_TMP/ready"
backend_job_active
if stop_ci_backend; then echo "stubborn child was not reported"; exit 2; fi
test -z "$backend_pid"
if kill -0 "$owned" 2>/dev/null; then echo "stubborn child still alive"; exit 1; fi
owned=""
# A normal child must also be stopped without a forced-shutdown failure.
sleep 60 > "$IOS_CI_TMP/normal-child.log" 2>&1 &
backend_pid=$!
owned=$backend_pid
backend_job_active
stop_ci_backend
test -z "$backend_pid"
if kill -0 "$owned" 2>/dev/null; then echo "normal child still alive"; exit 1; fi
owned=""
"""
            # If the test itself fails or stalls, reap only its dedicated process
            # group. Never leave a child behind or mask the diagnostic output.
            with subprocess.Popen(["bash", "-c", script, "_", str(helper)],
                                  env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True,
                                  start_new_session=True) as process:
                try:
                    stdout, stderr = process.communicate(timeout=20)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    stdout, stderr = process.communicate()
                    self.fail(f"backend shutdown contract timed out: {stdout}\n{stderr}")
                self.assertEqual(process.returncode, 0, stdout + stderr)
            self.assertEqual(stdout.count("INHUIS_IOS_BACKEND_SHUTDOWN_FORCED"), 1)
            self.assertNotIn("INHUIS_IOS_BACKEND_SHUTDOWN_INCOMPLETE", stdout)

    def test_single_migration_and_clean_group_clones(self):
        source=RUNNER.read_text()
        helper = RUNNER.with_name("backend_runtime.sh").read_text()
        self.assertEqual(helper.count("python -m app.schema_migration_preflight"),1)
        self.assertEqual(source.count('xcrun simctl boot "$IOS_CI_DEVICE"'),1)
        begin=source.index("run_group() (")
        self.assertLess(source.index("prepare_ci_template"),begin)
        self.assertGreater(source.index("clone_ci_database"),begin)
        self.assertIn('createdb -U "$POSTGRES_USER" -T "$POSTGRES_DB" inhuis_ios_template',helper)
        self.assertIn('createdb -U "$POSTGRES_USER" -T inhuis_ios_template "$POSTGRES_DB"',helper)
        self.assertGreater(source.index('simctl uninstall "$IOS_CI_DEVICE"'),begin)

if __name__ == "__main__":
    unittest.main()
