"""P76 native dashboard structure: synthetic roundtrip, no HA."""
import copy
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

class DashboardStructure76Tests(unittest.TestCase):
    def op(self,raw,edit,result=None):
        data={"expected_sha256":p.digest(raw),"edits":[edit]}
        if result is not None:data["result_sha256"]=result
        return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}
    def test_popup_roundtrip(self):
        content={"type":"vertical-stack","cards":[{"type":"tile","entity":"sensor.demo"}]}
        host={"type":"custom:demo","tap_action":{"action":"fire-dom-event","browser_mod":{"service":"browser_mod.popup","data":{"title":"Existing","content":content}}},"opaque":{"keep":True}}
        raw={"views":[{"cards":[host]}]}
        path=["views",0,"cards",0,"popup","cards"]
        for card in ({"type":"heading","heading":"Temperatura","icon":"mdi:thermometer"},{"type":"custom:mushroom-title-card","title":"Acasa","subtitle":"","alignment":"center"},{"type":"custom:mushroom-legacy-template-card","primary":"Camera","secondary":"21 C"}):
            prior,wanted=p.prior_and_desired(self.op(raw,{"path":path,"index":1,"card":card}),raw)
            self.assertEqual(p.parent_node(wanted,path[:-1])["cards"][1],card)
            self.assertEqual(wanted["views"][0]["cards"][0]["opaque"],host["opaque"])
            _,restored=p.prior_and_desired(self.op(wanted,{"path":path,"index":1,"delete_card":True},prior["sha256"]),wanted)
            self.assertEqual(restored,raw)
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,{"path":path,"index":0,"delete_card":True}),raw)
        invalid=copy.deepcopy(raw)
        p.parent_node(invalid,path[:-1])["type"]="custom:unknown"
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(invalid,{"path":path,"index":1,"card":{"type":"heading","heading":"Title"}}),invalid)
    def test_view_navigation_and_panel(self):
        raw={"views":[{"path":"first","cards":[]},{"cards":[]}]}
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,{"path":["views"],"order":[1,0]}),raw)
        raw["views"][1]["path"]="second"
        prior,wanted=p.prior_and_desired(self.op(raw,{"path":["views"],"order":[1,0]}),raw)
        self.assertEqual(wanted["views"][0]["path"],"second")
        _,restored=p.prior_and_desired(self.op(wanted,{"path":["views"],"order":[1,0]},prior["sha256"]),wanted)
        self.assertEqual(restored,raw)
        panel={"views":[{"type":"panel","cards":[{"type":"tile","entity":"sensor.demo"}]}]}
        for edit in ({"index":1,"card":{"type":"heading","heading":"Title"}},{"index":0,"delete_card":True}):
            with self.assertRaises(BridgeError):p.prior_and_desired(self.op(panel,{"path":["views",0,"cards"],**edit}),panel)
if __name__=="__main__":unittest.main()
