"""Focused R4/R5/R9 regression fixtures. Synthetic; no live HA or network."""
import copy
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from admin_reads import admin_read, config_projection
from dashboard_patch import digest, patch_candidates_page
from config_editor import patch_digest, patch_candidates, patch_prior_and_desired

SETTINGS={"extended_read":True,"read_scope":"all","core_reads":True}

class Remediation65Tests(unittest.TestCase):
    def test_dashboard_pages_cover_multiple_views_and_bind_revision(self):
        raw={"views":[{"title":"View "+str(i),"cards":[{"type":"tile","title":"Card "+str(j),"entity":"sensor.demo"} for j in range(24)]} for i in range(5)]}
        original=copy.deepcopy(raw)
        ws=Mock(return_value=raw)
        args={"dataset":"dashboard_config","dashboard":"dashboard-demo"}
        first=admin_read(SETTINGS,args,ws)
        revision=first["configuration_sha256"]
        self.assertEqual(revision,digest(raw))
        self.assertEqual(first["candidate_page"]["next_offset"],40)
        pages=[];offset=0
        while offset is not None:
            result=admin_read(SETTINGS,{**args,"offset":offset,"limit":17,"catalog_sha256":revision},ws)
            self.assertEqual(result["candidate_page"]["offset"],offset)
            pages.extend(result["patch_candidates"]["items"])
            offset=result["candidate_page"]["next_offset"]
        self.assertEqual(len(pages),245)
        self.assertEqual(len({tuple(x["path"]) for x in pages}),len(pages))
        self.assertIn({"path":["views",4,"cards",23,"entity"],"kind":"typed_field"},pages)
        self.assertEqual(raw,original)
        with self.assertRaisesRegex(BridgeError,"INVALID_ARGUMENTS"):
            admin_read(SETTINGS,{**args,"offset":1},ws)
        raw["views"][0]["title"]="Changed"
        with self.assertRaisesRegex(BridgeError,"CATALOG_CHANGED"):
            admin_read(SETTINGS,{**args,"offset":40,"catalog_sha256":revision},ws)
    def test_scan_limit_is_not_complete(self):
        raw={"views":[{"cards":[{"type":"tile"} for _ in range(999)]},{"cards":[{"type":"tile","title":"Beyond"}]}]}
        candidates,page=patch_candidates_page(raw)
        self.assertTrue(candidates["truncated"])
        self.assertTrue(page["scan_limited"])
        self.assertIsNone(page["next_offset"])
    def test_execution_setting_patch_preserves_complex_native_configuration(self):
        raw={"id":"123","alias":"Demo","description":"","mode":"queued","max":10,"max_exceeded":"warning",
             "triggers":[{"trigger":"state","entity_id":"sensor.demo"}],
             "actions":[{"variables":{"opaque":"{{ existing_template }}"}}]}
        original=copy.deepcopy(raw)
        def op(obj,edits,result=None):
            return {"action":"native_config_patch","target":"automation:123","configuration":json.dumps({"expected_sha256":patch_digest("automation","123",obj),"edits":edits,**({"result_sha256":result} if result is not None else {})})}
        edits=[{"path":["mode"],"value":"parallel"},{"path":["max"],"value":12},{"path":["max_exceeded"],"value":"silent"}]
        prior,wanted=patch_prior_and_desired(op(raw,edits),raw)
        self.assertEqual(wanted,{**raw,"mode":"parallel","max":12,"max_exceeded":"silent"})
        self.assertEqual(raw,original)
        self.assertEqual(patch_prior_and_desired(op(wanted,prior["values"],prior["sha256"]),wanted)[1],raw)
        hints=patch_candidates("automation",raw)["items"]
        for field in ("mode","max","max_exceeded"):
            self.assertIn({"path":[field],"kind":"execution_setting"},hints)
        for edit in ({"path":["mode"],"value":"single"},{"path":["max"],"value":21},{"path":["max"],"value":True}):
            with self.assertRaises(BridgeError):patch_prior_and_desired(op(raw,[edit]),raw)
        self.assertEqual(config_projection("automation_config","123",raw)["result"]["description"],"")
    def test_helper_update_candidate_complete_or_explicitly_unavailable(self):
        args={"dataset":"helper_configs","helper_type":"counter"}
        row={"id":"demo","name":"Demo","minimum":0,"maximum":10,"initial":1,"step":1,"restore":True}
        response=admin_read(SETTINGS,args,Mock(return_value=[row]))["items"][0]
        self.assertEqual(response["minimum"],0)
        self.assertEqual(response["maximum"],10)
        self.assertEqual(response["update_candidate"],{"scope":"validated_storage_configuration","configuration":{k:v for k,v in row.items() if k!="id"},"authorization_checked":False})
        unsupported=admin_read(SETTINGS,args,Mock(return_value=[{**row,"unknown":True}]))["items"][0]
        self.assertIsNone(unsupported["update_candidate"])
        private=admin_read(SETTINGS,{"dataset":"helper_configs","helper_type":"input_text"},Mock(return_value=[{"id":"demo","name":"Demo","min":0,"max":100,"mode":"password","initial":"synthetic-private"}]))["items"][0]
        self.assertIsNone(private["update_candidate"])
        self.assertNotIn("synthetic-private",json.dumps(private))

if __name__=="__main__":
    unittest.main()
