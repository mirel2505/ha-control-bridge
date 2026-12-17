"""Synthetic dashboard fixtures; no Home Assistant instance is needed."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

VALID=["{{ state_attr('sensor.demo','temperature') | float(0) }}","{{ states('sensor.temp') | float(0) }}","## Temperatura\nTur {{ states('sensor.temp') | float(0) | round(1) }} °C","- Tur {{ states('sensor.temp') | int(0) }}\n- Retur {{ states('sensor.retur') | float(-1) }}"]
INVALID=["{{ states('sensor.temp') }}","{{ states('input_text.demo') | float(0) }}","{{ states('sensor.a') | float(0) | round(7) }}","{{ states('sensor.a') | float(0) | safe }}","{% if true %}X{% endif %}","<b>{{ states('sensor.a') | float(0) }}</b>","www.example.invalid {{ states('sensor.a') | float(0) }}","{{ states('sensor.a') | float(0) }}\n{{ states('sensor.b') | float(0) }}\n{{ states('sensor.c') | float(0) }}\n{{ states('sensor.d') | float(0) }}","{{ states('sensor.a') | float(0) }}\n  ","{{ states('sensor.a') | float(١) }}"]

def popup(content):
    return {"type":"custom:mushroom-template-card","primary":"Demo","tap_action":{"action":"fire-dom-event","browser_mod":{"service":"browser_mod.popup","data":{"title":"Demo","content":content}}}}

class Dashboard87(unittest.TestCase):
    def op(self,raw,path,value,result=None):
        data={"expected_sha256":p.digest(raw),"edits":[{"path":path,"value":value}]}
        if result is not None:data["result_sha256"]=result
        return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}
    def test_numeric_markdown(self):
        for value in VALID:
            self.assertTrue(p.markdown_content(value))
            self.assertFalse(p.display_value("content",value))
            self.assertTrue(p.card_valid({"type":"markdown","content":value}))
            for raw,path in [
                ({"views":[{"cards":[{"type":"markdown","content":"Demo","opaque":"fixture"}]}]},["views",0,"cards",0,"content"]),
                ({"views":[{"type":"sections","sections":[{"type":"grid","cards":[{"type":"markdown","content":"Demo","opaque":"fixture"}]}]}]},["views",0,"sections",0,"cards",0,"content"]),
                ({"views":[{"cards":[popup({"type":"markdown","content":"Demo","opaque":"fixture"})]}]},["views",0,"cards",0,"popup","content"]),
            ]:
                prior,wanted=p.prior_and_desired(self.op(raw,path,value),raw)
                self.assertEqual(p.node(wanted,path)["content"],value)
                self.assertEqual(p.node(wanted,path)["opaque"],"fixture")
                self.assertEqual(p.prior_and_desired(self.op(wanted,path,"Demo",p.digest(raw)),wanted)[1],raw)
                self.assertIn({"path":path,"kind":"typed_field"},p.patch_candidates(wanted)["items"])
        for value in INVALID:
            self.assertFalse(p.markdown_content(value))
            self.assertFalse(p.card_valid({"type":"markdown","content":value}))
    def test_coverage_counts_without_values(self):
        raw={"views":[{"cards":[
            {"type":"markdown","content":"Demo"},
            {"type":"markdown","content":VALID[0]},
            {"type":"markdown","content":INVALID[0]},
            {"type":"markdown","content":123},
            popup({"type":"markdown","content":VALID[1]}),
            {"type":"custom:mushroom-title-card","title":"Demo","subtitle":"{{ states('sensor.demo') }}"},
            {"type":"custom:unknown","primary":"ignored"},
        ]}]}
        result=p.dashboard_template_coverage(raw)
        self.assertFalse(result["truncated"])
        rows={(x["card_type"],x["field"]):x for x in result["items"]}
        row=rows[("markdown","content")]
        self.assertEqual([row[k] for k in ("literal_eligible","template_eligible","template_unsupported","other_unsupported")],[1,2,1,1])
        self.assertEqual(rows[("custom:mushroom-title-card","subtitle")]["template_eligible"],1)
        self.assertNotIn(("custom:unknown","primary"),rows)
        self.assertNotIn("sensor.demo",json.dumps(result))
        self.assertNotIn("sensor.temp",json.dumps(result))
        limited=p.dashboard_template_coverage({"views":[{"cards":[{"type":"markdown","content":"Demo"} for _ in range(1001)]}]})
        self.assertTrue(limited["truncated"])
        self.assertEqual(limited["visited_nodes"],1000)
