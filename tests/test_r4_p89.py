"""Synthetic tests for documented Legacy Mushroom badge fields."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

def op(raw,path,value,result=None):
    data={"expected_sha256":p.digest(raw),"edits":[{"path":path,"value":value}]}
    if result is not None:data["result_sha256"]=result
    return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}

class LegacyBadge89(unittest.TestCase):
    def test_roundtrip(self):
        kind="custom:mushroom-legacy-template-card"
        for field,old,other in (("badge_icon","mdi:check","mdi:close"),("badge_color","blue","amber")):
            value="{{ '"+old+"' if is_state('binary_sensor.demo', 'on') else '"+other+"' }}"
            path=["views",0,"cards",0,field]
            raw={"views":[{"cards":[{"type":kind,"primary":"Demo",field:old,"opaque":"fixture"}]}]}
            prior,wanted=p.prior_and_desired(op(raw,path,value),raw)
            self.assertEqual(p.node(wanted,path)[field],value)
            self.assertEqual(p.node(wanted,path)["opaque"],"fixture")
            self.assertEqual(p.prior_and_desired(op(wanted,path,old,p.digest(raw)),wanted)[1],raw)
            self.assertIn({"path":path,"kind":"typed_field"},p.patch_candidates(wanted)["items"])
            self.assertTrue(p.card_valid({"type":kind,"primary":"Demo",field:value}))
            self.assertFalse(p.display_value(field,value))
            self.assertTrue(p.display_value(field,old))
            coverage=p.dashboard_template_coverage(wanted)
            row=next(x for x in coverage["items"] if x["card_type"]==kind and x["field"]==field)
            self.assertEqual(row["template_eligible"],1)
            missing=copy.deepcopy(raw);del missing["views"][0]["cards"][0][field]
            with self.assertRaises(BridgeError):p.prior_and_desired(op(missing,path,value),missing)
            with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,path,"https://example.invalid"),raw)
        self.assertFalse(p.card_valid({"type":kind,"primary":"Demo","badge_text":"Demo"}))
        self.assertFalse(p.card_valid({"type":kind,"primary":"Demo","features_position":"inline"}))
