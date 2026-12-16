"""P80 synthetic native layout card moves; no live HA."""
import copy
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

class CardMove80Tests(unittest.TestCase):
    def op(self,raw,edit,result=None):
        data={"expected_sha256":p.digest(raw),"edits":[edit]}
        if result is not None:data["result_sha256"]=result
        return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}
    def test_move_opaque_section_card_exact_inverse(self):
        opaque={"type":"custom:unknown","template":"{{ opaque }}","tap_action":{"action":"none"}}
        raw={"views":[{"type":"sections","sections":[{"type":"grid","cards":[opaque,{"type":"tile","entity":"sensor.demo"}]},{"type":"grid","cards":[]}]}]}
        source=["views",0,"sections",0,"cards"]
        target=["views",0,"sections",1,"cards"]
        edit={"path":source,"index":0,"move":{"path":target,"index":0}}
        prior,wanted=p.prior_and_desired(self.op(raw,edit),raw)
        self.assertEqual(p.array_at(wanted,target),[opaque])
        self.assertEqual(p.move_observed(wanted,edit)["item_sha256"],prior["values"][0]["item_sha256"])
        inverse={"path":target,"index":0,"move":{"path":source,"index":0}}
        _,restored=p.prior_and_desired(self.op(wanted,inverse,prior["sha256"]),wanted)
        self.assertEqual(restored,raw)
        self.assertNotIn("template",json.dumps(prior))
        other=copy.deepcopy(raw);other["views"].append({"type":"masonry","cards":[]})
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(other,{"path":source,"index":0,"move":{"path":["views",1,"cards"],"index":0}}),other)
    def test_typed_cross_view_and_stack_constraints(self):
        card={"type":"tile","entity":"sensor.demo"}
        raw={"views":[{"cards":[card]},{"type":"masonry","cards":[]}]}
        edit={"path":["views",0,"cards"],"index":0,"move":{"path":["views",1,"cards"],"index":0}}
        prior,wanted=p.prior_and_desired(self.op(raw,edit),raw)
        self.assertEqual(wanted["views"][1]["cards"],[card])
        raw["views"][0]["type"]="panel"
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,edit),raw)
        raw={"views":[{"cards":[{"type":"vertical-stack","cards":[card]},{"type":"grid","cards":[card]}]}]}
        edit={"path":["views",0,"cards",0,"cards"],"index":0,"move":{"path":["views",0,"cards",1,"cards"],"index":0}}
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,edit),raw)
if __name__=="__main__":unittest.main()
