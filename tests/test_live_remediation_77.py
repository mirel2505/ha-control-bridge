"""P77 synthetic existing action parameters and repeat count."""
import copy
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from config_editor import patch_digest,patch_candidates,patch_prior_and_desired

class NativeParameters77Tests(unittest.TestCase):
    def op(self,raw,edits,result=None):
        data={"expected_sha256":patch_digest("automation","123",raw),"edits":edits}
        if result is not None:data["result_sha256"]=result
        return {"action":"native_config_patch","target":"automation:123","configuration":json.dumps(data)}
    def test_roundtrip(self):
        raw={"id":"123","triggers":[{"trigger":"state","entity_id":"binary_sensor.demo","to":"on"}],"actions":[{"repeat":{"count":2,"sequence":[{"action":"light.turn_on","target":{"entity_id":"light.demo"},"data":{"brightness_pct":20}},{"action":"climate.set_temperature","target":{"entity_id":"climate.demo"},"data":{"temperature":20}}]}},{"variables":{"untouched":"{{ complex_expression }}"}}]}
        edits=[{"path":["actions",0,"repeat","count"],"value":3},{"path":["actions",0,"repeat","sequence",0,"data","brightness_pct"],"value":60},{"path":["actions",0,"repeat","sequence",1,"data","temperature"],"value":22}]
        candidates=patch_candidates("automation",raw)["items"]
        for edit,kind in zip(edits,("repeat_count","action_parameter","action_parameter")):
            self.assertIn({"path":edit["path"],"kind":kind},candidates)
        prior,wanted=patch_prior_and_desired(self.op(raw,edits),raw)
        self.assertEqual(wanted["actions"][1],raw["actions"][1])
        self.assertEqual(wanted["actions"][0]["repeat"]["sequence"][0]["target"],raw["actions"][0]["repeat"]["sequence"][0]["target"])
        self.assertEqual(wanted["actions"][0]["repeat"]["count"],3)
        _,restored=patch_prior_and_desired(self.op(wanted,prior["values"],prior["sha256"]),wanted)
        self.assertEqual(restored,raw)
        for edit in ({"path":edits[0]["path"],"value":21},{"path":edits[1]["path"],"value":101},{"path":["actions",0,"repeat","sequence",0,"data","brightness"],"value":100}):
            with self.assertRaises(BridgeError):patch_prior_and_desired(self.op(raw,[edit]),raw)
        opaque=copy.deepcopy(raw)
        opaque["actions"][0]["repeat"]["sequence"].append({"variables":{"x":"{{ x }}"}})
        with self.assertRaises(BridgeError):patch_prior_and_desired(self.op(opaque,edits),opaque)
    def test_expanded_cost(self):
        raw={"id":"123","triggers":[{"trigger":"state","entity_id":"binary_sensor.demo","to":"on"}],"actions":[{"repeat":{"count":1,"sequence":[{"repeat":{"count":20,"sequence":[{"delay":1},{"delay":1}]}}]}}]}
        with self.assertRaises(BridgeError):patch_prior_and_desired(self.op(raw,[{"path":["actions",0,"repeat","count"],"value":20}]),raw)
if __name__=="__main__":unittest.main()
