"""Synthetic tests for conditional Mushroom text and title fields."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

def op(raw,path,value,result=None,hashed=True):
    data={"edits":[{"path":path,"value":value}]}
    if hashed:data["expected_sha256"]=p.digest(raw)
    if result is not None:data["result_sha256"]=result
    return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}

class ConditionalLabels89(unittest.TestCase):
    def test_roundtrip(self):
        value="{{ 'Pornit' if is_state('binary_sensor.demo', 'on') else 'Oprit' }}"
        for kind,fields,required in (
            ("custom:mushroom-template-card",("primary","secondary"),"primary"),
            ("custom:mushroom-legacy-template-card",("primary","secondary"),"primary"),
            ("custom:mushroom-title-card",("title","subtitle"),"title"),
        ):
            for field in fields:
                path=["views",0,"cards",0,field]
                raw={"views":[{"cards":[{"type":kind,required:"Demo",field:"Demo","opaque":"fixture"}]}]}
                prior,wanted=p.prior_and_desired(op(raw,path,value),raw)
                self.assertEqual(p.node(wanted,path)[field],value)
                self.assertEqual(p.node(wanted,path)["opaque"],"fixture")
                self.assertEqual(p.prior_and_desired(op(wanted,path,"Demo",p.digest(raw)),wanted)[1],raw)
                self.assertIn({"path":path,"kind":"typed_field"},p.patch_candidates(wanted)["items"])
                self.assertNotIn(field,p.typed_display_projection(p.node(wanted,path)))
                self.assertTrue(p.card_valid({"type":kind,required:"Demo",field:value}))
                row=next(x for x in p.dashboard_template_coverage(wanted)["items"] if x["card_type"]==kind and x["field"]==field)
                self.assertEqual(row["template_eligible"],1)
                for invalid in (value.replace("binary_sensor.demo","input_text.demo"),value.replace("'Oprit'","'<b>Oprit</b>'"),value.replace("'Oprit'","'https://example.invalid'"),value.replace("'on'","'secret'"),value+"\n"):
                    with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,path,invalid),raw)
                missing=copy.deepcopy(raw);del missing["views"][0]["cards"][0][field]
                with self.assertRaises(BridgeError):p.prior_and_desired(op(missing,path,value),missing)
                wrong=copy.deepcopy(raw);wrong["views"][0]["cards"][0]["type"]="tile"
                with self.assertRaises(BridgeError):p.prior_and_desired(op(wrong,path,value),wrong)
                with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,path,value,hashed=False),raw)
                with self.assertRaises(BridgeError):p.prior_and_desired(op(wanted,path,"Demo",hashed=False),wanted)
