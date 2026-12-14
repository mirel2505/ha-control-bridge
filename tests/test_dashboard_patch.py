import copy
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import system_operations as s
import dashboard_patch as p
ID="a"*32
class DashboardPatchTests(unittest.TestCase):
    def fixture(self):
        raw={"views":[{"title":"Main","cards":[{"type":"custom:mushroom-template-card","primary":"Old","secondary":"{% set a=1 %}{{ a }}","tap_action":{"action":"fire-dom-event","browser_mod":{"service":"browser_mod.popup","data":{"content":{"type":"custom:unsupported","private":"synthetic"}}}}},{"type":"custom:unsupported","some_unknown_field":True}]}]}
        state=[raw];writes=[]
        def ws(cmd,args):
            if cmd=="lovelace/dashboards/list":return [{"url_path":"dashboard-acasa","mode":"storage"}]
            if cmd=="lovelace/config":return copy.deepcopy(state[0])
            if cmd=="lovelace/config/save":
                writes.append(copy.deepcopy(args["config"]));state[0]=copy.deepcopy(args["config"]);return None
            raise AssertionError(cmd)
        return state,ws,writes
    def op(self,value="New"):
        return {"action":"dashboard_patch","target":"dashboard-acasa","configuration":json.dumps({"edits":[{"path":["views",0,"cards",0,"primary"],"value":value}]})}
    def test_exact_patch_preserves_all_other_content_and_receipt(self):
        state,ws,writes=self.fixture();original=copy.deepcopy(state[0]);op=self.op("{{ states('sensor.demo') | float(0) | round(1) }}")
        prior=s.inspect(op,ws=ws)
        self.assertNotIn("synthetic",json.dumps(prior))
        evidence=Mock()
        stage,obs=s.dispatch(op,ID,ws,prior=prior,receipt=evidence)
        self.assertEqual(stage,"done")
        original["views"][0]["cards"][0]["primary"]="{{ states('sensor.demo') | float(0) | round(1) }}"
        self.assertEqual(writes,[original])
        self.assertEqual(s.reconcile({"id":ID,"operation":{**op,"prior":prior}},evidence.call_args.args[0],ws),obs)
    def test_no_arbitrary_template_or_stale_overwrite(self):
        for value in ("{{ cycler.__init__.__globals__ }}","{{ states('input_text.secret') }}","{{ state_attr('sensor.demo','access_token') }}"):
            with self.assertRaises(BridgeError):s.parse(self.op(value))
        state,ws,writes=self.fixture();op=self.op();prior=s.inspect(op,ws=ws)
        state[0]["views"][0]["cards"][1]["some_unknown_field"]=False
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):s.dispatch(op,ID,ws,prior=prior)
        self.assertEqual(writes,[])
        bad={**op,"configuration":json.dumps({"edits":[{"path":["views",0,"cards",0,"secondary"],"value":"Replacement"}]})}
        with self.assertRaisesRegex(BridgeError,"DASHBOARD_FIELD_UNSUPPORTED"):s.inspect(bad,ws=ws)

    def test_hash_bound_inverse_restores_existing_and_absent_fields(self):
        state,ws,writes=self.fixture()
        original=copy.deepcopy(state[0])
        base=p.digest(original)
        paths=[["views",0,"cards",0,"primary"],["views",0,"cards",0,"icon"]]
        op={**self.op(),"configuration":json.dumps({"expected_sha256":base,"edits":[{"path":paths[0],"value":"Updated"},{"path":paths[1],"value":"mdi:home"}]})}
        prior=s.inspect(op,ws=ws)
        stage,obs=s.dispatch(op,ID,ws,prior=prior)
        self.assertEqual(stage,"done")
        inverse={**op,"configuration":json.dumps({"expected_sha256":obs["sha256"],"result_sha256":base,"edits":[{"path":paths[0],"value":"Old"},{"path":paths[1],"remove":True}]})}
        before=s.inspect(inverse,ws=ws)
        stage,result=s.dispatch(inverse,"b"*32,ws,prior=before)
        self.assertEqual(stage,"done")
        self.assertEqual(result["sha256"],base)
        self.assertEqual(result["values"][1],{"path":paths[1],"present":False})
        self.assertEqual(state[0],original)
        self.assertEqual(len(writes),2)

    def test_inverse_requires_both_hashes_and_rejects_stale_or_wrong_result(self):
        state,ws,writes=self.fixture()
        path=["views",0,"cards",0,"primary"]
        request={"edits":[{"path":path,"remove":True}]}
        with self.assertRaises(BridgeError):s.parse({**self.op(),"configuration":json.dumps(request)})
        request["expected_sha256"]=p.digest(state[0])
        request["result_sha256"]="b"*64
        inverse={**self.op(),"configuration":json.dumps(request)}
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):s.inspect(inverse,ws=ws)
        state[0]["views"][0]["title"]="External change"
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):s.inspect(inverse,ws=ws)
        self.assertEqual(writes,[])

    def test_reorder_opaque_custom_cards_and_exact_inverse(self):
        state,ws,writes=self.fixture()
        original=copy.deepcopy(state[0])
        base=p.digest(original)
        path=["views",0,"cards"]
        op={**self.op(),"configuration":json.dumps({"expected_sha256":base,"edits":[{"path":path,"order":[1,0]}]})}
        prior=s.inspect(op,ws=ws)
        self.assertEqual(prior,{"sha256":base,"values":[{"path":path,"present":True,"order":[1,0]}]})
        stage,obs=s.dispatch(op,ID,ws,prior=prior)
        self.assertEqual(stage,"done")
        self.assertEqual(state[0]["views"][0]["cards"],list(reversed(original["views"][0]["cards"])))
        self.assertNotIn("synthetic",json.dumps(obs))
        self.assertEqual(obs["values"],[{"path":path,"order":[1,0]}])
        inverse={**op,"configuration":json.dumps({"expected_sha256":obs["sha256"],"result_sha256":base,"edits":[{"path":path,"order":prior["values"][0]["order"]}]})}
        stage,restored=s.dispatch(inverse,"b"*32,ws,prior=s.inspect(inverse,ws=ws))
        self.assertEqual(stage,"done")
        self.assertEqual(state[0],original)
        self.assertEqual(restored["sha256"],base)
        self.assertEqual(len(writes),2)

    def test_reorder_validation_and_stale_array(self):
        state,ws,writes=self.fixture()
        path=["views",0,"cards"]
        for order in ([0,1],[1,1],[1,2],[True,0],[]):
            with self.assertRaises(BridgeError):s.parse({**self.op(),"configuration":json.dumps({"edits":[{"path":path,"order":order}]})})
        op={**self.op(),"configuration":json.dumps({"edits":[{"path":path,"order":[1,0]}]})}
        prior=s.inspect(op,ws=ws)
        state[0]["views"][0]["cards"][1]["some_unknown_field"]=False
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):s.dispatch(op,ID,ws,prior=prior)
        state[0]["views"][0]["cards"].append({"type":"tile","entity":"sensor.demo"})
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):s.inspect(op,ws=ws)
        self.assertEqual(writes,[])

    def test_non_self_inverse_permutation(self):
        self.assertEqual(p.inverse_order([2,0,1]),[1,2,0])
        self.assertEqual(p.inverse_order(p.inverse_order([2,0,1])),[2,0,1])
