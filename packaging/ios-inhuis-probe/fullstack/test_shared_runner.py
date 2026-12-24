"""Cheap contract tests for code embedded in the shared iOS runner."""
from pathlib import Path
import re
import subprocess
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
        self.assertIn('simctl launch --terminate-running-process', block)
        self.assertIn('for i in $(seq 1 240)', block)
        self.assertNotIn('unchanged_polls=0', block)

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
        self.assertLess(workflow.index("Fail early on missing downloaded artifacts"), workflow.index("Build frontend only when"))
        self.assertIn("--noproxy '*' --silent --connect-timeout 2 --max-time 5", helper)
        self.assertIn("SECONDS - started < 240", helper)

    def test_bounded_backend_shutdown(self):
        helper = RUNNER.with_name("backend_runtime.sh")
        with tempfile.TemporaryDirectory() as temp:
            runtime = Path(temp) / "inhuis-ios-runtime.test"
            runtime.mkdir()
            env = dict(os.environ, GITHUB_ACTIONS="true", RUNNER_OS="Linux",
                       IOS_CI_STARTUP_ONLY="true", RUNNER_TEMP=temp,
                       GITHUB_WORKSPACE=str(RUNNER.parents[3]), IOS_CI_TMP=str(runtime))
            script = r"""set -euo pipefail
source "$1"
python -c 'import signal,time,sys; signal.signal(signal.SIGTERM,signal.SIG_IGN); print("ready", flush=True); time.sleep(60)' > "$IOS_CI_TMP/ready" &
backend_pid=$!
owned=$backend_pid
for i in 1 2 3 4 5; do
    [[ -s "$IOS_CI_TMP/ready" ]] && break
    sleep 1
done
test -s "$IOS_CI_TMP/ready"
if stop_ci_backend; then exit 2; fi
test -z "$backend_pid"
! kill -0 "$owned" 2>/dev/null
# A normal child must also be stopped without a forced-shutdown failure.
sleep 60 &
backend_pid=$!
owned=$backend_pid
stop_ci_backend
test -z "$backend_pid"
! kill -0 "$owned" 2>/dev/null
"""
            result = subprocess.run(["bash", "-c", script, "_", str(helper)],
                                    env=env, capture_output=True, text=True,
                                    check=True, timeout=20)
            self.assertEqual(result.stdout.count("INHUIS_IOS_BACKEND_SHUTDOWN_FORCED"), 1)
            self.assertNotIn("INHUIS_IOS_BACKEND_SHUTDOWN_INCOMPLETE", result.stdout)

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
