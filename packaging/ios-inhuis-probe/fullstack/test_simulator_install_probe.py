import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import simulator_install_probe as probe


class SimulatorInstallProbeTests(unittest.TestCase):
    def test_selects_same_first_available_iphone_ios26(self):
        uid="aaaaaaa1-bbbb-cccc-dddd-eeeeeeeeeeee"
        value={"devices":{"iOS-25":[{"name":"iPhone","isAvailable":True}],"iOS-26-5":[
            {"name":"iPad","isAvailable":True},{"name":"iPhone old","isAvailable":False},
            {"name":"iPhone 17","isAvailable":True,"state":"Shutdown","udid":uid}]}}
        self.assertEqual(probe.select_device(value),(uid,"Shutdown","iOS-26-5"))
    def test_stack_and_process_capture_is_allowlisted(self):
        ps=" 10 1 4.0 200 S /Xcode path/CoreSimulatorService\n 20 1 3.2 400 R /private/secret-process\n"
        self.assertEqual(probe.parse_processes(ps),[{"pid":10,"ppid":1,"name":"CoreSimulatorService","cpu_percent":4.0,"rss_kib":200,"state":"S"}])
        self.assertEqual(probe.stack_categories("mach_msg2_trap xpc_connection_send_message_with_reply_sync secret"),{"mach_msg":1,"xpc_sync":1})
        self.assertEqual(probe.error_categories("MIInstallerErrorDomain underlying details"),["install_service_error"])
    def test_install_path_no_backend_or_launch(self):
        with tempfile.TemporaryDirectory() as td:
            calls=[]
            uid="aaaaaaa1-bbbb-cccc-dddd-eeeeeeeeeeee"
            def stage(name,cmd,*args,**kwargs):
                calls.append((name,cmd))
                if name=="select_device":
                    return 0,json.dumps({"devices":{"iOS-26-5":[{"name":"iPhone","isAvailable":True,"state":"Shutdown","udid":uid}]}})
                if name=="verify_absence": return 1,""
                if name=="get_installed_app_container": return 0,td
                if name=="simulator_screenshot": Path(cmd[-1]).write_bytes(b"\x89PNG\r\n\x1a\nfixture")
                return 0,""
            with patch.object(probe,"run_stage",side_effect=stage),patch.object(probe,"verify_app"):
                probe.execute(Path(td)/"App.app","0.1.10",Path(td)/"evidence.jsonl",td)
            self.assertEqual([x[0] for x in calls],["keyboard_config","ephemeral_ca","select_device",
                "simulator_boot","simulator_bootstatus","simulator_ca","terminate_previous",
                "uninstall_previous","verify_absence","confirm_app_absence","install_exact_original_app",
                "get_installed_app_container","simulator_screenshot"])
            self.assertFalse(any("launch" in x[1] for x in calls))
            self.assertFalse((Path(td)/"simulator.png").exists())
            self.assertTrue(json.loads((Path(td)/"evidence.jsonl").read_text().splitlines()[-1])["result"]=="green")
    def test_existing_app_is_rejected_before_install(self):
        uid="aaaaaaa1-bbbb-cccc-dddd-eeeeeeeeeeee"
        with tempfile.TemporaryDirectory() as td:
            def stage(name,cmd,*args,**kwargs):
                if name=="select_device":
                    return 0,json.dumps({"devices":{"iOS-26":[{"name":"iPhone","isAvailable":True,"state":"Booted","udid":uid}]}})
                if name=="verify_absence": return 0,"still present"
                self.assertNotEqual(name,"install_exact_original_app")
                return 0,""
            with patch.object(probe,"run_stage",side_effect=stage):
                with self.assertRaisesRegex(probe.ProbeError,"previous_app_still_present"):
                    probe.execute(Path(td)/"App.app","0.1.10",Path(td)/"evidence.jsonl",td)


if __name__=="__main__":
    unittest.main()
