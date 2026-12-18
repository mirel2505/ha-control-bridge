"""P75: existing conditions inside validated action branches; no native HA."""
import copy
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from config_editor import patch_digest,patch_candidates,patch_prior_and_desired,patch_value

class Remediation75Tests(unittest.TestCase):
    def test_roundtrip(self):
        state={"condition":"state","entity_id":"input_boolean.demo","state":"on"}
        numeric={"condition":"numeric_state","entity_id":"sensor.demo","above":1,"below":10}
        raw={"id":"123","alias":"Demo","triggers":[{"trigger":"state","entity_id":"binary_sensor.demo","to":"on"}],"actions":[{"choose":[{"conditions":[{"condition":"and","conditions":[state]}],"sequence":[{"delay":5}]}]},{"if":[numeric],"then":[{"delay":5}]},{"condition":"state","entity_id":"input_boolean.other","state":"off"},{"variables":{"untouched":"{{ complex_expression }}"}}]}
        paths=[["actions",0,"choose",0,"conditions",0,"conditions",0,"state"],["actions",1,"if",0,"above"],["actions",2,"state"]]
        values=[["off","unknown"],2,"on"]
        def operation(revision,edits,final=None):
            data={"expected_sha256":revision,"edits":edits}
            if final is not None:data["result_sha256"]=final
            return {"action":"native_config_patch","target":"automation:123","configuration":json.dumps(data)}
        revision=patch_digest("automation","123",raw)
        items=patch_candidates("automation",raw)["items"]
        for path,kind in zip(paths,("condition_state","condition_threshold","condition_state")):
            self.assertIn({"path":path,"kind":kind},items)
        edits=[{"path":p,"value":v} for p,v in zip(paths,values)]
        prior,wanted=patch_prior_and_desired(operation(revision,edits),raw)
        self.assertEqual(wanted["actions"][3],raw["actions"][3])
        self.assertEqual(wanted["actions"][0]["choose"][0]["conditions"][0]["conditions"][0]["state"],values[0])
        self.assertEqual(wanted["actions"][1]["if"][0]["above"],2)
        self.assertEqual(wanted["actions"][2]["state"],"on")
        _,restored=patch_prior_and_desired(operation(patch_digest("automation","123",wanted),prior["values"],revision),wanted)
        self.assertEqual(restored,raw)
        opaque=copy.deepcopy(raw)
        opaque["actions"][0]["choose"][0]["sequence"]=[{"variables":{"untouched":"{{ complex_expression }}"}}]
        opaque_rev=patch_digest("automation","123",opaque)
        old,changed=patch_prior_and_desired(operation(opaque_rev,edits[:1]),opaque)
        self.assertEqual(changed["actions"][0]["choose"][0]["sequence"],opaque["actions"][0]["choose"][0]["sequence"])
        self.assertEqual(patch_prior_and_desired(operation(patch_digest("automation","123",changed),old["values"],opaque_rev),changed)[1],opaque)
        with self.assertRaises(BridgeError):
            patch_prior_and_desired(operation(revision,[{"path":paths[1],"value":11}]),raw)
        for path in (["actions",0,"if",30,"state"],["actions",0,"choose",0,"conditions",0,"delay"],["actions",0,"if",0,"conditions",0,"conditions",0,"conditions",0,"state"]):
            with self.assertRaises(BridgeError):patch_value("automation",path,"on")

if __name__=="__main__":unittest.main()
