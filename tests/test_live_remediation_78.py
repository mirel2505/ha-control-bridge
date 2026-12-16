"""P78 synthetic existing popup options and modern Mushroom badges."""
import copy
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError
from admin_reads import dashboard_popup_layouts

class DashboardOptions78Tests(unittest.TestCase):
    def op(self,raw,edits,result=None):
        data={"expected_sha256":p.digest(raw),"edits":edits}
        if result is not None:data["result_sha256"]=result
        return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}
    def test_roundtrip(self):
        content={"type":"custom:mushroom-template-card","primary":"Camera","badge_icon":"mdi:home","badge_color":"red","features_position":"bottom","opaque":{"keep":True}}
        host={"type":"custom:demo","tap_action":{"action":"fire-dom-event","browser_mod":{"service":"browser_mod.popup","data":{"title":"Before","size":"normal","icon":"mdi:home","content":content,"dismiss_action":{"synthetic":True}}}}}
        raw={"views":[{"cards":[host]}]}
        prefix=["views",0,"cards",0]
        edits=[{"path":prefix+["popup_options","title"],"value":"After"},{"path":prefix+["popup_options","size"],"value":"wide"},{"path":prefix+["popup","badge_color"],"value":"#123456"},{"path":prefix+["popup","features_position"],"value":"inline"}]
        candidates=p.patch_candidates(raw)["items"]
        for edit in edits:
            self.assertIn({"path":edit["path"],"kind":"popup_option" if "popup_options" in edit["path"] else "typed_field"},candidates)
        prior,wanted=p.prior_and_desired(self.op(raw,edits),raw)
        self.assertEqual(p.popup_options(wanted["views"][0]["cards"][0]),{"title":"After","size":"wide","icon":"mdi:home"})
        self.assertEqual(p.popup_data(wanted["views"][0]["cards"][0])["dismiss_action"],{"synthetic":True})
        self.assertEqual(dashboard_popup_layouts(wanted)["items"][0]["options"]["size"],"wide")
        self.assertEqual(p.popup_content(wanted["views"][0]["cards"][0])["opaque"],{"keep":True})
        _,restored=p.prior_and_desired(self.op(wanted,[{"path":x["path"],"value":x["value"]} for x in prior["values"]],prior["sha256"]),wanted)
        self.assertEqual(restored,raw)
        ambiguous=copy.deepcopy(raw)
        p.popup_data(ambiguous["views"][0]["cards"][0])["initial_style"]="normal"
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(ambiguous,[edits[1]]),ambiguous)
        other=copy.deepcopy(raw)
        p.popup_content(other["views"][0]["cards"][0])["type"]="custom:unknown"
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(other,[edits[2]]),other)
if __name__=="__main__":unittest.main()
