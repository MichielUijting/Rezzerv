import unittest
from plan import DRIVER, NATIVE, GROUPS, classify_delta, changed_driver_groups, previous_failures

CODE = """async function run() {
 const shared = 1
 if (stage === 'initial') {
   await checkpoint('01-login')
 } else if (stage === 'shopping') {
   await click('shopping-input')
   await checkpoint('09-winkelen')
 } else if (stage === 'kassa-review') {
   await checkpoint('18-kassa-goedgekeurd')
 }
}
run().catch(console.error)
"""

class PlanContractTests(unittest.TestCase):
    def test_targeted_shopping(self):
        new = CODE.replace("shopping-input", "shopping-input-new")
        self.assertEqual(changed_driver_groups(CODE, new), {"shopping"})
        self.assertEqual(classify_delta([DRIVER], CODE, new), {"shopping"})

    def test_shared_and_unknown_fail_closed(self):
        self.assertIsNone(changed_driver_groups(CODE, CODE.replace("shared = 1", "shared = 2")))
        self.assertIsNone(classify_delta(["frontend/src/App.jsx"]))
        self.assertIsNone(classify_delta([DRIVER,"fullstack/serve.py"], CODE, CODE))
        self.assertEqual(classify_delta([NATIVE]), {"native"})

    def test_stage_transition_change_fails_closed(self):
        self.assertIsNone(changed_driver_groups(CODE, CODE.replace("stage === 'shopping'", "stage === 'inventory'")))

    def test_previous_failure_union(self):
        jobs = [{"name":"Real Inhuis on iPhone simulator (isolated HTTPS) (account)", "conclusion":"failure"},
                {"name":"Real Inhuis on iPhone simulator (isolated HTTPS) (shopping)", "conclusion":"success"},
                {"name":"Cheap source, syntax and contract checks", "conclusion":"success"}]
        self.assertEqual(previous_failures(jobs), {"account"})
        self.assertIsNone(previous_failures(None))
        self.assertIsNone(previous_failures([{"name":"Old monolithic iOS", "conclusion":"failure"}]))
        self.assertEqual(len(GROUPS), 6)

if __name__ == "__main__":
    unittest.main()
