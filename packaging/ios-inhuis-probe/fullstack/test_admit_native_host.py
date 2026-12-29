import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import admit_native_host as gate


class NativeAdmissionTests(unittest.TestCase):
    def row(self):
        return dict(scheduler_overrun=0.1, scratch=0.01, cpu=0.02, loopback=0.01)

    def test_no_load_threshold_and_repeated_real_overrun(self):
        rows = [self.row() for _ in range(3)]
        self.assertEqual(gate.assess(rows, "runner_entry"), [])
        rows[0]["scheduler_overrun"] = 2.5
        self.assertEqual(gate.assess(rows, "runner_entry"), [])
        rows[1]["scheduler_overrun"] = 2.5
        self.assertEqual(gate.assess(rows, "runner_entry"), ["scheduler_overrun"])
        rows[1]["scheduler_overrun"] = 0.1
        rows[0]["scheduler_overrun"] = 10
        self.assertEqual(gate.assess(rows, "runner_entry"), ["scheduler_overrun"])

    def test_incomplete_or_invalid_observations_do_not_admit(self):
        self.assertEqual(gate.assess([self.row()], "runner_entry"), ["incomplete_samples"])
        self.assertEqual(gate.assess([self.row()]*3, "before_driver"), ["invalid_measurements"])
        rows=[self.row() for _ in range(3)]
        rows[0]["scratch"]=float("nan")
        self.assertEqual(gate.assess(rows,"runner_entry"),["invalid_measurements"])

    def test_live_tiny_io_and_loopback(self):
        with tempfile.TemporaryDirectory() as directory:
            gate.scratch(directory)
            self.assertEqual(list(Path(directory).iterdir()), [])
        gate.loopback()
        gate.cpu()

    def test_hung_and_failed_service_are_distinguished(self):
        events=[]
        raw=json.dumps({"event":"probe_start","metric":"postgres"})
        row, reason=gate.consume(raw,"before_driver",1,lambda **e: events.append(e))
        self.assertEqual(reason,"postgres")
        self.assertEqual(row,{})
        raw+="\n"+json.dumps({"event":"probe_end","metric":"postgres","ok":False,
                               "raw":"secret-value"})
        row, reason=gate.consume(raw,"before_driver",1,lambda **e: events.append(e))
        self.assertEqual(reason,"postgres")
        self.assertNotIn("secret-value",str(events))

    def test_successful_runtime_measurements(self):
        row=self.row() | dict(postgres=0.1,backend_http=0.2,proxy_https=0.3,simulator=5)
        self.assertEqual(gate.assess([row]*3,"before_driver"),[])
        events=[]
        for metric,seconds in row.items():
            events.extend([dict(event="probe_start",metric=metric),
                           dict(event="probe_end",metric=metric,ok=True,seconds=seconds)])
        events.append(dict(event="sample_complete"))
        self.assertEqual(gate.consume("\n".join(map(json.dumps,events)),"before_driver",1,
                                      lambda **e:None),(row,None))

    def test_guard_does_not_allow_normal_workflow(self):
        with patch.dict("os.environ",{},clear=True):
            with self.assertRaises(ValueError):
                gate.guard("runner_entry")

    def test_explicit_arm64_only_no_intel_fallback(self):
        with tempfile.TemporaryDirectory() as td, patch.dict("os.environ",{
            "GITHUB_ACTIONS":"true","GITHUB_REPOSITORY":"MichielUijting/Rezzerv",
            "RUNNER_OS":"macOS","GITHUB_REF":gate.BRANCH,
            "IOS_CI_DIAGNOSTIC_POOL":"arm64","IOS_CI_NATIVE_DIAGNOSTIC":"true",
            "RUNNER_TEMP":td},clear=True):
            with patch.object(gate.platform,"machine",return_value="arm64"):
                self.assertEqual(gate.guard("runner_entry"),Path(td).resolve())
            with patch.object(gate.platform,"machine",return_value="x86_64"):
                with self.assertRaises(ValueError):
                    gate.guard("runner_entry")

    def test_observer_executes_one_real_install_command(self):
        uid="aaaaaaa1-bbbb-cccc-dddd-eeeeeeeeeeee"
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            app=root/"App.app"
            app.mkdir()
            evidence=root/"evidence"
            evidence.mkdir()
            env={"IOS_CI_DEVICE":uid,"IOS_CI_EVIDENCE":str(evidence)}
            with patch.dict("os.environ",env), patch.object(gate,"guard",return_value=root), \
                    patch.object(gate,"run_stage") as observe:
                self.assertEqual(gate.observe_install(str(app)),0)
            observe.assert_called_once()
            args=observe.call_args.args
            self.assertEqual(args[1],["xcrun","simctl","install",uid,str(app.resolve())])
            self.assertEqual(args[4],evidence.resolve()/"simulator-install-evidence.jsonl")

    def test_postgres_unexpected_target_rejected_before_connection(self):
        from unittest.mock import Mock
        db=Mock()
        with patch.dict("sys.modules",{"psycopg":db}), patch.dict("os.environ",{
                "DATABASE_URL":"postgresql://rezzerv_app:placeholder@example.invalid:15432/inhuis_ios_ci"}):
            with self.assertRaises(ValueError):
                gate.postgres()
        db.connect.assert_not_called()

    def test_functional_order_preserved(self):
        source=Path(__file__).with_name("run.sh").read_text()
        self.assertLess(source.index("admit_native_host.py\" before_driver"),
                        source.index('xcrun simctl launch --terminate-running-process'))
        self.assertLess(source.index("admit_native_host.py\" before_xcode"),
                        source.index('xcodebuild test -project'))
        self.assertIn('CODE_SIGNING_ALLOWED=NO -parallel-testing-enabled NO',source)
        self.assertIn('P0_L4_01_POSTGRESQL_END_STATE_GREEN',source)


if __name__=="__main__":
    unittest.main()
