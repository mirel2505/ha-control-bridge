"""P74 existing literal state operands; no live Home Assistant."""
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from config_editor import patch_digest,patch_candidates,patch_prior_and_desired,patch_value

class Remediation74Tests(unittest.TestCase):
    def test_existing_state_operands_roundtrip(self):
        raw={"id":"123","alias":"Demo","triggers":[{"trigger":"state","entity_id":"binary_sensor.demo","from":"off","to":"on"}],"conditions":[{"condition":"and","conditions":[{"condition":"state","entity_id":"input_boolean.demo","state":"on"}]}],"actions":[{"variables":{"untouched":"{{ complex_expression }}"}}]}
        edits=[{"path":["triggers",0,"to"],"value":"off"},{"path":["conditions",0,"conditions",0,"state"],"value":["off","unknown"]}]
        def op(revision,edits,final=None):
            data={"expected_sha256":revision,"edits":edits}
            if final is not None:data["result_sha256"]=final
            return {"action":"native_config_patch","target":"automation:123","configuration":json.dumps(data)}
        revision=patch_digest("automation","123",raw)
        prior,wanted=patch_prior_and_desired(op(revision,edits),raw)
        self.assertEqual(wanted["actions"],raw["actions"])
        self.assertEqual(wanted["triggers"][0]["to"],"off")
        self.assertEqual(wanted["conditions"][0]["conditions"][0]["state"],["off","unknown"])
        after=patch_digest("automation","123",wanted)
        _,restored=patch_prior_and_desired(op(after,prior["values"],revision),wanted)
        self.assertEqual(restored,raw)
        candidates=patch_candidates("automation",raw)["items"]
        self.assertIn({"path":["triggers",0,"to"],"kind":"trigger_state"},candidates)
        self.assertIn({"path":["conditions",0,"conditions",0,"state"],"kind":"condition_state"},candidates)
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):patch_prior_and_desired(op("0"*64,edits),raw)
    def test_invalid_operands(self):
        for v in (None,True,1,"*","{{ states('sensor.demo') }}","token","1"*33,["on","on"],[],["on",None],["on"]*13):
            for path in (["triggers",0,"to"],["conditions",0,"state"]):
                with self.assertRaises(BridgeError):patch_value("automation",path,v)
if __name__=="__main__":unittest.main()
