"""P107: native point edits through verified control paths, no live HA."""
import copy
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import config_editor as c
import dashboard_patch as d

class NativeScopedEditorTests(unittest.TestCase):
    def fixture(self):
        opaque={"variables":{"x":"{{ existing_opaque_template }}"}}
        typed={"action":"number.set_value","target":{"entity_id":"number.demo"},"data":{"value":15}}
        return {"id":"123","alias":"Demo","triggers":[{"trigger":"time","at":"07:00"}],
                "actions":[{"choose":[{"conditions":[{"condition":"template","value_template":"{{ existing_opaque_template }}"},{"condition":"time","before":"22:00"}],
                                      "sequence":[{"if":[{"condition":"template","value_template":"{{ existing_opaque_template }}"}],
                                                   "then":[typed,opaque,{"delay":2}]}]}],"default":[opaque]}]}
    def op(self,raw,edits,domain="automation",result=None):
        key="123" if domain=="automation" else "demo"
        req={"expected_sha256":c.patch_digest(domain,key,raw),"edits":edits}
        if result is not None:req["result_sha256"]=result
        return {"action":"native_config_patch","target":domain+":"+key,"configuration":json.dumps(req)}
    def test_exact_native_dispatch_inverse_and_no_opaque_receipt(self):
        raw=self.fixture()
        paths=[["actions",0,"choose",0,"sequence",0,"then",0,"data","value"],
               ["actions",0,"choose",0,"conditions",1,"before"]]
        edits=[{"path":paths[0],"value":20},{"path":paths[1],"value":"21:00"}]
        op=self.op(raw,edits)
        state=[copy.deepcopy(raw)];sent=[];receipts=[]
        def read(path):
            self.assertEqual(path,"config/automation/config/123")
            return copy.deepcopy(state[0])
        def send(path,wanted):
            self.assertEqual(path,"config/automation/config/123")
            state[0]=copy.deepcopy(wanted);sent.append(path)
            return {"result":"ok"}
        prior=c.patch_inspect(op,read)
        self.assertNotIn("opaque",json.dumps(prior))
        stage,obs=c.patch_dispatch(op,prior,read,send,receipts.append,lambda f:f())
        self.assertEqual(stage,"done")
        self.assertEqual(len(sent),1)
        self.assertNotIn("opaque",json.dumps(obs))
        wanted=copy.deepcopy(raw)
        wanted["actions"][0]["choose"][0]["sequence"][0]["then"][0]["data"]["value"]=20
        wanted["actions"][0]["choose"][0]["conditions"][1]["before"]="21:00"
        self.assertEqual(state[0],wanted)
        self.assertEqual(c.patch_verify(op,receipts[0],read),obs)
        inverse=self.op(wanted,prior["values"],result=prior["sha256"])
        c.patch_dispatch(inverse,c.patch_inspect(inverse,read),read,send,receipts.append,lambda f:f())
        self.assertEqual(state[0],raw)
        self.assertEqual(len(sent),2)
    def test_stale_opaque_sibling_blocks_dispatch(self):
        raw=self.fixture()
        path=["actions",0,"choose",0,"sequence",0,"then",2,"delay"]
        op=self.op(raw,[{"path":path,"value":3}])
        prior=c.patch_inspect(op,lambda _:raw)
        raw["actions"][0]["default"].append({"delay":10})
        def forbidden(*args):self.fail("must not dispatch")
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):
            c.patch_dispatch(op,prior,lambda _:raw,forbidden,forbidden,lambda f:f())
    def test_no_scope_for_ambiguous_containers_or_opaque_owner(self):
        raw=self.fixture()
        steps=raw["actions"][0]["choose"][0]["sequence"][0]["then"]
        steps[1]["alias"]="Existing"
        steps[2]["enabled"]=False
        bad=copy.deepcopy(raw);bad["actions"][0]["action"]="number.set_value"
        path=["actions",0,"choose",0,"sequence",0,"then",2,"delay"]
        with self.assertRaises(BridgeError):c.patch_prior_and_desired(self.op(bad,[{"path":path,"value":3}]),bad)
        for path,val in [
            (["actions",0,"choose",0,"sequence",0,"then",1,"alias"],"New"),
            (["actions",0,"choose",0,"sequence",0,"then",2,"enabled"],True),
            (["actions",0,"choose",0,"conditions",0,"value_template"],"{{ is_state('binary_sensor.demo', 'on') }}"),
            (["actions",0,"choose",0,"sequence",0,"then","entries"],[{"delay":3}])]:
            with self.subTest(path=path):
                with self.assertRaises(BridgeError):c.patch_prior_and_desired(self.op(raw,[{"path":path,"value":val}]),raw)
    def test_script_group_and_large_native_record(self):
        raw={"sequence":[{"parallel":[{"delay":2},{"variables":{"opaque":"x"*80000}}]}]}
        path=["sequence",0,"parallel",0,"delay"]
        req=self.op(raw,[{"path":path,"value":3}],"script")
        prior,wanted=c.patch_prior_and_desired(req,raw)
        self.assertEqual(wanted["sequence"][0]["parallel"][1],raw["sequence"][0]["parallel"][1])
        self.assertEqual(c.patch_prior_and_desired(self.op(wanted,prior["values"],"script",prior["sha256"]),wanted)[1],raw)
        raw["sequence"][0]["parallel"][1]["variables"]["opaque"]="x"*c.MAX_NATIVE_PATCH_BYTES
        with self.assertRaises(BridgeError):c.patch_digest("script","demo",raw)
    def test_discovery_only_safe_nested_leaves(self):
        raw=self.fixture()
        candidates=c.patch_candidates("automation",raw)["items"]
        self.assertIn({"path":["actions",0,"choose",0,"sequence",0,"then",0,"data","value"],"kind":"action_parameter"},candidates)
        self.assertIn({"path":["actions",0,"choose",0,"conditions",1,"before"],"kind":"condition_time"},candidates)
        self.assertFalse(any(x["path"][-1] in ("entry","entries") and x["path"][0]=="actions" for x in candidates))
        self.assertNotIn("opaque",json.dumps(candidates))

class DashboardOpaqueDiscoveryTests(unittest.TestCase):
    def test_large_opaque_map_discovery_and_inverse(self):
        visual={**{"unknown_"+str(i):"{{ opaque }}" for i in range(24)},"width":20,"color":"#123456"}
        raw={"views":[{"title":"Main","cards":[{"type":"custom:chart-panel","appearance":visual}]}]}
        path=["views",0,"cards",0,"appearance","width"]
        candidates=d.patch_candidates(raw)
        self.assertIn({"path":path,"kind":"visual_leaf"},candidates["items"])
        self.assertNotIn("opaque",json.dumps(candidates))
        self.assertFalse(any(x["path"][-1]=="appearance" for x in candidates["items"]))
        def op(src,value,result=None):
            data={"expected_sha256":d.digest(src),"edits":[{"path":path,"value":value}]}
            if result is not None:data["result_sha256"]=result
            return {"action":"dashboard_patch","target":"dashboard-home","configuration":json.dumps(data)}
        prior,wanted=d.prior_and_desired(op(raw,30),raw)
        expected=copy.deepcopy(raw);expected["views"][0]["cards"][0]["appearance"]["width"]=30
        self.assertEqual(wanted,expected)
        self.assertEqual(d.prior_and_desired(op(wanted,20,prior["sha256"]),wanted)[1],raw)
    def test_discovery_budget_reports_truncation(self):
        # 48 eligible bounded names in an oversized map: partial discovery
        # must not silently claim coverage of the entire presentation map.
        raw={"views":[{"cards":[{"type":"custom:chart-panel","appearance":{"show_"+str(i):True for i in range(70)}}]}]}
        meta,page=d.patch_candidates_page(raw,offset=40)
        self.assertTrue(meta["truncated"])
        self.assertTrue(page["scan_limited"])

if __name__=="__main__":unittest.main()
