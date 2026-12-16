"""P70 regression fixtures for native shapes observed in owner HA."""
import copy
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from dashboard_patch import digest,prior_and_desired,patch_candidates_page
from config_editor import patch_digest,patch_prior_and_desired,patch_candidates,patch_value
from admin_reads import time_pattern_read_fields,filtered_tree,CONFIG_FIELDS,dashboard_projection

class Remediation70Tests(unittest.TestCase):
    def test_modern_mushroom_presentation_preserves_opaque_fields(self):
        card={"type":"custom:mushroom-template-card","primary":"{{ states('sensor.demo') }}","color":"amber","vertical":True,"tap_action":{"action":"fire-dom-event","browser_mod":{"service":"browser_mod.popup","data":{"content":{"type":"markdown","content":"opaque"}}}}}
        raw={"views":[{"cards":[card]}]}
        original=copy.deepcopy(raw)
        path=["views",0,"cards",0]
        edits=[{"path":path+["color"],"value":"teal"},{"path":path+["vertical"],"value":False}]
        op=lambda obj,edits,**kw:{"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps({"expected_sha256":digest(obj),"edits":edits,**kw})}
        prior,wanted=prior_and_desired(op(raw,edits),raw)
        self.assertEqual(raw,original)
        self.assertEqual(wanted["views"][0]["cards"][0],{**card,"color":"teal","vertical":False})
        inverse=[{"path":r["path"],"value":r["value"]} for r in prior["values"]]
        self.assertEqual(prior_and_desired(op(wanted,inverse,result_sha256=prior["sha256"]),wanted)[1],raw)
        candidates,_=patch_candidates_page(raw)
        self.assertTrue({"color","vertical"}<={r["path"][-1] for r in candidates["items"]})
        projected=dashboard_projection(card)
        self.assertEqual(projected["color"],"amber")
        self.assertIs(projected["vertical"],True)
        for value in ("{{ dynamic }}","https://example.invalid","a"*40,True):
            with self.assertRaises(BridgeError):prior_and_desired(op(raw,[{"path":path+["color"],"value":value}]),raw)
    def test_existing_queue_bound_and_inverse(self):
        raw={"id":"123","alias":"Demo","mode":"queued","max":30,"triggers":[{"trigger":"time_pattern","seconds":"/10"}],"actions":[{"variables":{"opaque":"{{ existing }}"}}]}
        edits=[{"path":["max"],"value":20}]
        op=lambda obj,edits,**kw:{"action":"native_config_patch","target":"automation:123","configuration":json.dumps({"expected_sha256":patch_digest("automation","123",obj),"edits":edits,**kw})}
        before,wanted=patch_prior_and_desired(op(raw,edits),raw)
        self.assertEqual(wanted,{**raw,"max":20})
        self.assertEqual(patch_prior_and_desired(op(wanted,before["values"],result_sha256=before["sha256"]),wanted)[1],raw)
        self.assertIn({"path":["max"],"kind":"execution_setting"},patch_candidates("automation",raw)["items"])
        for bad in (31,True,0,1.5):
            with self.assertRaises(BridgeError):patch_value("automation",["max"],bad)
        # Read compatibility is not permission to increase scheduling frequency.
        with self.assertRaises(BridgeError):patch_value("automation",["triggers",0,"seconds"],"/5")
    def test_read_only_native_time_pattern_literals(self):
        for key in ("trigger","platform"):
            raw={key:"time_pattern","seconds":"/10","minutes":"*","hours":23}
            self.assertEqual(time_pattern_read_fields(raw),{"hours":23,"minutes":"*","seconds":"/10"})
            self.assertEqual(filtered_tree(raw,CONFIG_FIELDS)["seconds"],"/10")
        for value in ("/0","/60","/01","/private","{{ now() }}",True,60):
            self.assertEqual(time_pattern_read_fields({"trigger":"time_pattern","seconds":value}),{})
        self.assertEqual(time_pattern_read_fields({"trigger":"state","seconds":"/10"}),{})
        self.assertEqual(time_pattern_read_fields({"trigger":"time_pattern","platform":"time_pattern","seconds":"/10"}),{})
if __name__=="__main__":unittest.main()
