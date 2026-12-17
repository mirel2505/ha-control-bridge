"""P95 typed template syntax and exact round trip."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

class Templates95(unittest.TestCase):
    def op(self,raw,path,value,hashed=True,result=None):
        data={"edits":[{"path":path,"value":value}]}
        if hashed:data["expected_sha256"]=p.digest(raw)
        if result is not None:data["result_sha256"]=result
        return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}
    def roundtrip(self,kind,field,old,value):
        card={"type":kind,field:old,"opaque":{"preserve":[1,2]}}
        cases=[
            ({"views":[{"cards":[card]}]},["views",0,"cards",0,field]),
            ({"views":[{"type":"sections","sections":[{"type":"grid","cards":[card]}]}]},["views",0,"sections",0,"cards",0,field]),
            ({"views":[{"cards":[{"type":"custom:mushroom-template-card","primary":"Popup","tap_action":{"action":"fire-dom-event","browser_mod":{"service":"browser_mod.popup","data":{"content":card}}}}]}]},["views",0,"cards",0,"popup",field]),
        ]
        for raw,path in cases:
            prior,wanted=p.prior_and_desired(self.op(raw,path,value),raw)
            self.assertEqual(prior["values"][0]["value"],old)
            self.assertEqual(p.node(wanted,path)[field],value)
            self.assertEqual(p.node(wanted,path)["opaque"],card["opaque"])
            self.assertEqual(p.prior_and_desired(self.op(wanted,path,old,result=p.digest(raw)),wanted)[1],raw)
            self.assertIn({"kind":"typed_field","path":path},p.patch_candidates(wanted)["items"])
            with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,path,value,False),raw)
            with self.assertRaises(BridgeError):p.prior_and_desired(self.op(wanted,path,old,False),wanted)
    def test_choice(self):
        for kind,field,yes,no in [
            ("custom:mushroom-template-card","primary","Online","Offline"),
            ("custom:mushroom-template-card","color","green","red"),
            ("custom:mushroom-legacy-template-card","icon_color","green","red"),
            ("custom:mushroom-title-card","title","Online","Offline")]:
            for condition in ['is_state("sensor.demo", "on")','not has_value("sensor.demo")',
                              'states("sensor.demo") == "on"', 'states("sensor.demo") != "off"',
                              '(states("sensor.demo") | float(0)) >= 21.5',
                              "state_attr('climate.demo', 'current_temperature') | float(0) < -5"]:
                self.roundtrip(kind,field,no,'{{ "'+yes+'" if '+condition+' else "'+no+'" }}')
    def test_text_and_markdown(self):
        for kind,field in [("custom:mushroom-template-card","primary"),("custom:mushroom-legacy-template-card","secondary"),("custom:mushroom-title-card","title"),("custom:mushroom-title-card","subtitle")]:
            for value in ['{{ states("sensor.demo") }}','Tur {{ state_attr("climate.demo", "current_temperature") | float(0) | round(1) }} °C']:
                self.roundtrip(kind,field,"Demo",value)
        for attr in ("temperature","current_temperature","humidity","brightness","percentage","current_position","current","voltage","power","energy"):
            value='## Valoare\n{{ state_attr("sensor.demo", "'+attr+'") | float(0) | round(2) }}'
            self.roundtrip("markdown","content","Demo",value)
            self.assertFalse(p.display_value("content",value))
    def test_reject(self):
        for value in ['{{ states("input_text.demo") }}','{{ states("sensor.api_key") }}',
            '{{ "Online" if states("sensor.demo") == "on" else "https://example.invalid" }}',
            '{{ "Online" if states("sensor.demo") | float(0) > 1+1 else "Offline" }}',
            '{{ "Online" if states("sensor.demo") | float(0) > ١ else "Offline" }}']:
            raw={"views":[{"cards":[{"type":"custom:mushroom-template-card","primary":"Demo"}]}]}
            with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,["views",0,"cards",0,"primary"],value),raw)
