"""P69 focused synthetic dashboard and automation editor regressions."""
import copy
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from dashboard_patch import digest,prior_and_desired,patch_candidates as dash_candidates,typed_display_projection
from config_editor import patch_digest,patch_prior_and_desired,patch_candidates

class Remediation69Tests(unittest.TestCase):
    def test_title_card_literals_edit_preserve_action_and_opaque_siblings(self):
        card={"type":"custom:mushroom-title-card","title":"Camera","subtitle":"","alignment":"start","title_tap_action":{"action":"navigate","navigation_path":"/dashboard-demo/view"}}
        raw={"views":[{"cards":[card,{"type":"custom:unknown","other":"opaque"}]}]}
        original=copy.deepcopy(raw)
        path=["views",0,"cards",0]
        edits=[{"path":path+["subtitle"],"value":"Temperatura"},{"path":path+["alignment"],"value":"center"}]
        def op(obj,edits,result=None):
            return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps({"expected_sha256":digest(obj),"edits":edits,**({"result_sha256":result} if result is not None else {})})}
        prior,wanted=prior_and_desired(op(raw,edits),raw)
        self.assertEqual(raw,original)
        self.assertEqual(wanted["views"][0]["cards"][0],{**card,"subtitle":"Temperatura","alignment":"center"})
        inverse=[{"path":r["path"],"value":r["value"]} for r in prior["values"]]
        self.assertEqual(prior_and_desired(op(wanted,inverse,prior["sha256"]),wanted)[1],raw)
        self.assertEqual(typed_display_projection(card),{"subtitle":"","alignment":"start"})
        self.assertTrue({"subtitle","alignment"}<={r["path"][-1] for r in dash_candidates(raw)["items"]})
        template="{{ states('sensor.demo') }}"
        before,updated=prior_and_desired(op(raw,[{"path":path+["subtitle"],"value":template}]),raw)
        self.assertEqual(updated["views"][0]["cards"][0]["subtitle"],template)
        self.assertEqual(prior_and_desired(op(updated,[{"path":r["path"],"value":r["value"]} for r in before["values"]],before["sha256"]),updated)[1],raw)
        for bad in ("{{ states('input_text.demo') }}","https://example.invalid","token: private"):
            with self.assertRaises(BridgeError):prior_and_desired(op(raw,[{"path":path+["subtitle"],"value":bad}]),raw)
        with self.assertRaises(BridgeError):prior_and_desired(op(raw,[{"path":path+["alignment"],"value":"left"}]),raw)
        for other in ({"type":"tile","subtitle":"Demo","alignment":"start"},{"type":"custom:mushroom-title-card","title":"Demo"}):
            obj={"views":[{"cards":[other]}]}
            with self.assertRaises(BridgeError):prior_and_desired(op(obj,[edits[0]]),obj)
    def test_existing_step_metadata_exact_inverse_and_full_branch_validation(self):
        raw={"id":"123","alias":"Demo","triggers":[{"trigger":"state","entity_id":"sensor.demo","to":"on","alias":"Before","enabled":True}],"conditions":[{"condition":"and","conditions":[{"condition":"state","entity_id":"sensor.demo","state":"on","enabled":True}]}],"actions":[{"choose":[{"conditions":[{"condition":"state","entity_id":"sensor.demo","state":"on"}],"sequence":[{"delay":"00:01:00","alias":"Pause","enabled":False,"continue_on_error":False}]}]},{"variables":{"opaque":"{{ existing_template }}"}}]}
        original=copy.deepcopy(raw)
        edits=[{"path":["triggers",0,"alias"],"value":"After"},{"path":["conditions",0,"conditions",0,"enabled"],"value":False},{"path":["actions",0,"choose",0,"sequence",0,"enabled"],"value":True},{"path":["actions",0,"choose",0,"sequence",0,"continue_on_error"],"value":True}]
        def op(obj,edits,result=None):
            return {"action":"native_config_patch","target":"automation:123","configuration":json.dumps({"expected_sha256":patch_digest("automation","123",obj),"edits":edits,**({"result_sha256":result} if result is not None else {})})}
        before,wanted=patch_prior_and_desired(op(raw,edits),raw)
        self.assertEqual(raw,original)
        self.assertEqual(wanted["actions"][1],raw["actions"][1])
        self.assertEqual(patch_prior_and_desired(op(wanted,before["values"],before["sha256"]),wanted)[1],raw)
        paths={tuple(r["path"]) for r in patch_candidates("automation",raw)["items"]}
        self.assertTrue(all(tuple(e["path"]) in paths for e in edits))
        for bad in ({"path":["triggers",0,"enabled"],"value":"true"},{"path":["actions",1,"enabled"],"value":True},{"path":["actions",0,"choose",0,"sequence",0,"continue_on_timeout"],"value":True}):
            with self.assertRaises(BridgeError):patch_prior_and_desired(op(raw,[bad]),raw)
        opaque=copy.deepcopy(raw);opaque["actions"][1]["enabled"]=False
        with self.assertRaises(BridgeError):patch_prior_and_desired(op(opaque,[{"path":["actions",1,"enabled"],"value":True}]),opaque)

if __name__=="__main__":unittest.main()
