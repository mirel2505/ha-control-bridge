"""P84 bounded composed template regression, synthetic only."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

VALID=["{{ states('sensor.temp') }}","Temperatura: {{ states('sensor.temp') | float(0) | round(1) }} °C","{{ states('sensor.temp') }} °C - {{ states('sensor.humidity') }} %","Tur {{ state_attr('climate.demo','temperature') }} °C","{{ has_value('sensor.demo') }} - {{ is_state('binary_sensor.demo','on') }}","{{ states('sensor.a') }} - {{ states('sensor.b') }} - {{ states('sensor.c') }}"]
VALID.append("{{ states('sensor.a') }} / {{ states('sensor.b') }}")
INVALID=["{{ states('sensor.a') }} {{ states('sensor.b') }} {{ states('sensor.c') }} {{ states('sensor.d') }}","A {{ states('sensor.a') }} {% if true %}X{% endif %}","{{ states('sensor.a') }} {# comment #}","{{ states('sensor.a') }} {{ cycler.__init__ }}","{{ states('sensor.a') }} {{ states('input_text.demo') }}","{{ states('sensor.a') }} {{ state_attr('sensor.demo','access_token') }}","{{ states('sensor.a') }} {{ states('sensor.b') | safe }}","{{ states('sensor.a') }} https://example.invalid","{{ states('sensor.a') }} <b>HTML</b>","{{ states('sensor.a') }} {{ states('sensor.b')","{{ states('sensor.a') }} {{ states('sensor.b') + 1 }}","{{ states('sensor.a') }} {{ states('sensor.b') }} xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx","{{ states('sensor.a') }} secret","{{ states('sensor.a') }} {{ states('sensor.b') }}\nmore","{{ states('sensor.a') }} {{ states('sensor.b') }} }"]
INVALID.extend(["{{ states('sensor.a') }}\n","\n{{ states('sensor.a') }}","{{ states('sensor.a') }}\r"])
class ComposedTemplate84(unittest.TestCase):
    def op(self,raw,path,value,result=None):
        data={"expected_sha256":p.digest(raw),"edits":[{"path":path,"value":value}]}
        if result is not None:data["result_sha256"]=result
        return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}
    def test_roundtrip(self):
        for kind in ("custom:mushroom-template-card","custom:mushroom-legacy-template-card"):
            for field in ("primary","secondary"):
                path=["views",0,"cards",0,field]
                raw={"views":[{"cards":[{"type":kind,"primary":"Demo",field:"Temperatura veche","opaque":"fixture-private"}]}]}
                for value in VALID:
                    self.assertTrue(p.template(value))
                    prior,wanted=p.prior_and_desired(self.op(raw,path,value),raw)
                    expected=copy.deepcopy(raw);expected["views"][0]["cards"][0][field]=value
                    self.assertEqual(wanted,expected)
                    self.assertEqual(p.prior_and_desired(self.op(wanted,path,"Temperatura veche",p.digest(raw)),wanted)[1],raw)
                    self.assertNotIn(field,p.typed_display_projection(expected["views"][0]["cards"][0]))
                    self.assertIn({"path":path,"kind":"typed_field"},p.patch_candidates(wanted)["items"])
                    self.assertTrue(p.card_valid({"type":kind,"primary":"Demo",field:value}))
                for value in INVALID:
                    self.assertFalse(p.template(value))
                    with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,path,value),raw)
