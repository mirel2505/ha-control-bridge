"""P90 synthetic native cross-context exact moves; no live HA required."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

def op(raw,edit,result=None):
    data={"expected_sha256":p.digest(raw),"edits":[edit]}
    if result is not None:data["result_sha256"]=result
    return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}

def popup(content):
    return {"type":"custom:mushroom-template-card","primary":"Demo","tap_action":{"action":"fire-dom-event","browser_mod":{"service":"browser_mod.popup","data":{"title":"Demo","content":content}}}}

class CrossContext90(unittest.TestCase):
    def assert_move(self,raw,edit,item):
        prior,wanted=p.prior_and_desired(op(raw,edit),raw)
        entry=prior["values"][0]
        self.assertEqual(entry["item_sha256"],p.digest(item))
        source,target=p.move_after_paths(edit)
        self.assertEqual(p.array_at(wanted,target)[edit["move"]["index"]],item)
        observed=p.move_observed(wanted,edit)
        self.assertEqual(observed["item_sha256"],entry["item_sha256"])
        self.assertEqual(observed["source_count"],entry["source_count"]-1)
        self.assertEqual(observed["target_count"],entry["target_count"]+1)
        inverse={"path":target,"index":edit["move"]["index"],"move":{"path":source,"index":edit["index"]}}
        self.assertEqual(p.prior_and_desired(op(wanted,inverse,p.digest(raw)),wanted)[1],raw)
    def test_sections_and_stack(self):
        for kind in ("custom:mushroom-template-card","custom:mushroom-legacy-template-card","custom:mushroom-title-card","custom:mushroom-entity-card","markdown","statistics-graph","history-graph","entities"):
            item={"type":kind,"opaque":{"fixture":True},"grid_options":{"columns":2,"rows":"auto"}}
            raw={"views":[{"type":"sections","path":"home","sections":[{"type":"grid","cards":[item,{"type":"grid","cards":[{"type":"entity","entity":"sensor.demo"}]}]}]}]}
            path=["views",0,"sections",0,"cards"]
            edit={"path":path,"index":0,"move":{"path":path+[1,"cards"],"index":0}}
            self.assert_move(raw,edit,item)
            for extra in ({"view_layout":{"position":"sidebar"}},{"grid_options":{"columns":True}},{"grid_options":{"unknown":1}},{"card":{"type":"entity","entity":"sensor.demo"}}):
                bad=copy.deepcopy(raw);bad["views"][0]["sections"][0]["cards"][0].update(extra)
                with self.assertRaises(BridgeError):p.prior_and_desired(op(bad,edit),bad)
            bad=copy.deepcopy(raw);del bad["views"][0]["path"]
            with self.assertRaises(BridgeError):p.prior_and_desired(op(bad,edit),bad)
    def test_cross_view_and_popup(self):
        item={"type":"custom:mushroom-template-card","primary":"Demo","opaque":{"fixture":True}}
        path=["views",0,"sections",0,"cards"];target=["views",1,"cards"]
        raw={"views":[{"type":"sections","path":"home","sections":[{"type":"grid","cards":[item]}]},{"type":"masonry","path":"other","cards":[]}]}
        edit={"path":path,"index":0,"move":{"path":target,"index":0}}
        self.assert_move(raw,edit,item)
        equivalent={"views":[{"type":"masonry","path":"home","cards":[item]},{"type":"masonry","path":"other","cards":[]}]}
        self.assert_move(equivalent,{"path":["views",0,"cards"],"index":0,"move":{"path":["views",1,"cards"],"index":0}},item)
        bad=copy.deepcopy(raw);bad["views"][1]["path"]="home"
        with self.assertRaises(BridgeError):p.prior_and_desired(op(bad,edit),bad)
        bad=copy.deepcopy(raw);bad["views"][0]["sections"][0]["cards"][0]["grid_options"]={"columns":2}
        with self.assertRaises(BridgeError):p.prior_and_desired(op(bad,edit),bad)
        raw={"views":[{"type":"masonry","path":"home","cards":[popup({"type":"vertical-stack","cards":[item,{"type":"grid","cards":[{"type":"entity","entity":"sensor.demo"}]}]})]}]}
        path=["views",0,"cards",0,"popup","cards"]
        edit={"path":path,"index":0,"move":{"path":path+[1,"cards"],"index":0}}
        self.assert_move(raw,edit,item)
        crossing={"path":path,"index":0,"move":{"path":["views",0,"cards"],"index":0}}
        with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,crossing),raw)
