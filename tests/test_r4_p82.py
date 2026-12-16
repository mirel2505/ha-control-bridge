"""P82 synthetic regression: virtual popup root and graph date selection."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

class DashboardP82(unittest.TestCase):
    def operation(self,raw,edits,result=None):
        request={"expected_sha256":p.digest(raw),"edits":edits}
        if result is not None:request["result_sha256"]=result
        return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(request)}
    def test_virtual_popup_root_roundtrip(self):
        old={"type":"tile","entity":"sensor.demo"}
        new={"type":"markdown","content":"# Demo"}
        raw={"views":[{"cards":[{"type":"custom:mushroom-template-card","primary":"Demo","tap_action":{"action":"fire-dom-event","browser_mod":{"service":"browser_mod.popup","data":{"content":old,"title":"Popup"}}}}]}]}
        path=["views",0,"cards",0,"popup_root","content"]
        self.assertIn({"path":path,"kind":"popup_content"},p.patch_candidates(raw)["items"])
        prior,wanted=p.prior_and_desired(self.operation(raw,[{"path":path,"value":new}]),raw)
        expected=copy.deepcopy(raw)
        expected["views"][0]["cards"][0]["tap_action"]["browser_mod"]["data"]["content"]=new
        self.assertEqual(wanted,expected)
        self.assertEqual(prior["values"][0]["value"],old)
        self.assertEqual(p.prior_and_desired(self.operation(wanted,[{"path":path,"value":old}],p.digest(raw)),wanted)[1],raw)
    def test_graph_date_pair_and_markdown(self):
        for v in ("# Demo\n\n- Text","Temperatura 22 °C",""):self.assertTrue(p.display_value("content",v))
        for v in (" ","# ","-  ","Demo\n  ","www.example.org","https://example.org","{{ states('sensor.demo') }}"):self.assertFalse(p.display_value("content",v))
        card={"type":"statistics-graph","entities":["sensor.demo"],"period":"day","energy_date_selection":False}
        raw={"views":[{"cards":[card]}]}
        path=["views",0,"cards",0]
        edits=[{"path":path+["period"],"value":"auto"},{"path":path+["energy_date_selection"],"value":True}]
        prior,wanted=p.prior_and_desired(self.operation(raw,edits),raw)
        self.assertEqual(wanted["views"][0]["cards"][0],{**card,"period":"auto","energy_date_selection":True})
        undo=[{"path":v["path"],"value":v["value"]} for v in prior["values"]]
        self.assertEqual(p.prior_and_desired(self.operation(wanted,undo,p.digest(raw)),wanted)[1],raw)
        for cfg,edit in ((raw,edits[0]),(wanted,{"path":path+["energy_date_selection"],"value":False})):
            with self.assertRaises(BridgeError):p.prior_and_desired(self.operation(cfg,[edit]),cfg)
        self.assertTrue(p.card_valid({**card,"period":"auto","energy_date_selection":True}))
        self.assertFalse(p.card_valid({**card,"period":"auto"}))
