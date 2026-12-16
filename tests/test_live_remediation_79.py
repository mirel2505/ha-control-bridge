"""P79 typed existing popup root replacement; no HA connection."""
import copy
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

class PopupRoot79Tests(unittest.TestCase):
    def op(self,raw,edits,result=None):
        data={"expected_sha256":p.digest(raw),"edits":edits}
        if result is not None:data["result_sha256"]=result
        return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}
    def test_roundtrip(self):
        old={"type":"tile","entity":"sensor.demo"}
        host={"type":"custom:demo","opaque":{"keep":True},"tap_action":{"action":"fire-dom-event","browser_mod":{"service":"browser_mod.popup","data":{"title":"Before","size":"normal","content":old,"dismiss_action":{"synthetic":True}}}}}
        raw={"views":[{"cards":[host]}]}
        path=["views",0,"cards",0,"popup_root","content"]
        value={"type":"vertical-stack","cards":[{"type":"heading","heading":"Camera"},{"type":"entity","entity":"sensor.demo"}]}
        edit={"path":path,"value":value}
        self.assertIn({"path":path,"kind":"popup_content"},p.patch_candidates(raw)["items"])
        prior,wanted=p.prior_and_desired(self.op(raw,[edit]),raw)
        expected=copy.deepcopy(raw)
        p.popup_data(expected["views"][0]["cards"][0])["content"]=value
        self.assertEqual(wanted,expected)
        _,restored=p.prior_and_desired(self.op(wanted,[{"path":path,"value":prior["values"][0]["value"]}],prior["sha256"]),wanted)
        self.assertEqual(restored,raw)
        opaque=copy.deepcopy(raw)
        p.popup_data(opaque["views"][0]["cards"][0])["content"]={"type":"custom:unknown","title":"Opaque"}
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(opaque,[edit]),opaque)
        wrong=copy.deepcopy(raw)
        wrong["views"][0]["cards"][0]["tap_action"]["browser_mod"]["service"]="browser_mod.close_popup"
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(wrong,[edit]),wrong)
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,[edit,{"path":["views",0,"cards",0,"popup_options","title"],"value":"Mixed"}]),raw)
if __name__=="__main__":unittest.main()
