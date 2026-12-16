import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from bridge_actions import Plans, operation
from mcp_server import definitions, dispatch, validate_settings

class BridgeWriteTests(unittest.TestCase):
    def setUp(self):
        self.now=1000
        self.plans=Plans(lambda:self.now)
        self.state={"entity_id":"number.demo","state":"5","attributes":{"min":0,"max":10,"step":1}}
        self.calls=0
        self.services=[{"domain":"number","services":{"set_value":{}}}]
        self.settings=validate_settings({"remote_enabled":True,"remote_provider":"tailscale","remote_host":"demo.example.ts.net","remote_token":"z"*64,"remote_entities":["number.demo"],"remote_extended_read":True,"remote_read_scope":"selected","remote_writes_enabled":True,"remote_write_entities":["number.demo"]})
        self.args={"entity_id":"number.demo","service":"number.set_value","value":7}
    def read(self,path):
        if path=="services":return self.services
        self.assertEqual(path,"states/number.demo")
        return self.state
    def write(self,op):
        self.assertEqual(op["data"],{"entity_id":"number.demo","value":7})
        self.calls+=1
        self.state["state"]="7"
    def prepare(self):
        return self.plans.prepare(self.settings,self.args,self.read)
    def approve(self,p):
        nonce=self.plans.local_pending()[0]["nonce"]
        self.plans.local_decision(p["id"],nonce,"approve")
    def test_opt_in_and_catalog(self):
        self.assertTrue(self.settings["writes_enabled"])
        names={v["name"]:v for v in definitions(self.settings)}
        self.assertEqual(len(names),12)
        self.assertIn("bridge_read_core",names)
        self.assertFalse(names["bridge_execute_change"]["annotations"]["readOnlyHint"])
        self.assertTrue(names["bridge_change_status"]["annotations"]["readOnlyHint"])
        self.assertNotIn("bridge_approve_change",names)
        rpc={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"bridge_approve_change","arguments":{}}}
        self.assertEqual(dispatch(rpc,self.settings)["error"]["code"],-32602)
        with self.assertRaisesRegex(BridgeError,"WRITE_DISABLED"):
            operation({**self.settings,"writes_enabled":False},self.args,self.read)
        with self.assertRaisesRegex(BridgeError,"OPERATION_NOT_ALLOWED"):
            operation(self.settings,{**self.args,"entity_id":"number.other"},self.read)
    def test_approved_scope_requires_full_read_and_explicit_write(self):
        raw={"remote_enabled":True,"remote_provider":"tailscale","remote_host":"demo.example.ts.net","remote_token":"z"*64,"remote_entities":[],"remote_extended_read":True,"remote_read_scope":"all","remote_writes_enabled":True,"remote_write_scope":"approved","remote_write_entities":[]}
        settings=validate_settings(raw)
        self.assertTrue(settings["enabled"])
        self.assertEqual(settings["write_scope"],"approved")
        self.assertFalse(validate_settings({**raw,"remote_read_scope":"selected"})["enabled"])
        self.assertFalse(validate_settings({**raw,"remote_write_scope":"selected"})["enabled"])
        p=self.plans.prepare(settings,self.args,self.read)
        with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):
            self.plans.execute(settings,p["id"],self.read,self.write)
        self.approve(p)
        self.assertEqual(self.plans.execute(settings,p["id"],self.read,self.write)["observed"],7)
        with self.assertRaisesRegex(BridgeError,"WRITE_DISABLED"):
            operation({**settings,"writes_enabled":False},self.args,self.read)
        for args in ({**self.args,"service":"shell_command.demo"},{**self.args,"entity_id":"number.api_key"}):
            with self.assertRaisesRegex(BridgeError,"OPERATION_NOT_ALLOWED"):operation(settings,args,self.read)

    def test_service_disappearance_blocks_preparation_and_approved_dispatch(self):
        plan=self.prepare()
        self.approve(plan)
        self.services=[{"domain":"number","services":{}}]
        with self.assertRaisesRegex(BridgeError,"SERVICE_NOT_ADVERTISED"):
            self.plans.execute(self.settings,plan["id"],self.read,self.write)
        self.assertEqual(self.calls,0)
        with self.assertRaisesRegex(BridgeError,"SERVICE_NOT_ADVERTISED"):self.prepare()
    def test_changed_advertised_service_schema_blocks_approved_dispatch(self):
        self.services=[{"domain":"number","services":{"set_value":{"fields":{"value":{"required":True,"selector":{"number":{"min":0,"max":10,"step":1}}}}}}}]
        plan=self.prepare();self.approve(plan)
        self.assertRegex(plan["operation"]["native_schema_sha256"],r"^[a-f0-9]{64}$")
        self.services[0]["services"]["set_value"]["fields"]["value"]["selector"]["number"]["max"]=9
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):self.plans.execute(self.settings,plan["id"],self.read,self.write)
        self.assertEqual(self.calls,0)
        self.services[0]["services"]["set_value"]["fields"]["value"]["selector"]["number"]["max"]=6
        with self.assertRaisesRegex(BridgeError,"SERVICE_SCHEMA_CHANGED"):self.prepare()
    def test_exact_approval_and_single_execution(self):
        p=self.prepare()
        self.assertNotIn("nonce",p)
        self.assertEqual(p["operation"]["prior"],5)
        with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):
            self.plans.execute(self.settings,p["id"],self.read,self.write)
        with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):
            self.plans.local_decision(p["id"],"wrong","approve")
        self.approve(p)
        result=self.plans.execute(self.settings,p["id"],self.read,self.write)
        self.assertEqual(result["stage"],"done")
        self.assertEqual(result["observed"],7)
        self.assertEqual(self.plans.execute(self.settings,p["id"],self.read,self.write)["stage"],"done")
        self.assertEqual(self.calls,1)
    def test_stale_and_expired_fail_closed(self):
        p=self.prepare();self.approve(p);self.state["state"]="6"
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):
            self.plans.execute(self.settings,p["id"],self.read,self.write)
        p=self.prepare();self.approve(p);self.now+=301
        with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):
            self.plans.execute(self.settings,p["id"],self.read,self.write)
        self.assertEqual(self.calls,0)
    def test_uncertain_never_retries(self):
        p=self.prepare();self.approve(p)
        def uncertain(_):
            self.calls+=1
            raise BridgeError("WRITE_UNVERIFIED")
        with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):
            self.plans.execute(self.settings,p["id"],self.read,uncertain)
        self.assertEqual(self.plans.status(p["id"])["stage"],"uncertain")
        with self.assertRaisesRegex(BridgeError,"PLAN_BLOCKED"):
            self.prepare()
        local=self.plans.local_pending()[0]
        self.plans.local_decision(p["id"],local["nonce"],"acknowledge")
        self.assertEqual(self.plans.status(p["id"])["stage"],"acknowledged_uncertain")
        self.assertEqual(self.calls,1)

if __name__=="__main__":
    unittest.main()

class DurableWriteTests(BridgeWriteTests):
    def test_interrupted_entity_write_survives_restart(self):
        import tempfile
        from system_journal import Journal
        with tempfile.TemporaryDirectory() as d:
            journal=Journal(d)
            self.plans.attach_system_journal(journal)
            p=self.prepare();self.approve(p)
            def interrupted(_):
                self.calls+=1
                raise BridgeError("WRITE_UNVERIFIED")
            with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):
                self.plans.execute(self.settings,p["id"],self.read,interrupted)
            restarted=Plans(lambda:self.now)
            restarted.attach_system_journal(Journal(d))
            self.assertEqual(restarted.status(p["id"])["stage"],"uncertain")
            with self.assertRaisesRegex(BridgeError,"PLAN_BLOCKED"):
                restarted.prepare(self.settings,self.args,self.read)
            local=restarted.local_pending()[0]
            restarted.local_decision(p["id"],local["nonce"],"acknowledge")
            self.assertEqual(Journal(d).status(p["id"])["stage"],"acknowledged_uncertain")
            self.assertEqual(self.calls,1)
    def test_recovered_running_projection_and_no_raw_yaml(self):
        import tempfile
        from system_journal import Journal
        with tempfile.TemporaryDirectory() as d:
            j=Journal(d)
            op={"kind":"managed_file","action":"copy_file","path":"ha_control_managed/a.yaml","destination":"ha_control_managed/b.yaml","prior_hash":"a"*64,"desired_hash":"a"*64}
            j.begin_projected("a"*32,op,1300)
            restarted=Plans(lambda:self.now);restarted.attach_system_journal(Journal(d))
            self.assertEqual(restarted.status("a"*32)["operation"],op)
            self.assertEqual(restarted.status("a"*32)["stage"],"uncertain")
            self.assertNotIn("_projected",restarted.status("a"*32))
            with self.assertRaises(BridgeError):j.begin_projected("b"*32,{"kind":"yaml","prior":"raw"},1300)
    def test_durable_completion_no_replay_after_restart(self):
        import tempfile
        from system_journal import Journal
        with tempfile.TemporaryDirectory() as d:
            self.plans.attach_system_journal(Journal(d))
            p=self.prepare();self.approve(p);self.plans.execute(self.settings,p["id"],self.read,self.write)
            restarted=Plans(lambda:self.now);restarted.attach_system_journal(Journal(d))
            self.assertEqual(restarted.execute(self.settings,p["id"],self.read,self.write)["observed"],7)
            self.assertEqual(self.calls,1)

class ApprovalRevocationTests(BridgeWriteTests):
    def test_approved_plan_can_be_revoked_with_fresh_nonce(self):
        p=self.prepare()
        first=self.plans.local_pending()[0]["nonce"]
        self.plans.local_decision(p["id"],first,"approve")
        row=self.plans.local_pending()[0]
        self.assertEqual(row["stage"],"approved")
        self.assertNotEqual(row["nonce"],first)
        with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):self.plans.local_decision(p["id"],first,"reject")
        self.plans.local_decision(p["id"],row["nonce"],"reject")
        with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):self.plans.execute(self.settings,p["id"],self.read,self.write)
        self.assertEqual(self.calls,0)
    def test_paused_policy_disallows_approval(self):
        p=self.prepare()
        self.plans.scope_change_pending=True
        with self.assertRaisesRegex(BridgeError,"SCOPE_RESTART_REQUIRED"):self.approve(p)
        self.assertEqual(self.plans.status(p["id"])["stage"],"pending")

class LocalHistoryProjectionTests(unittest.TestCase):
    def test_local_history_keeps_only_safe_summary_and_verified_result(self):
        import tempfile
        from system_journal import Journal, history_detail
        with tempfile.TemporaryDirectory() as d:
            j=Journal(d)
            op={"kind":"number","service":"input_number.set_value","entity_id":"input_number.fixture","prior":5,"desired":7,"data":{"private":"not-for-display"}}
            j.begin_projected("a"*32,op,1300)
            self.assertIsNone(j.local_history(detail=True)[0]["detail"]["verified"])
            j.finish("a"*32,"done",7)
            self.assertEqual(j.local_history(detail=True)[0]["detail"],{"action":"input_number.set_value","target":"input_number.fixture","before":5,"requested":7,"verified":7})
            self.assertNotIn("detail",j.local_history()[0])
        self.assertEqual(history_detail({"kind":"yaml","path":"secrets.yaml","action":"update","prior":"hidden","desired":"hidden"},None,"done"),{"action":"update","target":None})


class DurableFinalizationTests(BridgeWriteTests):
    def test_interrupted_journal_finalization_can_be_acknowledged_locally(self):
        import tempfile
        from unittest.mock import patch
        from system_journal import Journal
        with tempfile.TemporaryDirectory() as d:
            journal=Journal(d)
            self.plans.attach_system_journal(journal)
            p=self.prepare();self.approve(p)
            with patch.object(journal,"finish",side_effect=BridgeError("SYSTEM_JOURNAL_UNAVAILABLE")),patch.object(journal,"mark_uncertain",side_effect=BridgeError("SYSTEM_JOURNAL_UNAVAILABLE")):
                with self.assertRaisesRegex(BridgeError,"SYSTEM_JOURNAL_UNAVAILABLE"):self.plans.execute(self.settings,p["id"],self.read,self.write)
            self.assertEqual(journal.status(p["id"])["stage"],"running")
            local=self.plans.local_pending()[0]
            self.plans.local_decision(p["id"],local["nonce"],"acknowledge")
            self.assertEqual(journal.status(p["id"])["stage"],"acknowledged_uncertain")
            self.assertEqual(self.plans.status(p["id"])["stage"],"acknowledged_uncertain")
            self.assertEqual(self.calls,1)

    def test_durable_done_wins_over_stale_in_memory_uncertainty(self):
        import tempfile
        from unittest.mock import patch
        from system_journal import Journal
        with tempfile.TemporaryDirectory() as d:
            journal=Journal(d)
            self.plans.attach_system_journal(journal)
            p=self.prepare();self.approve(p)
            finish=journal.finish
            def interrupted(*args):
                finish(*args)
                raise BridgeError("SYSTEM_JOURNAL_UNAVAILABLE")
            with patch.object(journal,"finish",side_effect=interrupted):
                with self.assertRaises(BridgeError):self.plans.execute(self.settings,p["id"],self.read,self.write)
            self.assertEqual(self.plans.status(p["id"])["observed"],7)
            self.assertEqual(self.plans.status(p["id"])["stage"],"done")
            self.assertEqual(self.calls,1)

    def test_done_requires_observation(self):
        import tempfile
        from system_journal import Journal
        with tempfile.TemporaryDirectory() as d:
            journal=Journal(d)
            journal.begin_projected("a"*32,{"kind":"number"},12345)
            with self.assertRaisesRegex(BridgeError,"INVALID_ARGUMENTS"):journal.finish("a"*32,"done",None)
            self.assertEqual(journal.status("a"*32)["stage"],"running")
            journal.finish("a"*32,"done",0)
            self.assertEqual(journal.status("a"*32)["observed"],0)


class SelectedApprovalTests(unittest.TestCase):
    def setUp(self):
        self.now=1000
        self.plans=Plans(lambda:self.now)
        self.settings={"writes_enabled":True,"write_scope":"approved","read_scope":"all","write_entities":[]}
    def add(self,entity="number.a",value=7):
        row={"entity_id":entity,"state":"5","attributes":{"min":0,"max":10,"step":1}}
        return self.plans.prepare(self.settings,{"entity_id":entity,"service":"number.set_value","value":value},lambda path:[{"domain":"number","services":{"set_value":{}}}] if path=="services" else row)
    def selection(self):
        return [r["id"]+":"+r["nonce"] for r in self.plans.local_pending() if r["stage"]=="pending"]
    def test_selected_only_and_fresh_nonces(self):
        a,b,c=[self.add("number."+x) for x in ("a","b","c")]
        selected=self.selection()[:2]
        out=self.plans.local_approve_selected(selected)
        self.assertEqual([r["id"] for r in out],[a["id"],b["id"]])
        self.assertTrue(all(r["stage"]=="approved" and "nonce" not in r for r in out))
        self.assertEqual(self.plans.status(c["id"])["stage"],"pending")
        with self.assertRaises(BridgeError):self.plans.local_approve_selected(selected)
    def test_invalid_selection_leaves_every_other_plan_pending(self):
        a,b=self.add(),self.add("number.b")
        selected=self.selection()
        for bad in ([selected[0]],selected+[selected[0]],[selected[0],selected[1][:-1]+"!"],[selected[0],"f"*32+":"+"a"*43]):
            with self.assertRaises(BridgeError):self.plans.local_approve_selected(bad)
            self.assertEqual(self.plans.status(a["id"])["stage"],"pending")
            self.assertEqual(self.plans.status(b["id"])["stage"],"pending")
        self.plans.scope_change_pending=True
        with self.assertRaises(BridgeError):self.plans.local_approve_selected(selected)
        self.assertEqual(self.plans.status(a["id"])["stage"],"pending")
    def test_duplicate_entity_and_system_excluded(self):
        a,b=self.add(),self.add(value=8)
        with self.assertRaises(BridgeError):self.plans.local_approve_selected(self.selection())
        c=self.plans._save({"kind":"system","action":"backup_full","prior":"valid"})
        with self.assertRaises(BridgeError):self.plans.local_approve_selected([self.selection()[0],self.selection()[2]])
        self.assertEqual(self.plans.status(c["id"])["stage"],"pending")
    def test_expiry_and_individual_revocation(self):
        a,b=self.add(),self.add("number.b")
        selected=self.selection()
        self.now+=301
        with self.assertRaises(BridgeError):self.plans.local_approve_selected(selected)
        self.now+=301
        a,b=self.add(),self.add("number.b")
        self.plans.local_approve_selected(self.selection())
        row=next(r for r in self.plans.local_pending() if r["id"]==a["id"])
        self.plans.local_decision(a["id"],row["nonce"],"reject")
        self.assertEqual(self.plans.status(a["id"])["stage"],"failed")
        self.assertEqual(self.plans.status(b["id"])["stage"],"approved")

class UpdateMarkerHistoryTests(unittest.TestCase):
    def test_marker_history_requires_observed_marker(self):
        from system_journal import history_detail
        op={"kind":"system","action":"clear_skipped_update","target":"update.fixture","version":"2.0"}
        for stage,observed in (("uncertain",{"skipped_version":None}),("done",{}),("done",None)):
            self.assertNotIn("verified",history_detail(op,observed,stage))
        self.assertEqual(history_detail(op,{"skipped_version":None},"done")["verified"],"Marcaj eliminat")
        op["action"]="skip_update"
        self.assertEqual(history_detail(op,{"skipped_version":"2.0"},"done")["verified"],"2.0")


class NativeSelectorCompatibilityTests(unittest.TestCase):
    def test_exact_native_shapes_for_existing_adapters(self):
        from bridge_actions import ensure_service_available, _STATE_SELECTOR_FIELDS
        cases=[
            ("input_number.set_value","value",{"number":{"min":0,"max":9223372036854775807,"step":0.001,"mode":"box"}},51),
            ("number.set_value","value",{"text":None},7),
            ("number.set_value","value",{"text":{}},7),
            ("number.set_value","value",{"text":{"multiline":False,"multiple":False}},7),
            ("input_number.set_value","value",{"number":{"min":0.0,"max":float(9223372036854775807),"step":0.001,"mode":"box"}},51),
        ]+[(service,key,{"state":shape},"demo") for service,(key,shape) in _STATE_SELECTOR_FIELDS.items()
        ]+[(service,key,{"state":{**shape,"multiple":False}},"demo") for service,(key,shape) in _STATE_SELECTOR_FIELDS.items()]
        self.assertEqual(len(_STATE_SELECTOR_FIELDS),12)
        for service,key,selector,value in cases:
            domain,name=service.split(".")
            meta={"fields":{key:{"required":True,"selector":selector}}}
            read=lambda _:[{"domain":domain,"services":{name:meta}}]
            with self.subTest(service=service,selector=selector):
                self.assertRegex(ensure_service_available(read,service,{"entity_id":domain+".demo",key:value}),r"^[a-f0-9]{64}$")
                meta["fields"][key]["selector"]={"state":{"attribute":"unrelated"}}
                with self.assertRaisesRegex(BridgeError,"SERVICE_SCHEMA_UNVERIFIED"):
                    ensure_service_available(read,service,{"entity_id":domain+".demo",key:value})

    def test_input_number_native_selector_does_not_widen_entity_range(self):
        meta={"fields":{"value":{"required":True,"selector":{"number":{"min":0,"max":9223372036854775807,"step":0.001,"mode":"box"}}}}}
        state={"entity_id":"input_number.demo","state":"50","attributes":{"min":0,"max":100,"step":1}}
        settings={"writes_enabled":True,"write_entities":["input_number.demo"]}
        args={"entity_id":"input_number.demo","service":"input_number.set_value","value":51}
        read=lambda path:[{"domain":"input_number","services":{"set_value":meta}}] if path=="services" else state
        original=operation(settings,args,read)
        self.assertEqual(original["desired"],51)
        for value in (101,50.5,True,1e13):
            with self.subTest(value=value),self.assertRaisesRegex(BridgeError,"INVALID_VALUE"):
                operation(settings,{**args,"value":value},read)
        meta["fields"]["value"]["selector"]["number"]["max"]=100
        self.assertNotEqual(operation(settings,args,read)["native_schema_sha256"],original["native_schema_sha256"])

    def test_state_selector_does_not_extend_entity_options(self):
        settings={"writes_enabled":True,"write_entities":["input_select.demo"]}
        state={"entity_id":"input_select.demo","state":"A","attributes":{"options":["A","B"]}}
        meta={"fields":{"option":{"required":True,"selector":{"state":{"hide_states":["unavailable","unknown"]}}}}}
        read=lambda path:[{"domain":"input_select","services":{"select_option":meta}}] if path=="services" else state
        args={"entity_id":"input_select.demo","service":"input_select.select_option","value":"B"}
        self.assertEqual(operation(settings,args,read)["desired"],"B")
        with self.assertRaisesRegex(BridgeError,"INVALID_VALUE"):
            operation(settings,{**args,"value":"C"},read)

    def test_native_serialization_and_unknown_selector_shapes(self):
        from bridge_actions import native_selector_compatibility
        number={"min":0.0,"max":float(9223372036854775807),"step":0.001,"mode":"box"}
        self.assertEqual(native_selector_compatibility("input_number.set_value","value",{"number":number},-1),"input_number_int64_ui_max_v1")
        for cfg in ({**number,"max":1e19},{**number,"min":False},{**number,"step":True},{**number,"read_only":True}):
            self.assertIsNone(native_selector_compatibility("input_number.set_value","value",{"number":cfg},51))
        for value in (True,float("nan"),float("inf"),1e13,"51"):
            with self.assertRaisesRegex(BridgeError,"SERVICE_SCHEMA_CHANGED"):
                native_selector_compatibility("input_number.set_value","value",{"number":number},value)
        for cfg in ({"multiple":True,"multiline":False},{"multiple":0,"multiline":False},{"multiple":False,"multiline":False,"read_only":True}):
            self.assertIsNone(native_selector_compatibility("number.set_value","value",{"text":cfg},7))
        for cfg in ({"attribute":"source","multiple":True},{"attribute":"source","multiple":0},{"attribute":"other","multiple":False},{"attribute":"source","read_only":True}):
            self.assertIsNone(native_selector_compatibility("media_player.select_source","source",{"state":cfg},"demo"))
        self.assertIsNone(native_selector_compatibility("number.set_value","other",{"text":None},7))
        self.assertIsNone(native_selector_compatibility("light.turn_on","value",{"text":None},7))
    def test_input_number_negative_actual_entity_bounds(self):
        state={"entity_id":"input_number.demo","state":"0","attributes":{"min":-10,"max":10,"step":1}}
        settings={"writes_enabled":True,"write_entities":["input_number.demo"]}
        meta={"fields":{"value":{"required":True,"selector":{"number":{"min":0.0,"max":float(9223372036854775807),"step":0.001,"mode":"box"}}}}}
        read=lambda path:[{"domain":"input_number","services":{"set_value":meta}}] if path=="services" else state
        args={"entity_id":"input_number.demo","service":"input_number.set_value","value":-1}
        self.assertEqual(operation(settings,args,read)["desired"],-1)
        with self.assertRaisesRegex(BridgeError,"INVALID_VALUE"):
            operation(settings,{**args,"value":-11},read)
