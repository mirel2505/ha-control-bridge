"""P83 synthetic card move rebase and exact inverse."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

class AncestorMove83(unittest.TestCase):
    def op(self,raw,edit,result=None):
        data={"expected_sha256":p.digest(raw),"edits":[edit]}
        if result is not None:data["result_sha256"]=result
        return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}
    def test_roundtrip(self):
        for container,index,position in ((2,0,1),(0,2,0),(1,0,2),(0,1,1)):
            for mode in ("view","section","popup"):
                cards=[{"type":"tile","entity":"sensor.demo_"+str(i)} for i in range(4)]
                children=[{"type":"tile","entity":"sensor.child_"+str(i)} for i in range(3)]
                cards[container]={"type":"vertical-stack","cards":children}
                if mode=="view":
                    raw={"views":[{"cards":cards}]};root=["views",0,"cards"]
                elif mode=="section":
                    raw={"views":[{"type":"sections","sections":[{"type":"grid","cards":cards}]}]};root=["views",0,"sections",0,"cards"]
                else:
                    raw={"views":[{"cards":[{"type":"tile","entity":"sensor.demo","tap_action":{"action":"fire-dom-event","browser_mod":{"service":"browser_mod.popup","data":{"content":{"type":"vertical-stack","cards":cards}}}}}]}]}
                    root=["views",0,"cards",0,"popup","cards"]
                edit={"path":root,"index":index,"move":{"path":root+[container,"cards"],"index":position}}
                expected=copy.deepcopy(raw);outer=p.array_at(expected,root);dest=outer[container]["cards"];moved=outer.pop(index);dest.insert(position,moved)
                prior,wanted=p.prior_and_desired(self.op(raw,edit),raw)
                self.assertEqual(wanted,expected)
                obs=p.move_observed(wanted,edit)
                self.assertEqual(obs["item_sha256"],prior["values"][0]["item_sha256"])
                self.assertEqual((obs["source_count"],obs["target_count"]),(3,4))
                shifted=container-int(container>index)
                inverse={"path":root+[shifted,"cards"],"index":position,"move":{"path":root,"index":index}}
                self.assertEqual(p.prior_and_desired(self.op(wanted,inverse,p.digest(raw)),wanted)[1],raw)
                with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,{"path":root,"index":container,"move":{"path":root+[container,"cards"],"index":0}}),raw)
