"""P86 equivalent Sections cross-view moves of known presentation leaves."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

def view(path,cards):
    return {"type":"sections","path":path,"sections":[{"type":"grid","cards":cards}]}
def operation(raw,source,index,target,position,result=None):
    data={"expected_sha256":p.digest(raw),"edits":[{"path":source,"index":index,"move":{"path":target,"index":position}}]}
    if result is not None:data["result_sha256"]=result
    return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}
class SectionsMove86(unittest.TestCase):
    def test_exact_roundtrip(self):
        source=["views",0,"sections",0,"cards"];target=["views",1,"sections",0,"cards"]
        for kind in ("custom:mushroom-template-card","custom:mushroom-legacy-template-card","custom:mushroom-title-card","custom:mushroom-entity-card","markdown","statistics-graph"):
            card={"type":kind,"opaque_fixture":{"unchanged":True},"grid_options":{"columns":6}}
            raw={"views":[view("home",[card]),view("other",[])]}
            self.assertFalse(p.card_valid(card))
            prior,wanted=p.prior_and_desired(operation(raw,source,0,target,0),raw)
            self.assertEqual(wanted["views"][1]["sections"][0]["cards"],[card])
            self.assertEqual(wanted["views"][0]["sections"][0]["cards"],[])
            self.assertEqual(prior["values"][0]["item_sha256"],p.digest(card))
            self.assertNotIn("opaque_fixture",json.dumps(prior))
            self.assertEqual(p.prior_and_desired(operation(wanted,target,0,source,0,p.digest(raw)),wanted)[1],raw)
    def test_reject_unsupported_context_and_types(self):
        source=["views",0,"sections",0,"cards"];target=["views",1,"sections",0,"cards"]
        for card in ({"type":"custom:unknown-card","opaque_fixture":True},{"type":"custom:mushroom-template-card","card":{"type":"entity"}},{"type":"markdown","view_layout":{"position":"main"},"opaque_fixture":True}):
            raw={"views":[view("home",[card]),view("other",[])]}
            with self.assertRaises(BridgeError):p.prior_and_desired(operation(raw,source,0,target,0),raw)
        card={"type":"custom:mushroom-template-card","opaque_fixture":True}
        for path in ("home",None):
            raw={"views":[view("home",[card]),view(path,[])]}
            with self.assertRaises(BridgeError):p.prior_and_desired(operation(raw,source,0,target,0),raw)
        raw={"views":[view("home",[card]),view("other",[{"type":"grid","cards":[{"type":"entity","entity":"sensor.demo"}]}])]}
        nested=target+[0,"cards"]
        prior,moved=p.prior_and_desired(operation(raw,source,0,nested,0),raw)
        self.assertEqual(moved["views"][1]["sections"][0]["cards"][0]["cards"][0],card)
        self.assertEqual(p.prior_and_desired(operation(moved,nested,0,source,0,p.digest(raw)),moved)[1],raw)
