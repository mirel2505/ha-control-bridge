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
        request=json.loads(op["configuration"]);request["expected_sha256"]=p.digest(original)
        op["configuration"]=json.dumps(request)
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

    def test_insert_delete_card_roundtrip_preserves_opaque_neighbors(self):
        state,ws,writes=self.fixture()
        original=copy.deepcopy(state[0])
        base=p.digest(original)
        path=["views",0,"cards"]
        card={"type":"tile","entity":"sensor.demo","name":"Demo"}
        def request(edit,expected,result=None):
            data={"expected_sha256":expected,"edits":[edit]}
            if result is not None:data["result_sha256"]=result
            return {**self.op(),"configuration":json.dumps(data)}
        add=request({"path":path,"index":1,"card":card},base)
        prior=s.inspect(add,ws=ws)
        self.assertEqual(prior["values"],[{"path":path,"index":1,"count":2}])
        stage,obs=s.dispatch(add,ID,ws,prior=prior)
        self.assertEqual(stage,"done")
        self.assertEqual(obs["values"],[{"path":path,"index":1,"count":3,"card":card}])
        delete=request({"path":path,"index":1,"delete_card":True},obs["sha256"],base)
        before=s.inspect(delete,ws=ws)
        self.assertEqual(before["values"],[{"path":path,"index":1,"count":3,"card":card}])
        stage,result=s.dispatch(delete,"b"*32,ws,prior=before)
        self.assertEqual(stage,"done")
        self.assertEqual(result["values"],[{"path":path,"index":1,"count":2,"deleted":True}])
        self.assertEqual(state[0],original)
        restore=request({"path":path,"index":1,"card":card},base,obs["sha256"])
        self.assertEqual(s.dispatch(restore,"c"*32,ws,prior=s.inspect(restore,ws=ws))[1],obs)
        self.assertEqual(len(writes),3)

    def test_card_edit_rejects_opaque_deletion_invalid_schema_stale_and_index(self):
        state,ws,writes=self.fixture()
        path=["views",0,"cards"]
        base=p.digest(state[0])
        def request(edit,expected=base):
            return {**self.op(),"configuration":json.dumps({"expected_sha256":expected,"edits":[{"path":path,**edit}]})}
        for card in ({"type":"tile"},{"type":"tile","entity":"sensor.demo","tap_action":{"action":"toggle"}},{"type":"custom:unknown"},{"type":"tile","entity":"input_text.secret"},{"type":"tile","entity":"sensor.demo","name":"https://example.org"}):
            with self.assertRaises(BridgeError):s.parse(request({"index":0,"card":card}))
        with self.assertRaisesRegex(BridgeError,"DASHBOARD_FIELD_UNSUPPORTED"):s.inspect(request({"index":0,"delete_card":True}),ws=ws)
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):s.inspect(request({"index":3,"delete_card":True}),ws=ws)
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):s.inspect(request({"index":0,"card":{"type":"tile","entity":"sensor.demo"}},"b"*64),ws=ws)
        self.assertEqual(writes,[])

    def test_replace_nested_grid_with_inverse_and_reject_lossy_old_card(self):
        state,ws,writes=self.fixture()
        path=["views",0,"cards"]
        old={"type":"vertical-stack","cards":[{"type":"tile","entity":"sensor.demo"}]}
        state[0]["views"][0]["cards"].append(old)
        original=copy.deepcopy(state[0])
        base=p.digest(original)
        new={"type":"grid","columns":2,"square":False,"cards":[{"type":"entities","entities":["sensor.demo","sensor.other"]},{"type":"custom:mushroom-entity-card","entity":"sensor.demo"}]}
        def request(index,card,expected,result=None):
            data={"expected_sha256":expected,"edits":[{"path":path,"index":index,"replace_card":card}]}
            if result is not None:data["result_sha256"]=result
            return {**self.op(),"configuration":json.dumps(data)}
        op=request(2,new,base)
        prior=s.inspect(op,ws=ws)
        self.assertEqual(prior["values"],[{"path":path,"index":2,"count":3,"card":old}])
        stage,obs=s.dispatch(op,ID,ws,prior=prior)
        self.assertEqual(stage,"done")
        self.assertEqual(obs["values"],[{"path":path,"index":2,"count":3,"card":new}])
        self.assertEqual(state[0]["views"][0]["cards"][:2],original["views"][0]["cards"][:2])
        inverse=request(2,old,obs["sha256"],base)
        self.assertEqual(s.dispatch(inverse,"b"*32,ws,prior=s.inspect(inverse,ws=ws))[0],"done")
        self.assertEqual(state[0],original)
        with self.assertRaisesRegex(BridgeError,"DASHBOARD_FIELD_UNSUPPORTED"):s.inspect(request(0,new,base),ws=ws)
        with self.assertRaisesRegex(BridgeError,"CONFIG_NO_CHANGE"):s.inspect(request(2,old,base),ws=ws)
        self.assertEqual(len(writes),2)

    def test_container_depth_and_unknown_child_are_rejected(self):
        path=["views",0,"cards"]
        nested={"type":"tile","entity":"sensor.demo"}
        for _ in range(4):nested={"type":"vertical-stack","cards":[nested]}
        for card in (nested,{"type":"grid","cards":[]},{"type":"entities","entities":["sensor.demo","sensor.demo"]},{"type":"entities","entities":[{"entity":"sensor.demo","tap_action":{"action":"toggle"}}]},{"type":"vertical-stack","cards":[{"type":"custom:unknown"}]}):
            op={**self.op(),"configuration":json.dumps({"expected_sha256":"a"*64,"edits":[{"path":path,"index":0,"replace_card":card}]})}
            with self.assertRaises(BridgeError):s.parse(op)

    def test_browser_mod_popup_virtual_hop_preserves_action_and_opaque_fields(self):
        state,ws,writes=self.fixture()
        root=state[0]["views"][0]["cards"][0]["tap_action"]["browser_mod"]["data"]
        root["content"]={"type":"vertical-stack","cards":[{"type":"custom:mushroom-template-card","primary":"Old popup","card_mod":{"style":"synthetic-private"}}]}
        original=copy.deepcopy(state[0])
        path=["views",0,"cards",0,"popup","cards",0,"primary"]
        op={**self.op(),"configuration":json.dumps({"edits":[{"path":path,"value":"New popup"}]})}
        prior=s.inspect(op,ws=ws)
        self.assertNotIn("synthetic-private",json.dumps(prior))
        stage,obs=s.dispatch(op,ID,ws,prior=prior)
        self.assertEqual(stage,"done")
        original["views"][0]["cards"][0]["tap_action"]["browser_mod"]["data"]["content"]["cards"][0]["primary"]="New popup"
        self.assertEqual(state[0],original)
        root=state[0]["views"][0]["cards"][0]["tap_action"]["browser_mod"]
        root["service"]="browser_mod.close_popup"
        with self.assertRaisesRegex(BridgeError,"DASHBOARD_PATH_UNVERIFIED"):s.inspect(op,ws=ws)
        self.assertEqual(len(writes),1)

    def test_virtual_popup_rejects_non_card_hops_and_arbitrary_object_paths(self):
        for path in (["views",0,"popup","title"],["views",0,"cards",0,"popup","popup","title"],["views",0,"cards",0,"tap_action","title"],["views",0,"cards",0,"popup","service"]):
            op={**self.op(),"configuration":json.dumps({"edits":[{"path":path,"value":"No"}]})}
            with self.assertRaises(BridgeError):s.parse(op)

class AdditionalNativeCardsTests(DashboardPatchTests):
    def test_extended_cards_and_exact_inverse(self):
        cards=[
            {"type":"history-graph","entities":[{"entity":"sensor.living","name":"Living","color":"#12ab34"}],"hours_to_show":48,"show_names":True,"min_y_axis":10,"max_y_axis":30},
            {"type":"glance","entities":[{"entity":"sensor.living","name":"Living","icon":"mdi:home"}],"columns":2,"show_state":True},
            {"type":"gauge","entity":"sensor.living","min":0,"max":40,"needle":True},
            {"type":"sensor","entity":"sensor.living","graph":"line","hours_to_show":24,"detail":2},
            {"type":"entities","entities":[{"entity":"sensor.living","name":"Living","icon":"mdi:home"}]}
        ]
        for card in cards:
            state,ws,writes=self.fixture()
            original=copy.deepcopy(state[0]);base=p.digest(original);path=["views",0,"cards"]
            op={**self.op(),"configuration":json.dumps({"expected_sha256":base,"edits":[{"path":path,"index":1,"card":card}]})}
            prior=s.inspect(op,ws=ws)
            stage,obs=s.dispatch(op,ID,ws,prior=prior)
            self.assertEqual(stage,"done")
            self.assertEqual(state[0]["views"][0]["cards"][1],card)
            inverse={**op,"configuration":json.dumps({"expected_sha256":obs["sha256"],"result_sha256":base,"edits":[{"path":path,"index":1,"delete_card":True}]})}
            s.dispatch(inverse,"b"*32,ws,prior=s.inspect(inverse,ws=ws))
            self.assertEqual(state[0],original)
        for card in ({"type":"gauge","entity":"sensor.x","min":10,"max":10},{"type":"history-graph","entities":["sensor.x",{"entity":"sensor.x"}]},{"type":"glance","entities":[{"entity":"sensor.x","tap_action":{"action":"toggle"}}]},{"type":"sensor","entity":"sensor.x","hours_to_show":721}):
            self.assertFalse(p.card_valid(card))

class MoreInfoPatchTests(unittest.TestCase):
    def test_existing_card_preserves_unrelated_configuration(self):
        raw={"views":[{"cards":[{"type":"custom:mushroom-template-card","entity":"sensor.living","primary":"Living","card_mod":{"style":"opaque"}},{"type":"tile","entity":"sensor.other"}]}]}
        original=copy.deepcopy(raw)
        path=["views",0,"cards",0,"tap_action"]
        op={"action":"dashboard_patch","target":"dashboard-acasa","configuration":json.dumps({"expected_sha256":p.digest(raw),"edits":[{"path":path,"value":{"action":"more-info"}}]})}
        prior,wanted=p.prior_and_desired(op,raw)
        self.assertEqual(raw,original)
        self.assertEqual(wanted["views"][0]["cards"][0]["card_mod"],{"style":"opaque"})
        inverse={**op,"configuration":json.dumps({"expected_sha256":p.digest(wanted),"result_sha256":prior["sha256"],"edits":[{"path":path,"remove":True}]})}
        self.assertEqual(p.prior_and_desired(inverse,wanted)[1],original)
        for action in ({"action":"call-service"},{"action":"navigate"},{"action":"more-info","entity":"sensor.other"}):
            self.assertFalse(p.safe_tap(action))
        raw["views"][0]["cards"][0]["tap_action"]={"action":"fire-dom-event","browser_mod":{}}
        op["configuration"]=json.dumps({"edits":[{"path":path,"value":{"action":"more-info"}}]})
        with self.assertRaises(BridgeError):p.prior_and_desired(op,raw)

class TapCardNativeSupportTests(unittest.TestCase):
    def test_sensor_card_does_not_claim_configurable_tap_handler(self):
        self.assertFalse(p.card_valid({"type":"sensor","entity":"sensor.x","tap_action":{"action":"none"}}))
        raw={"views":[{"cards":[{"type":"sensor","entity":"sensor.x"}]}]}
        with self.assertRaises(BridgeError):p.node(raw,["views",0,"cards",0,"tap_action"])

class DashboardStructureTests(unittest.TestCase):
    def make_op(self,raw,edit,result=None):
        request={"expected_sha256":p.digest(raw),"edits":[edit]}
        if result is not None:request["result_sha256"]=result
        return {"action":"dashboard_patch","target":"dashboard-acasa","configuration":json.dumps(request)}
    def test_view_and_section_exact_inverse(self):
        raw={"views":[{"title":"Home","path":"home","type":"masonry","cards":[{"type":"tile","entity":"sensor.x","card_mod":{"style":"opaque"}}]}]}
        original=copy.deepcopy(raw)
        view={"title":"Rooms","path":"rooms","type":"sections","max_columns":3,"sections":[]}
        op=self.make_op(raw,{"path":["views"],"index":1,"view":view})
        prior,wanted=p.prior_and_desired(op,raw)
        self.assertEqual(raw,original)
        self.assertEqual(wanted["views"][1],view)
        section={"type":"grid","column_span":2,"cards":[{"type":"tile","entity":"sensor.x"}]}
        path=["views",1,"sections"]
        op=self.make_op(wanted,{"path":path,"index":0,"section":section})
        prior2,expanded=p.prior_and_desired(op,wanted)
        changed={**section,"column_span":1}
        op=self.make_op(expanded,{"path":path,"index":0,"replace_section":changed})
        old,modified=p.prior_and_desired(op,expanded)
        self.assertEqual(old["values"][0]["section"],section)
        inv=self.make_op(modified,{"path":path,"index":0,"replace_section":section},p.digest(expanded))
        self.assertEqual(p.prior_and_desired(inv,modified)[1],expanded)
        inv=self.make_op(expanded,{"path":path,"index":0,"delete_section":True},prior2["sha256"])
        self.assertEqual(p.prior_and_desired(inv,expanded)[1],wanted)
        inv=self.make_op(wanted,{"path":["views"],"index":1,"delete_view":True},prior["sha256"])
        self.assertEqual(p.prior_and_desired(inv,wanted)[1],original)
    def test_refuses_unsafe_views_and_sections(self):
        view={"title":"Room","path":"room","type":"masonry","cards":[]}
        raw={"views":[view]}
        for edit in ({"path":["views"],"index":0,"delete_view":True},{"path":["views"],"index":1,"view":view},{"path":["views"],"index":0,"replace_view":{**view,"path":"other"}},{"path":["views",0,"cards"],"index":0,"section":{"type":"grid","cards":[]}}):
            with self.assertRaises(BridgeError):p.prior_and_desired(self.make_op(raw,edit),raw)
        for bad in ({**view,"path":"1"},{**view,"theme":"unknown"},{**view,"visible":[{"user":"private"}]},{**view,"type":"panel"}):
            self.assertFalse(p.view_valid(bad))
        legacy={"views":[{"title":"Home","cards":[]},view]}
        with self.assertRaises(BridgeError):p.prior_and_desired(self.make_op(legacy,{"path":["views"],"index":0,"view":{**view,"path":"new"}}),legacy)
        sections={"views":[{"title":"Rooms","path":"rooms","type":"sections","max_columns":2,"sections":[]}]}
        with self.assertRaises(BridgeError):p.prior_and_desired(self.make_op(sections,{"path":["views",0,"sections"],"index":0,"section":{"type":"grid","column_span":3,"cards":[]}}),sections)

class CosmeticCardModTests(unittest.TestCase):
    def test_exact_cosmetic_style_and_inverse(self):
        raw={"views":[{"cards":[{"type":"tile","entity":"sensor.living","opaque":{"keep":True}}]}]}
        path=["views",0,"cards",0,"card_mod"]
        style={"style":"ha-card { border-radius: 12px; border-color: #123456; }"}
        op={"action":"dashboard_patch","target":"dashboard-acasa","configuration":json.dumps({"expected_sha256":p.digest(raw),"edits":[{"path":path,"value":style}]})}
        prior,wanted=p.prior_and_desired(op,raw)
        self.assertEqual(wanted["views"][0]["cards"][0]["opaque"],{"keep":True})
        inverse={**op,"configuration":json.dumps({"expected_sha256":p.digest(wanted),"result_sha256":prior["sha256"],"edits":[{"path":path,"remove":True}]})}
        self.assertEqual(p.prior_and_desired(inverse,wanted)[1],raw)
        for s in ("ha-card { display: none; }","ha-card { background-color: url(x); }","ha-card { border-radius: 41px; }","ha-card { color: #123456; color: #654321; }","ha-card { color: {{ x }}; }"):
            self.assertFalse(p.safe_card_mod({"style":s}))

class ExtendedCardModTests(unittest.TestCase):
    def test_mushroom_multirule_style_preserves_exact_inverse(self):
        style={"style":"ha-card { border-radius: 12px; border-width: 1px; border-style: solid; border-color: #123456; }\n:host { color: #ffffff; padding: 4px; }"}
        raw={"views":[{"cards":[{"type":"custom:mushroom-entity-card","entity":"sensor.living","opaque":{"keep":True}}]}]}
        path=["views",0,"cards",0,"card_mod"]
        op={"action":"dashboard_patch","target":"dashboard-acasa","configuration":json.dumps({"expected_sha256":p.digest(raw),"edits":[{"path":path,"value":style}]})}
        prior,wanted=p.prior_and_desired(op,raw)
        self.assertEqual(wanted["views"][0]["cards"][0]["opaque"],{"keep":True})
        inverse={**op,"configuration":json.dumps({"expected_sha256":p.digest(wanted),"result_sha256":prior["sha256"],"edits":[{"path":path,"remove":True}]})}
        self.assertEqual(p.prior_and_desired(inverse,wanted)[1],raw)
        self.assertFalse(p.safe_card_mod({"style":"ha-card { color:#123456; } ha-card { color:#654321; }"}))

class ExistingCustomCardModTests(unittest.TestCase):
    def test_existing_unknown_custom_card_cosmetic_only(self):
        raw={"views":[{"cards":[{"type":"custom:custom-display","arbitrary_config":{"keep":True}}]}]}
        path=["views",0,"cards",0,"card_mod"]
        style={"style":"ha-card { border-radius: 12px; }"}
        op={"action":"dashboard_patch","target":"dashboard-acasa","configuration":json.dumps({"expected_sha256":p.digest(raw),"edits":[{"path":path,"value":style}]})}
        prior,wanted=p.prior_and_desired(op,raw)
        self.assertEqual(wanted["views"][0]["cards"][0]["arbitrary_config"],{"keep":True})
        inverse={**op,"configuration":json.dumps({"expected_sha256":p.digest(wanted),"result_sha256":prior["sha256"],"edits":[{"path":path,"remove":True}]})}
        self.assertEqual(p.prior_and_desired(inverse,wanted)[1],raw)
        self.assertFalse(p.card_valid({"type":"custom:custom-display","card_mod":style}))

class NativeDisplayOptionTests(unittest.TestCase):
    def op(self,raw,edits):
        return {"action":"dashboard_patch","target":"dashboard-acasa","configuration":json.dumps({"expected_sha256":p.digest(raw),"edits":edits})}
    def test_scale_and_severity_exact_inverse(self):
        raw={"views":[{"cards":[{"type":"gauge","entity":"sensor.demo","min":0,"max":100,"severity":{"green":0,"yellow":50,"red":80},"opaque":{"keep":True}}]}]}
        path=["views",0,"cards",0]
        edits=[{"path":path+["min"],"value":10},{"path":path+["max"],"value":200},{"path":path+["severity"],"value":{"green":10,"yellow":100,"red":180}}]
        prior,wanted=p.prior_and_desired(self.op(raw,edits),raw)
        self.assertEqual(wanted["views"][0]["cards"][0]["opaque"],{"keep":True})
        undo={"action":"dashboard_patch","target":"dashboard-acasa","configuration":json.dumps({"expected_sha256":p.digest(wanted),"result_sha256":prior["sha256"],"edits":[{"path":x["path"],"value":x["value"]} for x in prior["values"]]})}
        self.assertEqual(p.prior_and_desired(undo,wanted)[1],raw)
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,[{"path":path+["max"],"value":40}]),raw)
    def test_sensor_limits_and_history_scale(self):
        raw={"views":[{"cards":[{"type":"sensor","entity":"sensor.demo","graph":"line"},{"type":"history-graph","entities":["sensor.demo"],"min_y_axis":1,"max_y_axis":100}]}]}
        sensor=["views",0,"cards",0];history=["views",0,"cards",1]
        edits=[{"path":sensor+["limits"],"value":{"min":0,"max":40}},{"path":sensor+["color"],"value":"#112233"},{"path":history+["logarithmic_scale"],"value":True}]
        prior,wanted=p.prior_and_desired(self.op(raw,edits),raw)
        self.assertEqual(wanted["views"][0]["cards"][0]["limits"],{"min":0,"max":40})
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(wanted,[{"path":history+["min_y_axis"],"value":0}]),wanted)
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,[{"path":sensor+["severity"],"value":{"green":0,"yellow":10,"red":20}}]),raw)
    def test_display_request_requires_hash_and_exact_typed_data(self):
        for field,value in (("limits",{"min":10,"max":0}),("severity",{"green":0,"yellow":0,"red":20}),("color","url(x)"),("detail",True),("hours_to_show",721)):
            self.assertFalse(p.display_value(field,value))
        with self.assertRaises(BridgeError):p.patch_request({"configuration":json.dumps({"edits":[{"path":["views",0,"cards",0,"hours_to_show"],"value":48}]})})

class GenericPresentationTests(unittest.TestCase):
    def test_generic_custom_card_preserves_opaque_fields(self):
        raw={"views":[{"cards":[{"type":"custom:future-card","display_options":{"font_size":12,"show_label":True},"opaque":{"keep":True}}]}]}
        path=["views",0,"cards",0,"display_options"]
        value={"font_size":16,"show_label":False,"color":"#123456"}
        op={"action":"dashboard_patch","target":"dashboard-acasa","configuration":json.dumps({"expected_sha256":p.digest(raw),"edits":[{"path":path,"value":value}]})}
        prior,wanted=p.prior_and_desired(op,raw)
        self.assertEqual(wanted["views"][0]["cards"][0]["opaque"],{"keep":True})
        undo={**op,"configuration":json.dumps({"expected_sha256":p.digest(wanted),"result_sha256":prior["sha256"],"edits":[{"path":path,"value":prior["values"][0]["value"]}]})}
        self.assertEqual(p.prior_and_desired(undo,wanted)[1],raw)
        with self.assertRaises(BridgeError):p.prior_and_desired(op,{"views":[{"cards":[{"type":"tile"}]}]})
    def test_reject_executable_or_sensitive_options(self):
        from visual_data import visual_field,visual_value
        for field in ("display_action","display_token","font_resource","display_template","show_camera","appearance_url"):
            self.assertFalse(visual_field(field))
        for value in ({"action":"toggle"},{"color":"https://example.org"},{"font_size":True,"token":1},{"color":"{{ x }}"},{"values":[1]*9}):
            self.assertFalse(visual_value(value))


class NestedPresentationTests(unittest.TestCase):
    def test_exact_leaf_keeps_opaque_siblings_and_inverse(self):
        raw={"views":[{"cards":[{"type":"custom:future-card","display_options":{"font_size":12,"layout_options":{"color":"red","opaque":"synthetic-private"},"unknown":{"token":"synthetic-private"}}}]}]}
        path=["views",0,"cards",0,"display_options","layout_options","color"]
        op={"action":"dashboard_patch","target":"dashboard-acasa","configuration":json.dumps({"expected_sha256":p.digest(raw),"edits":[{"path":path,"value":"blue"}]})}
        prior,wanted=p.prior_and_desired(op,raw)
        expected=copy.deepcopy(raw);expected["views"][0]["cards"][0]["display_options"]["layout_options"]["color"]="blue"
        self.assertEqual(wanted,expected)
        self.assertNotIn("synthetic-private",json.dumps(prior))
        undo={**op,"configuration":json.dumps({"expected_sha256":p.digest(wanted),"result_sha256":prior["sha256"],"edits":[{"path":path,"value":prior["values"][0]["value"]}]})}
        self.assertEqual(p.prior_and_desired(undo,wanted)[1],raw)
        for edit in ({"path":path,"value":1},{"path":path[:-1]+["width"],"value":1},{"path":path,"remove":True},{"path":path[:-1]+["opaque"],"value":"none"}):
            with self.assertRaises(BridgeError):p.prior_and_desired({**op,"configuration":json.dumps({"expected_sha256":p.digest(raw),"edits":[edit]})},raw)
        with self.assertRaises(BridgeError):p.prior_and_desired(op,wanted)
        native=copy.deepcopy(raw);native["views"][0]["cards"][0]["type"]="tile"
        with self.assertRaises(BridgeError):p.prior_and_desired({**op,"configuration":json.dumps({"expected_sha256":p.digest(native),"edits":[{"path":path,"value":"blue"}]})},native)
    def test_nested_hash_overlap_and_paths(self):
        prefix=["views",0,"cards",0,"appearance"]
        for edits in ([{"path":prefix+["width"],"value":12},{"path":prefix,"value":{"width":11}}],[{"path":prefix+["token"],"value":"none"}],[{"path":prefix+["width"],"value":{"width":10}}],[{"path":prefix+["values",0],"value":1}]):
            with self.assertRaises(BridgeError):p.patch_request({"configuration":json.dumps({"expected_sha256":"a"*64,"edits":edits})})
        with self.assertRaises(BridgeError):p.patch_request({"configuration":json.dumps({"edits":[{"path":prefix+["width"],"value":12}]})})


class SingleChildWrapperTests(unittest.TestCase):
    def fixture(self):
        return {"views":[{"cards":[{"type":"conditional","conditions":[{"entity":"binary_sensor.demo","state":"on"}],"card":{"type":"custom:future-wrapper","opaque":{"private":"synthetic-private"},"card":{"type":"custom:future-card","title":"Old","display_options":{"font_size":12,"opaque":"synthetic-private"},"unknown":{"value":"synthetic-private"}}}}]}]}
    def op(self,raw,path,value,hashed=True):
        request={"edits":[{"path":path,"value":value}]}
        if hashed:request["expected_sha256"]=p.digest(raw)
        return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(request)}
    def test_existing_typed_wrappers_preserve_opaque_configuration_and_inverse(self):
        raw=self.fixture()
        path=["views",0,"cards",0,"card","card","title"]
        prior,wanted=p.prior_and_desired(self.op(raw,path,"New"),raw)
        expected=copy.deepcopy(raw);expected["views"][0]["cards"][0]["card"]["card"]["title"]="New"
        self.assertEqual(wanted,expected)
        self.assertNotIn("synthetic-private",json.dumps(prior))
        undo=self.op(wanted,path,"Old")
        request=json.loads(undo["configuration"]);request["result_sha256"]=prior["sha256"];undo["configuration"]=json.dumps(request)
        self.assertEqual(p.prior_and_desired(undo,wanted)[1],raw)
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):p.prior_and_desired(self.op(raw,path,"New"),wanted)
        leaf=path[:-1]+["display_options","font_size"]
        _,edited=p.prior_and_desired(self.op(raw,leaf,16),raw)
        self.assertEqual(edited["views"][0]["cards"][0]["card"]["card"]["display_options"],{"font_size":16,"opaque":"synthetic-private"})
    def test_wrapper_path_rejects_untyped_unhashed_structural_and_unsafe_edits(self):
        raw=self.fixture()
        path=["views",0,"cards",0,"card","card","title"]
        with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,path,"New",False),raw)
        broken=copy.deepcopy(raw);broken["views"][0]["cards"][0]["type"]="tile"
        with self.assertRaisesRegex(BridgeError,"DASHBOARD_PATH_UNVERIFIED"):p.prior_and_desired(self.op(broken,path,"New"),broken)
        for invalid_path in (["views",0,"card","title"],path[:-1]+["token"],path[:-1]+["card"]):
            with self.assertRaises(BridgeError):p.prior_and_desired(self.op(raw,invalid_path,"New"),raw)
        self.assertFalse(p.structural_path("section",path[:-1]+["sections"]))
    def test_wrapper_projection_and_popup_discovery(self):
        from admin_reads import dashboard_projection,dashboard_popup_layouts
        raw=self.fixture()
        inner=raw["views"][0]["cards"][0]["card"]["card"]
        inner["tap_action"]={"action":"fire-dom-event","browser_mod":{"service":"browser_mod.popup","data":{"content":{"type":"tile","entity":"sensor.demo"},"private":"synthetic-private"}}}
        projected=dashboard_projection(raw)
        self.assertEqual(projected["views"][0]["cards"][0]["card"]["card"]["title"],"Old")
        self.assertNotIn("synthetic-private",json.dumps(projected))
        result=dashboard_popup_layouts(raw)
        self.assertEqual(result["items"][0]["path"],["views",0,"cards",0,"card","card","popup"])
        self.assertEqual(result["items"][0]["content"]["type"],"tile")
        self.assertNotIn("synthetic-private",json.dumps(result))


class WrappedReorderTests(unittest.TestCase):
    def test_reorder_existing_opaque_children_under_typed_wrapper(self):
        raw={"views":[{"cards":[{"type":"conditional","conditions":[{"entity":"binary_sensor.demo","state":"on"}],"card":{"type":"vertical-stack","cards":[{"type":"custom:future-card","opaque":{"value":"synthetic-private"}},{"type":"tile","entity":"sensor.demo"}]}}]}]}
        path=["views",0,"cards",0,"card","cards"]
        def operation(config,expected=None,result=None):
            request={"edits":[{"path":path,"order":[1,0]}]}
            if expected is not None:request["expected_sha256"]=expected
            if result is not None:request["result_sha256"]=result
            return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(request)}
        with self.assertRaises(BridgeError):p.prior_and_desired(operation(raw),raw)
        prior,wanted=p.prior_and_desired(operation(raw,p.digest(raw)),raw)
        expected=copy.deepcopy(raw);expected["views"][0]["cards"][0]["card"]["cards"].reverse()
        self.assertEqual(wanted,expected)
        self.assertNotIn("synthetic-private",json.dumps(prior))
        self.assertEqual(p.prior_and_desired(operation(wanted,p.digest(wanted),p.digest(raw)),wanted)[1],raw)
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):p.prior_and_desired(operation(raw,p.digest(raw)),wanted)
        unsupported=copy.deepcopy(raw);unsupported["views"][0]["cards"][0]["card"]["type"]="custom:unknown"
        with self.assertRaisesRegex(BridgeError,"DASHBOARD_FIELD_UNSUPPORTED"):p.prior_and_desired(operation(unsupported,p.digest(unsupported)),unsupported)


class WrappedStructuralTests(unittest.TestCase):
    def test_validated_insert_replace_delete_and_inverse_preserve_opaque_siblings(self):
        raw={"views":[{"cards":[{"type":"conditional","conditions":[{"entity":"binary_sensor.demo","state":"on"}],"card":{"type":"vertical-stack","cards":[{"type":"custom:future-card","opaque":{"value":"fixture-private"}},{"type":"tile","entity":"sensor.demo"}]}}]}]}
        path=["views",0,"cards",0,"card","cards"]
        def operation(config,edit,result=None):
            request={"expected_sha256":p.digest(config),"edits":[{"path":path,**edit}]}
            if result is not None:request["result_sha256"]=result
            return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(request)}
        new={"type":"tile","entity":"sensor.other"}
        for edit,reverse in (({"index":1,"card":new},{"index":1,"delete_card":True}),({"index":1,"replace_card":new},{"index":1,"replace_card":{"type":"tile","entity":"sensor.demo"}}),({"index":1,"delete_card":True},{"index":1,"card":{"type":"tile","entity":"sensor.demo"}})):
            prior,wanted=p.prior_and_desired(operation(raw,edit),raw)
            self.assertEqual(wanted["views"][0]["cards"][0]["card"]["cards"][0],raw["views"][0]["cards"][0]["card"]["cards"][0])
            self.assertNotIn("fixture-private",json.dumps(prior))
            self.assertEqual(p.prior_and_desired(operation(wanted,reverse,p.digest(raw)),wanted)[1],raw)
        with self.assertRaisesRegex(BridgeError,"DASHBOARD_FIELD_UNSUPPORTED"):p.prior_and_desired(operation(raw,{"index":0,"delete_card":True}),raw)
        unsupported=copy.deepcopy(raw);unsupported["views"][0]["cards"][0]["card"]["type"]="custom:unknown"
        with self.assertRaisesRegex(BridgeError,"DASHBOARD_FIELD_UNSUPPORTED"):p.prior_and_desired(operation(unsupported,{"index":1,"card":new}),unsupported)
