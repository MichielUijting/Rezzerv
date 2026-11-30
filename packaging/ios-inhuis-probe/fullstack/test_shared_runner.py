"""Cheap contract tests for code embedded in the shared iOS runner."""
from pathlib import Path
import re
import subprocess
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
