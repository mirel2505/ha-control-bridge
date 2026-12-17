"""P94 native container layout snapshots and exact inverse."""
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

class Layout94(unittest.TestCase):
    def setUp(self):
        self.path=["views",0,"cards",0,"container_layout"]
        self.grid={"type":"grid","columns":3,"square":False}
        self.card={**self.grid,"title":"Home","cards":[{"type":"custom:demo","data":{"opaque":[1,2]}}]}
        self.raw={"views":[{"path":"home","cards":[self.card]}]}

    def test_roundtrip(self):
        for kind in ("vertical-stack","horizontal-stack","grid"):
            with self.subTest(kind=kind):
                state=copy.deepcopy(self.raw)
                receipts=[]
                def ws(action,data):
                    nonlocal state
                    if action=="lovelace/dashboards/list":
                        return [{"url_path":"dashboard-demo","mode":"storage"}]
                    self.assertEqual(data["url_path"],"dashboard-demo")
                    if action=="lovelace/config":return copy.deepcopy(state)
                    self.assertEqual(action,"lovelace/config/save")
                    state=copy.deepcopy(data["config"])
                def apply(request):
                    prior,_=p.prior_and_desired(request,state)
                    status,observed=p.dispatch(request,prior,ws,receipts.append,lambda run:run())
                    self.assertEqual(status,"done")
                    self.assertEqual(observed["sha256"],p.digest(state))
                    return prior["values"][0]["value"]
                self.assertIn({"kind":"typed_field","path":self.path},p.patch_candidates(state)["items"])
                old=apply(op(state,self.path,{"type":kind}))
                self.assertEqual(old,self.grid)
                self.assertEqual(state["views"][0]["cards"][0],{"type":kind,"title":"Home","cards":self.card["cards"]})
                apply(op(state,self.path,old,p.digest(self.raw)))
                self.assertEqual(state,self.raw)
                self.assertEqual(len(receipts),2)

    def test_reject(self):
        value={"type":"vertical-stack"}
        for request in (op(self.raw,self.path,value,hashed=False),op(self.raw,self.path,value,"0"*64),
                        op(self.raw,self.path,self.grid),op(self.raw,self.path[:-1]+["type"],"vertical-stack"),
                        op(self.raw,self.path,{**value,"square":False}),op(self.raw,self.path,{**self.grid,"cards":[]}),
                        op(self.raw,self.path,{**self.grid,"columns":True}),op(self.raw,self.path,{**self.grid,"square":0})):
            with self.assertRaises(BridgeError):p.prior_and_desired(request,self.raw)
        for extra in ({"columns":0},{"square":1},{"custom":True},{"type":"horizontal-stack"},{"cards":[]}):
            raw={"views":[{"cards":[{**self.card,**extra}]}]}
            with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,self.path,value),raw)

    def test_sections(self):
        card={**self.card,"grid_options":{"columns":"full","rows":"auto"}}
        raw={"views":[{"type":"sections","sections":[{"type":"grid","cards":[card]}]}]}
        path=["views",0,"sections",0,"cards",0,"container_layout"]
        _,wanted=p.prior_and_desired(op(raw,path,{"type":"horizontal-stack"}),raw)
        self.assertEqual(p.parent_node(wanted,path[:-1])["grid_options"],card["grid_options"])
        self.assertEqual(p.prior_and_desired(op(wanted,path,self.grid,p.digest(raw)),wanted)[1],raw)
