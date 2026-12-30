import unittest
from checkpoint_protocol import classify_checkpoint

class CheckpointProtocolTests(unittest.TestCase):
    STEPS = ("01-login", "02-registration", "03-onboarding")
    def payload(self, step="01-login", width=402, top=62, bottom=34):
        return {"step":step,"native":"ios","width":width,"safeArea":{"top":top,"bottom":bottom}}
    def test_retransmission_requires_identical_recorded_proof(self):
        p=self.payload()
        action,sig=classify_checkpoint(p,self.STEPS,[],{})
        self.assertEqual(action,"record")
        self.assertEqual(classify_checkpoint(p,self.STEPS,["01-login"],{})[0],"reject")
        self.assertEqual(classify_checkpoint(p,self.STEPS,["01-login"],{"01-login":sig})[0],"duplicate")
        self.assertEqual(classify_checkpoint(self.payload(top=63),self.STEPS,["01-login"],{"01-login":sig})[0],"reject")
        self.assertEqual(classify_checkpoint(self.payload("02-registration"),self.STEPS,["01-login"],{"01-login":sig})[0],"record")
    def test_wrong_order_rejected(self):
        sig=classify_checkpoint(self.payload(),self.STEPS,[],{})[1]
        self.assertEqual(classify_checkpoint(self.payload("03-onboarding"),self.STEPS,["01-login"],{"01-login":sig})[0],"reject")
        self.assertEqual(classify_checkpoint(self.payload(),self.STEPS,["01-login","02-registration"],{"01-login":sig})[0],"reject")
        self.assertEqual(classify_checkpoint(self.payload(),self.STEPS,["01-login"],{"01-login":sig},True)[0],"reject")
    def test_invalid_native_or_geometry_rejected(self):
        for bad in (self.payload(width=True),self.payload(width=721),self.payload(top=float("nan")),self.payload(bottom=0),{**self.payload(),"native":"web"},{"step":"01-login"}):
            with self.subTest(bad=bad):
                self.assertEqual(classify_checkpoint(bad,self.STEPS,[],{})[0],"reject")

    def test_screenshot_failure_does_not_record_checkpoint(self):
        from pathlib import Path
        server = Path(__file__).with_name("serve.py").read_text()
        block = server.split('screenshot = EVIDENCE / (step + ".png")', 1)[1]
        self.assertLess(block.index('self.json(503'), block.index('completed.append(step)'))
        self.assertLess(block.index('capture_screenshot(DEVICE, screenshot)'), block.index('completed.append(step)'))
        self.assertIn('screenshot.stat().st_size == 0', Path(__file__).with_name('screenshot_readiness.py').read_text())
        driver = Path(__file__).with_name("driver.js").read_text()
        self.assertIn('response.status === 503 && attempt < 3', driver)
        self.assertIn('attempt === 3 ||', driver)
        self.assertIn("lastApi = {scope:'other',status:checkpointStatus}", driver)
        self.assertIn('INHUIS_IOS_CHECKPOINT_ORIGIN_REJECTED', server)

if __name__ == "__main__":
    unittest.main()
