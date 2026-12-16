"""P86 bounded Mushroom Title templates, synthetic fixtures."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

VALID=["{{ states('sensor.temp') }}","Tur {{ states('sensor.temp') }} °C","{{ has_value('sensor.demo') }} - {{ is_state('binary_sensor.demo','on') }}"]
class TitleTemplate86(unittest.TestCase):
    def op(self,raw,path,value,result=None,hashed=True):
        data={"edits":[{"path":path,"value":value}]}
        if hashed:data["expected_sha256"]=p.digest(raw)
        if result is not None:data["result_sha256"]=result
        return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}
    def test_roundtrip(self):
        for field in ("title","subtitle"):
            path=["views",0,"cards",0,field]
            raw={"views":[{"cards":[{"type":"custom:mushroom-title-card","title":"Demo",field:"Demo","opaque":"fixture-private"}]}]}
            for value in VALID:
                prior,wanted=p.prior_and_desired(self.op(raw,path,value),raw)
                expected=copy.deepcopy(raw);expected["views"][0]["cards"][0][field]=value
                self.assertEqual(wanted,expected)
                self.assertEqual(p.prior_and_desired(self.op(wanted,path,"Demo",p.digest(raw)),wanted)[1],raw)
                self.assertNotIn(field,p.typed_display_projection(expected["views"][0]["cards"][0]))
                self.assertIn({"path":path,"kind":"typed_field"},p.patch_candidates(wanted)["items"])
                self.assertTrue(p.card_valid({"type":"custom:mushroom-title-card","title":"Demo",field:value}))
                with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,path,value,hashed=False),raw)
                with self.assertRaises(BridgeError):p.prior_and_desired(self.op(wanted,path,"Demo",hashed=False),wanted)
                missing=copy.deepcopy(raw);del missing["views"][0]["cards"][0][field]
                with self.assertRaises(BridgeError):p.prior_and_desired(self.op(missing,path,value),missing)
                wrong=copy.deepcopy(raw);wrong["views"][0]["cards"][0]["type"]="grid"
                with self.assertRaises(BridgeError):p.prior_and_desired(self.op(wrong,path,value),wrong)
            for value in ("{{ states('input_text.demo') }}","{% if true %}X{% endif %}","{{ states('sensor.a') + 1 }}","{{ states('sensor.a') }}\n"):
                with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,path,value),raw)
        self.assertFalse(p.card_valid({"type":"grid","title":VALID[0],"cards":[{"type":"entity","entity":"sensor.demo"}]}))
