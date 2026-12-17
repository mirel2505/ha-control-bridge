"""P99 notification action and point-edit contract; no real messages sent."""
import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import config_editor as c
from bridge import BridgeError

class NativeNotification99(unittest.TestCase):
    def op(self,raw,path,value):
        return {"action":"native_config_patch","target":"automation:123","configuration":json.dumps({"expected_sha256":c.patch_digest("automation","123",raw),"edits":[{"path":path,"value":value}]})}
    def test_roundtrip(self):
        for step in ({"action":"persistent_notification.create","data":{"title":"Pompa","message":"Ciclu pornit"}},
                     {"action":"notify.send_message","target":{"entity_id":"notify.demo"},"data":{"title":"Pompa","message":"Ciclu pornit"}}):
            raw={"id":"123","alias":"Demo","triggers":[{"trigger":"state","entity_id":"binary_sensor.demo","to":"on"}],
                 "actions":[{"choose":[{"conditions":[{"condition":"state","entity_id":"binary_sensor.demo","state":"on"}],"sequence":[step]}]}],"initial_state":False}
            c.normalize("automation","123",raw)
            path=["actions",0,"choose",0,"sequence",0,"data","message"]
            prior,wanted=c.patch_prior_and_desired(self.op(raw,path,"Ciclu terminat"),raw)
            self.assertEqual(c.patch_node("automation",wanted,path)["message"],"Ciclu terminat")
            self.assertEqual(c.patch_prior_and_desired(self.op(wanted,path,prior["values"][0]["value"]),wanted)[1],raw)
            self.assertIn({"kind":"notification_text","path":path},c.patch_candidates("automation",raw)["items"])
    def test_reject(self):
        for step in (
            {"action":"notify.send_message","target":{"entity_id":"switch.demo"},"data":{"message":"Demo"}},
            {"action":"persistent_notification.create","data":{"message":"{{ states('sensor.demo') }}"}},
            {"action":"persistent_notification.create","data":{"message":"Demo","notification_id":"existing"}},
            {"action":"notify.mobile_app_demo","data":{"message":"Demo"}},
            {"action":"light.turn_on","data":{}},
        ):
            with self.assertRaises(BridgeError):c.action(step)
        raw={"id":"123","triggers":[{"trigger":"state","entity_id":"binary_sensor.demo","to":"on"}],"actions":[{"delay":5}]}
        with self.assertRaises(BridgeError):c.patch_prior_and_desired(self.op(raw,["actions",0,"data","message"],"Demo"),raw)
