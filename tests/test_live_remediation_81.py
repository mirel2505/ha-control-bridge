"""P81 synthetic Markdown/Statistics Graph native card editing."""
import copy
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError
from admin_reads import dashboard_projection

class NativeDashboard81Tests(unittest.TestCase):
    def op(self,raw,edits,result=None):
        data={"expected_sha256":p.digest(raw),"edits":edits}
        if result is not None:data["result_sha256"]=result
        return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}
    def test_roundtrip(self):
        raw={"views":[{"cards":[{"type":"markdown","content":"## Before","card_size":2,"show_empty":True,"text_only":False},{"type":"statistics-graph","entities":["sensor.demo"],"days_to_show":30,"chart_type":"line","period":"hour","stat_types":["mean"],"hide_legend":False}]}]}
        edits=[{"path":["views",0,"cards",0,"content"],"value":"## After\n- Camera"},{"path":["views",0,"cards",1,"stat_types"],"value":["min","max"]},{"path":["views",0,"cards",1,"days_to_show"],"value":90}]
        candidates=p.patch_candidates(raw)["items"]
        for edit in edits:self.assertIn({"path":edit["path"],"kind":"typed_field"},candidates)
        prior,wanted=p.prior_and_desired(self.op(raw,edits),raw)
        self.assertEqual(dashboard_projection(wanted)["views"][0]["cards"][1]["stat_types"],["min","max"])
        _,restored=p.prior_and_desired(self.op(wanted,[{"path":x["path"],"value":x["value"]} for x in prior["values"]],prior["sha256"]),wanted)
        self.assertEqual(restored,raw)
        opaque=copy.deepcopy(raw);opaque["views"][0]["cards"][0]["content"]="{{ states('sensor.demo') }}"
        self.assertNotIn("content",dashboard_projection(opaque)["views"][0]["cards"][0])
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(opaque,[edits[0]]),opaque)
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,[{"path":["views",0,"cards",1,"period"],"value":"auto"}]),raw)
        for card in raw["views"][0]["cards"]:self.assertTrue(p.card_valid(card))
    def test_unknown_type_rejected(self):
        raw={"views":[{"cards":[{"type":"custom:unknown","stat_types":["mean"]}]}]}
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,[{"path":["views",0,"cards",0,"stat_types"],"value":["max"]}]),raw)
if __name__=="__main__":unittest.main()
