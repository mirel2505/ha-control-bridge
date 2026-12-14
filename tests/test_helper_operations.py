import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import system_operations as s
import helper_operations as h
ID="a"*32

class HelperTests(unittest.TestCase):
    def config(self,**changes):
        return json.dumps({"name":"Fixture","min":0,"max":10,**changes})
    def test_create_update_delete_and_reconcile(self):
        rows={}
        calls=[]
        def ws(cmd,args):
            calls.append(cmd)
            if cmd=="input_number/list":return [{"id":k,**v} for k,v in rows.items()]
            if cmd=="input_number/create":
                rows["fixture"]=dict(args);return {"id":"fixture",**args}
            if cmd=="input_number/update":
                rows["fixture"]={k:v for k,v in args.items() if k!="input_number_id"}
                return {"id":"fixture",**rows["fixture"]}
            if cmd=="config/entity_registry/list":return [{"platform":"input_number","unique_id":"fixture","entity_id":"input_number.fixture"}]
            if cmd=="search/related":return {}
            if cmd=="lovelace/dashboards/list":return []
            if cmd=="input_number/delete":
                del rows["fixture"];return None
            raise AssertionError(cmd)
        for action,target,c in (("helper_create","input_number",self.config()),("helper_update","input_number.fixture",self.config(max=20)),("helper_delete","input_number.fixture",None)):
            op={"action":action,"target":target,**({"configuration":c} if c else {})}
            prior=s.inspect(op,ws=ws)
            evidence=Mock()
            stage,obs=s.dispatch(op,ID,ws,receipt=evidence,prior=prior)
            self.assertEqual(stage,"done")
            self.assertEqual(obs["exists"],action!="helper_delete")
            self.assertEqual(s.reconcile({"id":ID,"operation":{**op,"prior":prior}},evidence.call_args.args[0],ws),obs)
        self.assertEqual(calls.count("input_number/create"),1)
        self.assertEqual(calls.count("input_number/update"),1)
        self.assertEqual(calls.count("input_number/delete"),1)
    def test_no_retry_or_change_after_stale_preflight(self):
        op={"action":"helper_create","target":"input_number","configuration":self.config()}
        ws=Mock(return_value=[])
        prior=s.inspect(op,ws=ws)
        ws.return_value=[{"id":"other","name":"Other"}]
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):s.dispatch(op,ID,ws,prior=prior)
        self.assertEqual(ws.call_count,2)
        ws=Mock(side_effect=[[],{"id":"fixture"},[],[],[],[]])
        with patch("system_operations.time.sleep"),self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):
            s.dispatch(op,ID,ws,prior=prior,receipt=Mock())
        self.assertEqual(sum(call.args[0]=="input_number/create" for call in ws.call_args_list),1)
    def test_configuration_validation(self):
        valid={"input_boolean":{"name":"Fixture","initial":False},"input_button":{"name":"Fixture"},"input_select":{"name":"Fixture","options":["A","B"]},"input_datetime":{"name":"Fixture","has_date":True,"initial":"2026-12-13"},"timer":{"name":"Fixture","duration":"00:10:00"},"counter":{"name":"Fixture","minimum":0,"maximum":10}}
        for d,c in valid.items():self.assertIsInstance(h.normalize(d,c),dict)
        for c in ({"name":"Fixture","min":4,"max":2},{"name":"Fixture","min":0,"max":1,"step":0},{"name":"Fixture","min":0,"max":1,"password":"x"}):
            with self.assertRaises(BridgeError):h.normalize("input_number",c)
        for args in ({"action":"helper_create","target":"input_text","configuration":"{}"},{"action":"helper_delete","target":"input_number../x"},{"action":"helper_create","target":"input_boolean","configuration":'{"name":"Fixture","name":"Other"}'}):
            with self.assertRaises(BridgeError):s.parse(args)

    def test_text_metadata_and_weekly_schedule(self):
        self.assertEqual(h.normalize("input_text",{"name":"Fixture"}),{"name":"Fixture","min":0,"max":100,"mode":"text","initial":""})
        slots=[{"from":"08:00:00","to":"12:00:00"},{"from":"12:00:00","to":"24:00:00"}]
        v=h.normalize("schedule",{"name":"Fixture","monday":list(reversed(slots))})
        self.assertEqual(v["monday"],slots)
        self.assertEqual(v["sunday"],[])
        for domain,value in (("input_text",{"name":"Fixture","mode":"password"}),("input_text",{"name":"Fixture","initial":"private"}),("input_text",{"name":"Fixture","pattern":".*"}),("schedule",{"name":"Fixture","monday":[{"from":"08:00:00","to":"07:00:00"}]}),("schedule",{"name":"Fixture","monday":[{"from":"08:00:00","to":"12:00:00"},{"from":"11:00:00","to":"13:00:00"}]}),("schedule",{"name":"Fixture","monday":[{"from":"08:00:00","to":"12:00:00","data":{"x":1}}]})):
            with self.assertRaises(BridgeError):h.normalize(domain,value)

    def test_delete_blocked_on_known_or_new_dependency(self):
        row={"id":"fixture","name":"Fixture","min":0,"max":10,"step":1,"mode":"slider"}
        op={"action":"helper_delete","target":"input_number.fixture"}
        references={}
        calls=[]
        def ws(cmd,args):
            calls.append(cmd)
            if cmd=="input_number/list":return [row]
            if cmd=="config/entity_registry/list":return [{"platform":"input_number","unique_id":"fixture","entity_id":"input_number.renamed"}]
            if cmd=="search/related":
                self.assertEqual(args["item_id"],"input_number.renamed")
                return references
            if cmd=="lovelace/dashboards/list":return [{"url_path":"dashboard-home","mode":"storage"}]
            if cmd=="lovelace/config":return {"views":[{"cards":[]}]}
            raise AssertionError(cmd)
        prior=s.inspect(op,ws=ws)
        references["automation"]=["automation.demo"]
        with self.assertRaisesRegex(BridgeError,"HELPER_DEPENDENCY_FOUND"):s.inspect(op,ws=ws)
        with self.assertRaisesRegex(BridgeError,"HELPER_DEPENDENCY_FOUND"):s.dispatch(op,ID,ws,prior=prior)
        self.assertNotIn("input_number/delete",calls)

class ScheduleDataTests(unittest.TestCase):
    def test_typed_slot_data_preserved_and_rechecked(self):
        slot={"from":"08:00:00","to":"12:00:00","data":{"temperature":22.5,"enabled":True,"brightness":128}}
        config={"name":"Fixture","monday":[slot]}
        normalized=h.normalize("schedule",config)
        self.assertEqual(normalized["monday"],[slot])
        self.assertEqual(h.normalize("schedule",normalized),normalized)
        for data in ({},{"password":1},{"temperature":"22"},{"temperature":101},{"enabled":1},{"brightness":1.5},{"value":float("inf")},{"percentage":-1},{"x":1},{"temperature":{"value":22}}):
            with self.assertRaises(BridgeError):h.normalize("schedule",{"name":"Fixture","monday":[{**slot,"data":data}]})
        rows={}
        def ws(cmd,args):
            if cmd=="schedule/list":return [{"id":k,**v} for k,v in rows.items()]
            if cmd=="schedule/create":rows["fixture"]=dict(args);return {"id":"fixture"}
            if cmd=="schedule/update":rows["fixture"]={k:v for k,v in args.items() if k!="schedule_id"};return {"id":"fixture"}
            raise AssertionError(cmd)
        for action,target,c in (("helper_create","schedule",config),("helper_update","schedule.fixture",{"name":"Fixture","monday":[{**slot,"data":{"temperature":23,"enabled":False}}]})):
            op={"action":action,"target":target,"configuration":json.dumps(c)}
            prior=s.inspect(op,ws=ws)
            evidence=Mock()
            stage,obs=s.dispatch(op,ID,ws,receipt=evidence,prior=prior)
            self.assertEqual(stage,"done")
            self.assertEqual(obs["configuration"],h.normalize("schedule",c))
            self.assertEqual(s.reconcile({"id":ID,"operation":{**op,"prior":prior}},evidence.call_args.args[0],ws),obs)
