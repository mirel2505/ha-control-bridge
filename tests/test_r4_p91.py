"""P91 synthetic exact native container relocation and layout conversion."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

def op(raw,edit,result=None,hashed=True):
    data={"edits":[edit]}
    if hashed:data["expected_sha256"]=p.digest(raw)
    if result is not None:data["result_sha256"]=result
    return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}

def popup(content):
    return {"type":"custom:mushroom-template-card","primary":"Demo","tap_action":{"action":"fire-dom-event","browser_mod":{"service":"browser_mod.popup","data":{"title":"Demo","content":content}}}}

def container(kind):
    return {"type":kind,"cards":[{"type":"custom:mushroom-template-card","primary":"Demo","opaque":{"fixture":[1,2]}},{"type":"entity","entity":"sensor.demo"}]}

class Containers91(unittest.TestCase):
    def assert_move(self,raw,edit,item):
        prior,wanted=p.prior_and_desired(op(raw,edit),raw)
        entry=prior["values"][0]
        self.assertEqual(entry["item_sha256"],p.digest(item))
        source,target=p.move_after_paths(edit)
        self.assertEqual(p.array_at(wanted,target)[edit["move"]["index"]],item)
        observed=p.move_observed(wanted,edit)
        self.assertEqual(observed["item_sha256"],entry["item_sha256"])
        inverse={"path":target,"index":edit["move"]["index"],"move":{"path":source,"index":edit["index"]}}
        self.assertEqual(p.prior_and_desired(op(wanted,inverse,p.digest(raw)),wanted)[1],raw)
    def test_move_nested(self):
        for kind in ("grid","vertical-stack","horizontal-stack"):
            item={"type":kind,"cards":[container("vertical-stack")]}
            path=["views",0,"sections",0,"cards"]
            raw={"views":[{"type":"sections","path":"home","sections":[{"type":"grid","cards":[item,container("grid")]}]}]}
            edit={"path":path,"index":0,"move":{"path":path+[1,"cards"],"index":1}}
            self.assert_move(raw,edit,item)
            for extra in ({"view_layout":{"position":"sidebar"}},{"cards":[{"type":"custom:unknown"}]},{"columns":True},{"grid_options":{"unknown":1}}):
                bad=copy.deepcopy(raw);bad["views"][0]["sections"][0]["cards"][0].update(extra)
                with self.assertRaises(BridgeError):p.prior_and_desired(op(bad,edit),bad)
            path=["views",0,"cards",0,"popup","cards"]
            raw={"views":[{"type":"masonry","path":"home","cards":[popup({"type":"vertical-stack","cards":[item,container("grid")]})]}]}
            edit={"path":path,"index":0,"move":{"path":path+[1,"cards"],"index":1}}
            self.assert_move(raw,edit,item)
            with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,{"path":path,"index":0,"move":{"path":["views",0,"cards"],"index":0}}),raw)
    def test_layout(self):
        for old in ("grid","vertical-stack","horizontal-stack"):
            for value in ("grid","vertical-stack","horizontal-stack"):
                if old==value:continue
                item=container(old)
                for raw,path in (
                    ({"views":[{"type":"sections","path":"home","sections":[{"type":"grid","cards":[item]}]}]},["views",0,"sections",0,"cards",0,"type"]),
                    ({"views":[{"type":"masonry","path":"home","cards":[popup(item)]}]},["views",0,"cards",0,"popup","type"]),
                    ({"views":[{"type":"masonry","path":"home","cards":[{"type":"conditional","card":item}]}]},["views",0,"cards",0,"card","type"]),
                ):
                    edit={"path":path,"value":value}
                    prior,wanted=p.prior_and_desired(op(raw,edit),raw)
                    self.assertEqual(prior["values"][0]["value"],old)
                    self.assertEqual(p.node(wanted,path)["cards"],item["cards"])
                    self.assertEqual(p.node(wanted,path)["type"],value)
                    self.assertEqual(p.prior_and_desired(op(wanted,{"path":path,"value":old},p.digest(raw)),wanted)[1],raw)
                    candidates=p.patch_candidates(wanted)
                    self.assertIn({"path":path,"kind":"typed_field"},candidates["items"])
                    with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,edit,hashed=False),raw)
                    bad=copy.deepcopy(raw);p.parent_node(bad,path[:-1])["columns"]=2
                    with self.assertRaises(BridgeError):p.prior_and_desired(op(bad,edit),bad)
        raw={"views":[{"type":"masonry","path":"home","cards":[{"type":"custom:wrapper","card":container("grid")}]}]}
        with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,{"path":["views",0,"cards",0,"card","type"],"value":"vertical-stack"}),raw)
