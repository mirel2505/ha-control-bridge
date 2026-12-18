import sys
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import config_editor as c
from bridge import BridgeError
from bridge_actions import Plans
from mcp_server import definitions,validate_settings

SETTINGS={"writes_enabled":True,"read_scope":"all","write_scope":"approved","config_writes":True}
SCRIPT={"alias":"Demo","sequence":[{"action":"input_number.set_value","target":{"entity_id":"input_number.demo"},"data":{"value":50}}],"mode":"single"}
AUTO={"alias":"Demo","triggers":[{"trigger":"time","at":"12:00:00"}],"actions":[{"action":"light.turn_on","target":{"entity_id":"light.demo"}}]}
SCENE={"name":"Demo","entities":{"light.demo":"on"}}
class ConfigEditor(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.backups=Path(self.temp.name)
        self.backups.chmod(0o700)
        self.rows={}
        self.calls=[]
        self.seq=0
    def io(self,domain,id,method="GET",value=None):
        self.calls.append((domain,id,method))
        key=(domain,id)
        if method=="GET":return self.rows.get(key)
        if method=="POST":self.rows[key]=value
        if method=="DELETE":self.rows.pop(key)
    def execute(self,op):
        self.seq+=1
        id=f"{self.seq:032x}"
        return c.apply(SETTINGS,op,id,self.io,self.backups)
    def plan(self,domain,action,value=None):
        return c.operation(SETTINGS,{"domain":domain,"config_id":"demo","operation":action,**({} if action=="delete" else {"configuration":json.dumps(value)})},self.io)
    def restore(self,id):
        return self.execute(c.restore_operation(SETTINGS,{"backup_id":id},self.io,self.backups))
    def test_nested_config_bounded_actions_and_conditions(self):
        on={"action":"switch.turn_on","target":{"entity_id":"switch.fixture"}}
        cond={"condition":"state","entity_id":"binary_sensor.fixture","state":"on"}
        value={"alias":"Fixture","sequence":[{"choose":[{"conditions":[{"condition":"and","conditions":[cond]}],"sequence":[{"delay":"00:00:05"},on]}],"default":[{"if":[cond],"then":[on]}]}]}
        self.assertEqual(c.normalize("script","fixture",value),value)
        for sequence in ([{"delay":0}],[{"if":[cond],"then":[{"action":"shell_command.run","target":{"entity_id":"switch.fixture"}}]}],[{"choose":[{"conditions":[{"condition":"template","value_template":"{{ anything }}"}],"sequence":[on]}]}]):
            with self.assertRaisesRegex(BridgeError,"INVALID_CONFIGURATION"):
                c.normalize("script","fixture",{"alias":"Fixture","sequence":sequence})

    def test_repeat_parallel_condition_and_time_windows_with_exact_restore(self):
        on={"action":"switch.turn_on","target":{"entity_id":"switch.fixture"}}
        time={"condition":"time","after":"22:00","before":"06:00","weekday":["mon","fri"]}
        trigger={"condition":"trigger","id":["night","manual"]}
        value={"alias":"Fixture","sequence":[time,{"if":[trigger],"then":[{"repeat":{"count":3,"sequence":[{"parallel":[on,{"sequence":[{"delay":5},on]}]}]}}]}]}
        created=self.execute(self.plan("script","create",value))
        self.assertEqual(created["configuration"],value)
        edited={**value,"alias":"Changed"}
        receipt=self.execute(self.plan("script","update",edited))
        self.restore(receipt["backup_id"])
        self.assertEqual(self.rows[("script","demo")],value)
    def test_repeat_expansion_and_invalid_condition_rejected(self):
        on={"action":"switch.turn_on","target":{"entity_id":"switch.fixture"}}
        def repeat(count,steps):return {"repeat":{"count":count,"sequence":steps}}
        for step in (repeat(21,[on]),repeat(True,[on]),repeat(20,[repeat(20,[on,on])]),{"repeat":{"while":[],"sequence":[on]}},{"parallel":[{"action":"shell_command.run","target":{"entity_id":"shell_command.run"}}]},{"condition":"time","weekday":["mon","mon"]},{"condition":"time","before":"24:00"},{"condition":"trigger","id":["x","x"]}):
            with self.assertRaisesRegex(BridgeError,"INVALID_CONFIGURATION"):
                c.normalize("script","demo",{"alias":"Fixture","sequence":[step]})

    def test_typed_device_parameters_and_scene_restore(self):
        value={"alias":"Fixture","sequence":[{"action":"climate.set_temperature","target":{"entity_id":["climate.one","climate.two"]},"data":{"temperature":22.5}},{"action":"light.turn_on","target":{"entity_id":"light.demo"},"data":{"brightness_pct":45,"color_temp_kelvin":3000}},{"action":"fan.set_percentage","target":{"entity_id":"fan.demo"},"data":{"percentage":50}},{"action":"cover.set_cover_position","target":{"entity_id":"cover.demo"},"data":{"position":20}}]}
        self.assertEqual(self.execute(self.plan("script","create",value))["configuration"],value)
        scene={"name":"Comfort","entities":{"climate.one":{"state":"heat","temperature":22},"light.demo":{"state":"on","brightness":100},"fan.demo":{"state":"on","percentage":50}}}
        created=self.execute(self.plan("scene","create",scene))
        updated=self.execute(self.plan("scene","update",{**scene,"name":"Updated"}))
        self.restore(updated["backup_id"])
        self.assertEqual(self.rows[("scene","demo")],scene)
        self.restore(created["backup_id"])
        self.assertNotIn(("scene","demo"),self.rows)
    def test_typed_parameters_reject_unbounded_or_ambiguous_values(self):
        for service,ids,data in (
            ("climate.set_temperature","climate.demo",{"temperature":151}),
            ("climate.set_temperature",["climate.demo","switch.demo"],{"temperature":22}),
            ("fan.set_percentage","fan.demo",{"percentage":101}),
            ("light.turn_on","light.demo",{"brightness":100,"brightness_pct":50}),
            ("input_select.select_option","input_select.demo",{"option":"{{ states('sensor.demo') }}"}),
            ("cover.set_cover_position",["cover.demo","cover.demo"],{"position":20})
        ):
            with self.assertRaises(BridgeError):c.normalize("script","demo",{"alias":"Fixture","sequence":[{"action":service,"target":{"entity_id":ids},"data":data}]})
        with self.assertRaises(BridgeError):c.normalize("scene","demo",{"name":"Fixture","entities":{"light.demo":{"state":"on","unsupported":1}}})

    def test_literal_jinja_predicate_trigger_condition_and_restore(self):
        value={"alias":"Fixture","triggers":[{"trigger":"template","value_template":"{{ states('sensor.demo') | float(0) > 22.5 }}","for":30}],"conditions":[{"condition":"template","value_template":"{{ has_value('sensor.demo') }}"}],"actions":[{"condition":"template","value_template":"{{ is_state('binary_sensor.demo', 'on') }}"},{"action":"switch.turn_on","target":{"entity_id":"switch.demo"}}]}
        self.assertEqual(self.execute(self.plan("automation","create",value))["configuration"],value)
        edited={**value,"alias":"Updated"}
        receipt=self.execute(self.plan("automation","update",edited))
        self.restore(receipt["backup_id"])
        self.assertEqual(self.rows[("automation","demo")],value)
    def test_literal_jinja_predicate_rejects_dynamic_execution(self):
        for template in ("{{ cycler.__init__.__globals__ }}","{{ states('input_text.demo') | float(0) > 1 }}","{{ is_state('sensor.demo', 'secret') }}","{{ states(entity_id) | float(0) > 1 }}","{{ states('sensor.demo') | float(0) > 1 and true }}","{{ state_attr('sensor.demo', 'access_token') }}"):
            with self.assertRaises(BridgeError):c.normalize("script","demo",{"alias":"Fixture","sequence":[{"condition":"template","value_template":template}]})
        with self.assertRaises(BridgeError):c.normalize("script","demo",{"alias":"Fixture","sequence":[{"condition":"template","value_template":"{{ has_value('sensor.demo') }}","for":5}]})

    def test_create_update_delete_restore(self):
        for domain,value in (("automation",AUTO),("script",SCRIPT),("scene",SCENE)):
            with self.subTest(domain=domain):
                created=self.execute(self.plan(domain,"create",value))
                key="name" if domain=="scene" else "alias"
                changed={**value,key:"Updated"}
                updated=self.execute(self.plan(domain,"update",changed))
                self.assertEqual(updated["configuration"],changed)
                self.restore(updated["backup_id"])
                self.assertEqual(self.rows[(domain,"demo")],value)
                deleted=self.execute(self.plan(domain,"delete"))
                self.assertIsNone(deleted["configuration"])
                self.restore(deleted["backup_id"])
                self.assertEqual(self.rows[(domain,"demo")],value)
                self.restore(created["backup_id"])
                self.assertNotIn((domain,"demo"),self.rows)
        self.assertTrue(all(x.stat().st_mode&0o777==0o600 for x in self.backups.iterdir()))
    def test_reject_unsafe_configuration_and_stale_plan(self):
        for value in ({"alias":"Demo","sequence":[{"action":"shell_command.demo","target":{"entity_id":"shell_command.demo"}}]}, {**SCRIPT,"extra":"synthetic"}, {**SCRIPT,"sequence":[{"action":"input_number.set_value","target":{"entity_id":"input_number.demo"},"data":{"value":"{{ 50 }}"}}]}):
            with self.assertRaises(BridgeError):self.plan("script","create",value)
        op=self.plan("script","create",SCRIPT)
        self.rows[("script","demo")]=SCRIPT
        with self.assertRaises(BridgeError):self.execute(op)
        self.assertTrue(all(x[2]=="GET" for x in self.calls))
        self.rows[("script","demo")]={**SCRIPT,"variables":{"secret":"synthetic"}}
        with self.assertRaisesRegex(BridgeError,"INVALID_CONFIGURATION"):self.plan("script","delete")
    def test_backup_readback_failure_does_not_call_write(self):
        op=self.plan("script","create",SCRIPT)
        with patch("managed_files.load_record",return_value={"corrupted":True}):
            with self.assertRaisesRegex(BridgeError,"BACKUP_FAILED"):
                self.execute(op)
        self.assertTrue(all(call[2]=="GET" for call in self.calls))
        self.assertEqual(self.rows,{})
    def test_unverified_write_cannot_restore(self):
        op=self.plan("script","create",SCRIPT)
        def io(domain,id,method="GET",value=None):
            return None
        with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):
            c.apply(SETTINGS,op,"a"*32,io,self.backups)
        with self.assertRaisesRegex(BridgeError,"BACKUP_INVALID"):
            c.restore_operation(SETTINGS,{"backup_id":"a"*32},self.io,self.backups)
    def test_full_read_exact_config_does_not_authorize_mutations(self):
        read={"extended_read":True,"core_reads":True,"read_scope":"all","writes_enabled":False,"config_writes":False}
        self.rows[("script","demo")]=SCRIPT
        self.assertEqual(c.read_config(read,{"domain":"script","config_id":"demo"},self.io)["configuration"],SCRIPT)
        catalog={x["name"]:x for x in definitions(read)}
        self.assertIn("bridge_read_editable_config",catalog)
        self.assertTrue(catalog["bridge_read_editable_config"]["annotations"]["readOnlyHint"])
        self.assertNotIn("supervisor_app_options",catalog["bridge_read_editable_config"]["inputSchema"]["properties"]["domain"]["enum"])
        self.assertNotIn("bridge_prepare_config_change",catalog)
        self.assertNotIn("bridge_execute_change",catalog)
        with self.assertRaises(BridgeError):c.read_config(read,{"domain":"supervisor_app_options","config_id":"demo"},self.io)
        with self.assertRaises(BridgeError):c.read_config({**read,"read_scope":"selected"},{"domain":"script","config_id":"demo"},self.io)
        with self.assertRaises(BridgeError):c.operation(read,{"domain":"script","config_id":"demo","operation":"delete"},self.io)
        self.assertEqual(self.calls,[("script","demo","GET")])

    def test_local_approval_and_scope(self):
        op=self.plan("script","create",SCRIPT)
        plans=Plans()
        with patch("config_editor.operation",return_value=op):p=plans.prepare_config(SETTINGS,{})
        with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):plans.execute(SETTINGS,p["id"])
        plans.local_decision(p["id"],plans.local_pending()[0]["nonce"],"approve")
        with patch("config_editor.apply",return_value={"configuration":SCRIPT,"backup_id":p["id"],"verified":True}) as apply:
            self.assertEqual(plans.execute(SETTINGS,p["id"])["stage"],"done")
            self.assertEqual(plans.execute(SETTINGS,p["id"])["stage"],"done")
            apply.assert_called_once()
        with self.assertRaisesRegex(BridgeError,"CONFIG_WRITES_DISABLED"):c.read_config({**SETTINGS,"config_writes":False},{"domain":"script","config_id":"demo"},self.io)
        raw={"remote_enabled":True,"remote_provider":"tailscale","remote_host":"demo.example.ts.net","remote_token":"a"*64,"remote_entities":[],"remote_extended_read":True,"remote_read_scope":"all","remote_writes_enabled":True,"remote_write_scope":"approved","remote_config_writes_enabled":True}
        settings=validate_settings(raw)
        self.assertIn("bridge_prepare_config_change",[x["name"] for x in definitions(settings)])
        self.assertNotIn("bridge_prepare_config_change",[x["name"] for x in definitions({**settings,"config_writes":False})])
if __name__=="__main__":unittest.main()

class TimePatternTests(unittest.TestCase):
    # Reuse the isolated fixture without inheriting and rerunning old tests.
    setUp=ConfigEditor.setUp
    io=ConfigEditor.io
    execute=ConfigEditor.execute
    plan=ConfigEditor.plan
    restore=ConfigEditor.restore
    def test_create_update_restore_periodic_trigger(self):
        old={**AUTO,"triggers":[{"trigger":"time_pattern","minutes":"/5"}]}
        new={**AUTO,"triggers":[{"platform":"time_pattern","hours":"*","minutes":"/15","seconds":0}]}
        first=self.execute(self.plan("automation","create",old))
        second=self.execute(self.plan("automation","update",new))
        self.assertEqual(second["configuration"],new)
        self.assertEqual(self.restore(second["backup_id"])["configuration"],old)
        self.assertTrue(first["verified"])
    def test_refuses_unbounded_or_ambiguous_time_patterns(self):
        for extra in ({"seconds":1},{"minutes":"*"},{"minutes":"/1"},{"minutes":"/2"},{"minutes":"/0"},{"hours":24},{"hours":True},{"minutes":60},{"minutes":False},{"minutes":"/5","seconds":"*"},{"minutes":"/5","platform":"time_pattern"},{"minutes":"/5","event_type":"custom"}):
            with self.assertRaises(BridgeError):c.normalize("automation","demo",{**AUTO,"triggers":[{"trigger":"time_pattern",**extra}]})

class NativeConfigOptionsTests(ConfigEditor):
    def test_exact_native_options_and_restore(self):
        old={**AUTO,"mode":"queued","max":4,"max_exceeded":"warning",
             "triggers":[{"trigger":"state","entity_id":["binary_sensor.a","binary_sensor.b"],"from":["off","unknown"],"to":"on","enabled":True,"for":{"minutes":2}}],
             "conditions":[{"condition":"state","entity_id":["binary_sensor.c","binary_sensor.d"],"state":["on","unknown"],"match":"any","for":{"seconds":30},"enabled":False},
                           {"condition":"numeric_state","entity_id":["sensor.a","sensor.b"],"above":"input_number.low","below":30,"attribute":"temperature"}],
             "actions":[{"delay":{"seconds":5},"enabled":False},{"action":"light.turn_on","target":{"entity_id":"light.demo"},"continue_on_error":True}]}
        new={**old,"max":5}
        self.execute(self.plan("automation","create",old))
        done=self.execute(self.plan("automation","update",new))
        self.assertEqual(done["configuration"],new)
        self.assertEqual(self.restore(done["backup_id"])["configuration"],old)
    def test_disabled_steps_are_still_validated(self):
        for sequence in ([{"delay":{"minutes":True}}],[{"delay":{"hours":24,"seconds":1}}],[{"delay":5,"enabled":"false"}],[{"delay":5,"continue_on_error":1}],[{"action":"shell_command.run","target":{"entity_id":"switch.fixture"},"enabled":False}]):
            with self.assertRaises(BridgeError):c.normalize("script","demo",{"alias":"Fixture","sequence":sequence})
    def test_clause_and_mode_bounds(self):
        for tr in ({"trigger":"state","entity_id":["sensor.a","sensor.a"],"to":"on"},{"trigger":"state","entity_id":["sensor.a"],"from":"off","not_from":"on"},{"trigger":"state","entity_id":"sensor.a","to":["on","on"]},{"trigger":"numeric_state","entity_id":"sensor.a","above":"input_text.demo"},{"trigger":"numeric_state","entity_id":"sensor.a","above":5,"attribute":"password"},{"trigger":"time","at":"06:00","match":"any"}):
            with self.assertRaises(BridgeError):c.normalize("automation","demo",{**AUTO,"triggers":[tr]})
        for config in ({**AUTO,"mode":"single","max":2},{**AUTO,"mode":"queued","max":True},{**AUTO,"mode":"parallel","max":21},{**AUTO,"max_exceeded":"unknown"}):
            with self.assertRaises(BridgeError):c.normalize("automation","demo",config)

class BlueprintInstanceTests(ConfigEditor):
    def io(self,domain,id,method="GET",value=None):
        if method=="VALIDATE_BLUEPRINT":
            return c.record_digest({"instance":value,"revision":getattr(self,"template_revision",1)})
        return super().io(domain,id,method,value)
    def test_create_update_delete_and_restore_instance(self):
        value={"alias":"Fixture","use_blueprint":{"path":"owner/demo.yaml","input":{"source":"sensor.a","targets":["light.a"],"threshold":2.5,"enabled":True}}}
        first=self.execute(self.plan("automation","create",value))
        self.assertEqual(first["configuration"],value)
        desired={**value,"use_blueprint":{**value["use_blueprint"],"input":{**value["use_blueprint"]["input"],"threshold":3}}}
        second=self.execute(self.plan("automation","update",desired))
        self.assertEqual(self.restore(second["backup_id"])["configuration"],value)
        removed=self.execute(self.plan("automation","delete"))
        self.assertIsNone(removed["configuration"])
        self.assertEqual(self.restore(removed["backup_id"])["configuration"],value)
    def test_expansion_change_rejects_before_write(self):
        value={"alias":"Fixture","use_blueprint":{"path":"owner/demo.yaml","input":{"source":"sensor.a"}}}
        plan=self.plan("automation","create",value)
        self.template_revision=2
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):self.execute(plan)
        self.assertFalse(any(method=="POST" for _,_,method in self.calls))
    def test_no_template_switch_or_untyped_input(self):
        value={"alias":"Fixture","use_blueprint":{"path":"owner/demo.yaml","input":{"source":"sensor.a"}}}
        self.execute(self.plan("automation","create",value))
        with self.assertRaises(BridgeError):self.plan("automation","update",{**value,"use_blueprint":{"path":"owner/other.yaml","input":{}}})
        for x in ("free text",{"nested":True},["sensor.a","sensor.a"]):
            with self.assertRaises(BridgeError):c.normalize("automation","demo",{**value,"use_blueprint":{"path":"owner/demo.yaml","input":{"source":x}}})

    def test_native_blueprint_suffix(self):
        value={"alias":"Fixture","use_blueprint":{"path":"owner/demo.yml","input":{}}}
        with self.assertRaises(BridgeError):c.normalize("automation","demo",value)


class NativeEditorShapeTests(unittest.TestCase):
    def test_native_empty_data_and_single_weekday_are_preserved(self):
        for service,entity in (("switch.turn_off","switch.demo"),("light.turn_on","light.demo"),("cover.open_cover","cover.demo")):
            value={"alias":"Fixture","sequence":[{"condition":"time","weekday":"mon"},{"action":service,"target":{"entity_id":entity},"data":{}}]}
            self.assertEqual(c.normalize("script","demo",value),value)
            for bad in (None,[],{"unexpected":1}):
                altered={**value,"sequence":[{**value["sequence"][1],"data":bad}]}
                with self.assertRaises(BridgeError):c.normalize("script","demo",altered)
        for day in ("Monday",[],["mon","mon"],[{}],True):
            with self.assertRaises(BridgeError):c.normalize("script","demo",{"alias":"Fixture","sequence":[{"condition":"time","weekday":day}]})
    def test_bounded_literal_time_list_preserves_native_shape(self):
        value={"alias":"Fixture","triggers":[{"trigger":"time","at":["06:00","18:30:00"]}],"actions":[{"action":"light.turn_on","target":{"entity_id":"light.demo"},"data":{}}]}
        self.assertEqual(c.normalize("automation","demo",value),value)
        for times in ([],["06:00","06:00:00"],["24:00"],["{{ now() }}"],[{}],["06:00"]*21):
            with self.assertRaises(BridgeError):c.normalize("automation","demo",{**value,"triggers":[{"trigger":"time","at":times}]})


class BoundedNativeWaitTests(unittest.TestCase):
    def test_literal_duration_variants_preserve_configuration(self):
        for value in ("01:30","00:00:01",{"milliseconds":250},{"seconds":1,"milliseconds":500},{"days":1},{"hours":23,"minutes":59,"seconds":59,"milliseconds":999}):
            config={"alias":"Fixture","sequence":[{"delay":value}]}
            self.assertEqual(c.normalize("script","demo",config),config)
        for value in ("00:00","24:00",{"milliseconds":1000},{"days":1,"milliseconds":1},{"seconds":True},{"days":2},{"milliseconds":-1},{"seconds":"{{ 1 }}"},{"weeks":1}):
            with self.assertRaises(BridgeError):c.normalize("script","demo",{"alias":"Fixture","sequence":[{"delay":value}]})
    def test_wait_blocks_use_existing_validators_and_explicit_timeout(self):
        trigger={"trigger":"state","entity_id":"binary_sensor.demo","to":"on"}
        predicate="{{ is_state('binary_sensor.demo', 'on') }}"
        blocks=[{"wait_for_trigger":[trigger],"timeout":{"minutes":2},"continue_on_timeout":False},{"wait_template":predicate,"timeout":{"seconds":2,"milliseconds":500}}]
        value={"alias":"Fixture","sequence":blocks}
        self.assertEqual(c.normalize("script","demo",value),value)
        for block in ({"wait_for_trigger":[trigger]},{"wait_for_trigger":[],"timeout":5},{"wait_for_trigger":[trigger]*11,"timeout":5},{"wait_for_trigger":[{"trigger":"event","event_type":"demo"}],"timeout":5},{"wait_template":predicate},{"wait_template":"{{ now() }}","timeout":5},{"wait_template":predicate,"timeout":0},{"wait_template":predicate,"timeout":5,"continue_on_timeout":"false"},{"wait_template":predicate,"wait_for_trigger":[trigger],"timeout":5},{"wait_template":predicate,"timeout":5,"data":{}}):
            with self.assertRaises(BridgeError):c.normalize("script","demo",{"alias":"Fixture","sequence":[block]})


class NativeStopTests(unittest.TestCase):
    def test_literal_stop_preserves_configuration(self):
        for step in ({"stop":""},{"stop":"Fixture complete","error":True},{"stop":"Fixture complete","enabled":False}):
            value={"alias":"Fixture","sequence":[step]}
            self.assertEqual(c.normalize("script","demo",value),value)
        for step in ({"stop":None},{"stop":"{{ now() }}"},{"stop":"Fixture","response_variable":"result"},{"stop":"Fixture","error":"false"},{"stop":"Fixture","action":"switch.turn_on"}):
            with self.assertRaises(BridgeError):c.normalize("script","demo",{"alias":"Fixture","sequence":[step]})


class NativePartialPatchTests(unittest.TestCase):
    def fixture(self):
        return {"id":"123","alias":"Original","description":"Fixture","triggers":[{"trigger":"time","at":"08:00"}],"actions":[{"delay":{"seconds":2}},{"variables":{"opaque":"{{ existing_template }}"}}],"unknown":{"value":"synthetic-private"}}
    def op(self,raw,edits,result=None):
        value={"expected_sha256":c.patch_digest("automation","123",raw),"edits":edits}
        if result is not None:value["result_sha256"]=result
        return {"action":"native_config_patch","target":"automation:123","configuration":json.dumps(value)}
    def test_patch_preserves_opaque_configuration_and_exact_inverse(self):
        import copy
        raw=self.fixture()
        edits=[{"path":["alias"],"value":"Renamed"},{"path":["actions",0,"delay"],"value":{"seconds":3}},{"path":["triggers",0,"at"],"value":"09:00"}]
        op=self.op(raw,edits)
        prior,wanted=c.patch_prior_and_desired(op,raw)
        expected=copy.deepcopy(raw);expected["alias"]="Renamed";expected["actions"][0]["delay"]={"seconds":3};expected["triggers"][0]["at"]="09:00"
        self.assertEqual(wanted,expected)
        self.assertNotIn("synthetic-private",json.dumps(prior))
        self.assertNotIn("existing_template",json.dumps(prior))
        reverse=self.op(wanted,prior["values"],prior["sha256"])
        self.assertEqual(c.patch_prior_and_desired(reverse,wanted)[1],raw)
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):c.patch_prior_and_desired(op,wanted)
    def test_native_dispatch_readback_and_receipt(self):
        import copy
        from unittest.mock import Mock
        raw=self.fixture();state=[raw];op=self.op(raw,[{"path":["alias"],"value":"Renamed"}])
        prior=c.patch_inspect(op,lambda _:state[0])
        def send(path,value):
            self.assertEqual(path,"config/automation/config/123")
            state[0]=copy.deepcopy(value)
            return {"result":"ok"}
        writer=Mock(side_effect=send);receipt=Mock()
        stage,observed=c.patch_dispatch(op,prior,lambda _:state[0],writer,receipt,lambda probe:probe())
        self.assertEqual(stage,"done")
        writer.assert_called_once();receipt.assert_called_once()
        self.assertEqual(c.patch_verify(op,receipt.call_args.args[0],lambda _:state[0]),observed)
        state[0]["unknown"]["value"]="changed"
        with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):c.patch_verify(op,receipt.call_args.args[0],lambda _:state[0])
    def test_no_arbitrary_path_or_opaque_touched_block(self):
        raw=self.fixture()
        for edit in ({"path":["unknown","value"],"value":"Other"},{"path":["alias"],"value":"{{ now() }}"},{"path":["actions",0,"delay"],"value":0},{"path":["actions",1,"delay"],"value":3},{"path":["triggers",0,"at"],"value":"{{ now() }}"}):
            with self.assertRaises(BridgeError):c.patch_prior_and_desired(self.op(raw,[edit]),raw)
        with self.assertRaises(BridgeError):c.patch_prior_and_desired(self.op(raw,[{"path":["alias"],"value":"Renamed"}]*2),raw)
        with self.assertRaises(BridgeError):c.patch_digest("automation","123",{**raw,"use_blueprint":{"path":"demo.yaml"}})
        with self.assertRaises(BridgeError):c.patch_digest("automation","123",{**raw,"id":"456"})


class NestedNativePatchTests(NativePartialPatchTests):
    def test_nested_delay_and_wait_timeout_preserve_other_top_level_actions(self):
        import copy
        raw=self.fixture()
        condition={"condition":"state","entity_id":"binary_sensor.demo","state":"on"}
        raw["actions"][0]={"choose":[{"conditions":[condition],"sequence":[{"if":[condition],"then":[{"delay":2}],"else":[{"wait_for_trigger":[{"trigger":"state","entity_id":"binary_sensor.demo","to":"on"}],"timeout":5}]}]}]}
        delay=["actions",0,"choose",0,"sequence",0,"then",0,"delay"]
        timeout=["actions",0,"choose",0,"sequence",0,"else",0,"timeout"]
        edits=[{"path":delay,"value":3},{"path":timeout,"value":{"seconds":6}}]
        prior,wanted=c.patch_prior_and_desired(self.op(raw,edits),raw)
        expected=copy.deepcopy(raw)
        branch=expected["actions"][0]["choose"][0]["sequence"][0]
        branch["then"][0]["delay"]=3
        branch["else"][0]["timeout"]={"seconds":6}
        self.assertEqual(wanted,expected)
        self.assertEqual(c.patch_prior_and_desired(self.op(wanted,prior["values"],prior["sha256"]),wanted)[1],raw)
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):c.patch_prior_and_desired(self.op(raw,edits),wanted)
        broken=copy.deepcopy(raw);broken["actions"][0]["choose"][0]["sequence"].append({"variables":{"opaque":"{{ existing_template }}"}})
        # P107: an opaque sibling does not block eligible nested leaves.
        previous,changed=c.patch_prior_and_desired(self.op(broken,edits),broken)
        self.assertEqual(changed["actions"][0]["choose"][0]["sequence"][-1],broken["actions"][0]["choose"][0]["sequence"][-1])
        self.assertEqual(c.patch_prior_and_desired(self.op(changed,previous["values"],previous["sha256"]),changed)[1],broken)
        for path in (["actions",0,"repeat","sequence",0,"delay"],["actions",0,"choose",0,"conditions",0,"delay"],["actions",0,"choose",30,"sequence",0,"delay"],["actions",0,"choose",0,"sequence",0,"then",9,"delay"]):
            with self.assertRaises(BridgeError):c.patch_prior_and_desired(self.op(raw,[{"path":path,"value":3}]),raw)


class NativePatchCandidateTests(unittest.TestCase):
    def test_candidate_discovery_reports_only_valid_existing_paths(self):
        raw={"id":"123","alias":"Demo","description":"{{ existing_template }}","triggers":[{"trigger":"time","at":"08:00"}],
             "actions":[{"delay":2},{"if":[{"condition":"state","entity_id":"binary_sensor.demo","state":"on"}],"then":[{"delay":3}]},
                        {"variables":{"opaque":"fixture-private"}},{"delay":"{{ existing_template }}"}]}
        result=c.patch_candidates("automation",raw)
        self.assertEqual(result["scope"],"validated_existing_leaves")
        self.assertFalse(result["truncated"])
        self.assertEqual([x for x in result["items"] if not x["kind"].startswith("structural_")],[
            {"path":["alias"],"kind":"metadata"},{"path":["actions",0,"delay"],"kind":"delay"},
            {"path":["actions",1,"if",0,"state"],"kind":"condition_state"},
            {"path":["actions",1,"then",0,"delay"],"kind":"delay"},{"path":["triggers",0,"at"],"kind":"time"}])
        self.assertIn({"path":["actions",0,"entry"],"kind":"structural_action"},result["items"])
        self.assertIn({"path":["triggers",0,"entry"],"kind":"structural_trigger"},result["items"])
        self.assertNotIn("fixture-private",json.dumps(result))
        self.assertNotIn("existing_template",json.dumps(result))
    def test_candidate_limit_and_invalid_root(self):
        raw={"sequence":[{"delay":i+1} for i in range(50)]}
        result=c.patch_candidates("script",raw)
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["items"]),40)
        raw={"sequence":[{"if":[{"condition":"state","entity_id":"binary_sensor.demo","state":"on"}],"then":[{"delay":2},{"variables":{"opaque":"fixture"}}]}]}
        self.assertEqual(c.patch_candidates("script",raw)["items"],[
            {"path":["sequence",0,"if",0,"state"],"kind":"condition_state"},
            {"path":["sequence",0,"then",0,"delay"],"kind":"delay"}])


class NativeTriggerTimingPatchTests(NativePartialPatchTests):
    def timing_fixture(self):
        raw=self.fixture()
        raw["triggers"]=[{"trigger":"state","entity_id":"binary_sensor.demo","to":"on","for":5},
                         {"platform":"time_pattern","hours":"*","minutes":"/5","seconds":0},
                         {"trigger":"numeric_state","entity_id":"sensor.demo","above":1,"for":10}]
        return raw
    def test_existing_timing_leaves_preserve_opaque_siblings_and_restore(self):
        import copy
        raw=self.timing_fixture()
        edits=[{"path":["triggers",0,"for"],"value":{"seconds":20}},
               {"path":["triggers",1,"minutes"],"value":"/10"},
               {"path":["triggers",1,"seconds"],"value":30},
               {"path":["triggers",2,"for"],"value":"00:01:00"}]
        prior,wanted=c.patch_prior_and_desired(self.op(raw,edits),raw)
        expected=copy.deepcopy(raw)
        expected["triggers"][0]["for"]={"seconds":20}
        expected["triggers"][1].update(minutes="/10",seconds=30)
        expected["triggers"][2]["for"]="00:01:00"
        self.assertEqual(wanted,expected)
        self.assertEqual(c.patch_prior_and_desired(self.op(wanted,prior["values"],prior["sha256"]),wanted)[1],raw)
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):c.patch_prior_and_desired(self.op(raw,edits),wanted)
        self.assertEqual([x for x in c.patch_candidates("automation",raw)["items"] if x["kind"] in ("trigger_duration","time_pattern","trigger_threshold")],[
            {"path":["triggers",0,"for"],"kind":"trigger_duration"},
            {"path":["triggers",1,"hours"],"kind":"time_pattern"},
            {"path":["triggers",1,"minutes"],"kind":"time_pattern"},
            {"path":["triggers",1,"seconds"],"kind":"time_pattern"},
            {"path":["triggers",2,"for"],"kind":"trigger_duration"},
            {"path":["triggers",2,"above"],"kind":"trigger_threshold"}])
    def test_invalid_timing_and_wrong_trigger_rejected(self):
        raw=self.timing_fixture()
        for i,leaf,value in ((0,"for",0),(0,"for","{{ now() }}"),(0,"seconds",1),
                             (1,"minutes","/1"),(1,"seconds","*"),(1,"hours",24),(1,"for",5),
                             (2,"for",{"days":1,"seconds":1})):
            with self.subTest(index=i,leaf=leaf,value=value):
                with self.assertRaises(BridgeError):
                    c.patch_prior_and_desired(self.op(raw,[{"path":["triggers",i,leaf],"value":value}]),raw)
        raw["triggers"][1]={"trigger":"time_pattern","seconds":0}
        self.assertFalse(any(row["path"][:2]==["triggers",1] for row in c.patch_candidates("automation",raw)["items"]))

class NativeConditionAndRepeatPatchTests(NativePartialPatchTests):
    def test_literal_conditions_and_repeat_preserve_untouched_configuration(self):
        import copy
        raw=self.fixture()
        raw["conditions"]=[{"condition":"and","conditions":[{"condition":"numeric_state","entity_id":"sensor.demo","above":1,"below":20},
                          {"condition":"time","before":"22:00","weekday":["mon"]}]}]
        raw["triggers"]=[{"trigger":"numeric_state","entity_id":"sensor.demo","above":1,"below":20}]
        raw["actions"][0]={"repeat":{"count":2,"sequence":[{"delay":5}]}}
        edits=[{"path":["triggers",0,"above"],"value":2},
               {"path":["conditions",0,"conditions",0,"below"],"value":18},
               {"path":["conditions",0,"conditions",1,"weekday"],"value":["mon","fri"]},
               {"path":["actions",0,"repeat","sequence",0,"delay"],"value":10}]
        prior,wanted=c.patch_prior_and_desired(self.op(raw,edits),raw)
        expected=copy.deepcopy(raw)
        expected["triggers"][0]["above"]=2
        expected["conditions"][0]["conditions"][0]["below"]=18
        expected["conditions"][0]["conditions"][1]["weekday"]=["mon","fri"]
        expected["actions"][0]["repeat"]["sequence"][0]["delay"]=10
        self.assertEqual(wanted,expected)
        self.assertEqual(c.patch_prior_and_desired(self.op(wanted,prior["values"],prior["sha256"]),wanted)[1],raw)
        hints={tuple(x["path"]):x["kind"] for x in c.patch_candidates("automation",raw)["items"]}
        for edit in edits:self.assertIn(tuple(edit["path"]),hints)
        for path,value in ((["triggers",0,"above"],"sensor.other"),(["triggers",0,"above"],25),
                           (["conditions",0,"conditions",1,"before"],"25:00"),
                           (["conditions",0,"conditions",1,"weekday"],["mon","mon"]),
                           (["actions",0,"repeat","count"],21)):
            with self.assertRaises(BridgeError):c.patch_prior_and_desired(self.op(raw,[{"path":path,"value":value}]),raw)


class AtomicNativeLiteralPatchTests(NativePartialPatchTests):
    def test_numeric_bounds_are_validated_as_one_final_configuration(self):
        import copy
        raw=self.fixture()
        raw["conditions"]=[{"condition":"numeric_state","entity_id":"sensor.demo","above":1,"below":5}]
        original=copy.deepcopy(raw)
        a={"path":["conditions",0,"above"],"value":10}
        b={"path":["conditions",0,"below"],"value":20}
        for edits in ([a,b],[b,a]):
            prior,wanted=c.patch_prior_and_desired(self.op(raw,edits),raw)
            self.assertEqual(raw,original)
            expected=copy.deepcopy(raw)
            expected["conditions"][0].update(above=10,below=20)
            self.assertEqual(wanted,expected)
            self.assertEqual(c.patch_prior_and_desired(self.op(wanted,prior["values"],prior["sha256"]),wanted)[1],raw)
        with self.assertRaises(BridgeError):c.patch_prior_and_desired(self.op(raw,[a]),raw)
        with self.assertRaises(BridgeError):c.patch_prior_and_desired(self.op(raw,[a,{"path":b["path"],"value":8}]),raw)
