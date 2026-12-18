import sys
import json
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from admin_reads import admin_read,REGISTRIES,PRIMARY,SUPERVISOR
from core_reads import local_ws
from mcp_server import dispatch,definitions,validate_settings

SETTINGS={"extended_read":True,"read_scope":"all"}
class AdminTests(unittest.TestCase):
    def test_registry_projection_and_pages(self):
        for dataset,key in PRIMARY.items():
            if dataset=="apps":continue
            with self.subTest(dataset=dataset):
                rows=[{key:"demo.one","name":"Demo","password":"synthetic-private","options":{"token":"synthetic-private"}},{key:"demo.two"},{key:"demo.api_key"}]
                ws=Mock(return_value=rows)
                result=admin_read(SETTINGS,{"dataset":dataset,"limit":1},ws)
                self.assertEqual(result["total"],2)
                self.assertEqual(result["next_offset"],1)
                self.assertEqual(result["items"][0][key],"demo.one")
                self.assertNotIn("synthetic-private",json.dumps(result))
                self.assertEqual(admin_read(SETTINGS,{"dataset":dataset,"offset":1,"limit":1},ws)["items"][0][key],"demo.two")
                self.assertEqual(ws.call_args.args[1],{})
    def test_catalog_snapshot_filters_secrets_and_refuses_partial_or_duplicate_sources(self):
        def ws(cmd,args):
            return {"config/entity_registry/list":[{"entity_id":"sensor.demo","id":"stable123","name":"Demo","options":{"token":"synthetic-private"}},{"entity_id":"sensor.api_key","name":"secret"}],"config/device_registry/list":[{"id":"device1","name":"Device","identifiers":[["serial","synthetic-private"]]}],"config_entries/get":[{"entry_id":"entry1","title":"Entry","domain":"demo","data":{"password":"synthetic-private"}}]}[cmd]
        def read(path):
            return [{"entity_id":"sensor.demo","state":"synthetic-private","attributes":{"unit_of_measurement":"°C"}},{"entity_id":"automation.demo","state":"on","attributes":{"friendly_name":"Auto"}}] if path=="states" else {"components":["demo"],"latitude":45,"token":"synthetic-private"}
        a=admin_read(SETTINGS,{"dataset":"catalog_snapshot"},ws,read)
        self.assertEqual(len(a["items"]),6)
        self.assertFalse(a["automation_configs_included"])
        self.assertEqual(a["identity_coverage"]["sources"]["registry_entities"],{"observed":2,"accepted":1,"omitted":1})
        self.assertEqual(a["identity_coverage"]["sources"]["runtime_entities"],{"observed":2,"accepted":2,"omitted":0})
        self.assertFalse(a["identity_coverage"]["effective_complete"])
        self.assertEqual(a["identity_quality"],{"entities":{"registry_key":1,"registry_without_key":0,"runtime_only":1},"stable_rename_verified":False})
        self.assertNotIn("synthetic-private",json.dumps(a))
        self.assertNotIn("sensor.api_key",json.dumps(a))
        self.assertEqual(a,admin_read(SETTINGS,{"dataset":"catalog_snapshot"},ws,read))
        with self.assertRaisesRegex(BridgeError,"CATALOG_SNAPSHOT_UNVERIFIED"):
            admin_read(SETTINGS,{"dataset":"catalog_snapshot"},ws,lambda path:read(path)*2 if path=="states" else read(path))
        with self.assertRaises(BridgeError):admin_read(SETTINGS,{"dataset":"catalog_snapshot","limit":1},ws,read)
        with self.assertRaises(BridgeError):admin_read({**SETTINGS,"read_scope":"selected"},{"dataset":"catalog_snapshot"},ws,read)
    def test_exact_registry_detail_and_fail_closed(self):
        for dataset,key in (("entities","entity_id"),("devices","id"),("areas","area_id"),("floors","floor_id"),("labels","label_id")):
            identifier="sensor.demo" if dataset=="entities" else "demo"
            args={"dataset":dataset,"registry_id":identifier}
            ws=Mock(return_value=[{key:identifier,"name":"Demo","password":"synthetic-private"},{key:"other"}])
            result=admin_read(SETTINGS,args,ws)
            self.assertEqual(result["registry_id"],identifier)
            self.assertEqual(result["result"],{key:identifier,"name":"Demo"})
            for bad in ({**args,"registry_id":"../demo"},{**args,"registry_id":"api_key"},{**args,"offset":0}):
                with self.assertRaises(BridgeError):admin_read(SETTINGS,bad,ws)
            with self.assertRaisesRegex(BridgeError,"REGISTRY_ID_UNVERIFIED"):admin_read(SETTINGS,args,lambda *_:[])
            with self.assertRaisesRegex(BridgeError,"REGISTRY_ID_UNVERIFIED"):admin_read(SETTINGS,args,lambda *_:[{key:identifier},{key:identifier}])
        with self.assertRaises(BridgeError):admin_read(SETTINGS,{"dataset":"apps","registry_id":"demo"},Mock())
    def test_dashboard_only_allowed_keys_and_explicit_path(self):
        ws=Mock(return_value={"views":[{"title":"Main","cards":[{"type":"entities","entities":["sensor.demo"],"tap_action":{"service":"shell_command.demo"},"url":"https://example.org","password":"synthetic"}]}],"resources":[{"url":"private"}]})
        result=admin_read(SETTINGS,{"dataset":"dashboard_config","dashboard":"lovelace-demo"},ws)
        self.assertEqual(ws.call_args.args,("lovelace/config",{"url_path":"lovelace-demo"}))
        self.assertEqual(result["result"],{"views":[{"title":"Main","cards":[{"type":"entities","entities":["sensor.demo"]}]}]})
        from dashboard_patch import digest
        self.assertEqual(result["configuration_sha256"],digest(ws.return_value))
        original=result["configuration_sha256"]
        ws.return_value["views"][0]["cards"][0]["password"]="changed"
        other=admin_read(SETTINGS,{"dataset":"dashboard_config","dashboard":"lovelace-demo"},ws)
        self.assertEqual(other["result"],result["result"])
        self.assertNotEqual(other["configuration_sha256"],original)
        self.assertNotIn("changed",json.dumps(other))
        with self.assertRaises(BridgeError):admin_read(SETTINGS,{"dataset":"dashboard_config","dashboard":"../../test"},ws)
    def test_typed_popup_discovery_filters_action_and_opaque_fields(self):
        content={"type":"vertical-stack","cards":[{"type":"custom:mushroom-template-card","primary":"Demo content","entity":"sensor.demo","card_mod":{"style":"synthetic-private"}}]}
        card={"type":"tile","tap_action":{"action":"fire-dom-event","browser_mod":{"service":"browser_mod.popup","data":{"content":content,"secret":"synthetic-secret"}}}}
        wrong={"type":"tile","tap_action":{"action":"fire-dom-event","browser_mod":{"service":"browser_mod.close_popup","data":{"content":content}}}}
        raw={"views":[{"sections":[{"cards":[card,wrong]}]}]}
        result=admin_read(SETTINGS,{"dataset":"dashboard_config","dashboard":"dashboard-demo"},Mock(return_value=raw))
        self.assertEqual(result["popup_layouts"],{"scope":"typed_tap_action_popup","items":[{"path":["views",0,"sections",0,"cards",0,"popup"],"content":{"type":"vertical-stack","cards":[{"type":"custom:mushroom-template-card","entity":"sensor.demo","primary":"Demo content"}]}}],"truncated":False,"page":{"offset":0,"limit":16,"next_offset":None,"scan_limited":False}})
        self.assertNotIn("synthetic-private",json.dumps(result))
        self.assertNotIn("synthetic-secret",json.dumps(result))
        raw={"views":[{"cards":[card for _ in range(17)]}]}
        result=admin_read(SETTINGS,{"dataset":"dashboard_config","dashboard":"dashboard-demo"},Mock(return_value=raw))
        self.assertEqual(len(result["popup_layouts"]["items"]),16)
        self.assertTrue(result["popup_layouts"]["truncated"])

    def test_supervisor_and_backup_metadata(self):
        for dataset,path in SUPERVISOR.items():
            data={"addons":[{"slug":"demo_app","name":"Demo","watchdog":True,"options":{"token":"synthetic"}}]} if dataset=="apps" else {"version":"2026.12.1","cpu_percent":5.5,"token":"synthetic"}
            ws=Mock(return_value={"result":"ok","data":data})
            result=admin_read(SETTINGS,{"dataset":dataset},ws)
            self.assertEqual(ws.call_args.args,("supervisor/api",{"endpoint":path,"method":"get"}))
            self.assertNotIn("synthetic",json.dumps(result))
        result=admin_read(SETTINGS,{"dataset":"backups"},lambda *_:{"backups":[{"backup_id":"backup123","name":"Demo backup","agents":{"private_agent":{"size":123456}},"failed_agent_ids":["private_agent"],"password":"synthetic"}]})
        self.assertEqual(result["items"][0]["size_bytes"],123456)
        self.assertEqual(result["items"][0]["failed_destinations"],1)
        self.assertNotIn("private_agent",json.dumps(result))
        self.assertNotIn("synthetic",json.dumps(result))
    def test_selected_scope_and_arbitrary_commands_rejected_before_io(self):
        ws=Mock()
        for args in ({"dataset":"devices","path":"anything"},{"dataset":"unknown"},{"dataset":"apps","method":"post"},{"dataset":"dashboard_config","dashboard":"secrets"}):
            with self.assertRaises(BridgeError):admin_read(SETTINGS,args,ws)
        with self.assertRaises(BridgeError):admin_read({**SETTINGS,"read_scope":"selected"},{"dataset":"devices"},ws)
        ws.assert_not_called()
        for command,params in (("call_service",{}),("supervisor/api",{"endpoint":"/addons","method":"post"}),("supervisor/api",{"endpoint":"/addons/self/options","method":"get"}),("lovelace/config",{"url_path":"../secrets"}),("config/entity_registry/list",{"type":"call_service"})):
            with self.assertRaises(BridgeError):local_ws(command,params,token="synthetic",connect=ws)
        ws.assert_not_called()
    def test_catalog_dispatch(self):
        raw={"remote_enabled":True,"remote_provider":"tailscale","remote_host":"demo.example.ts.net","remote_token":"a"*64,"remote_entities":["sensor.demo"],"remote_extended_read":True,"remote_read_scope":"all"}
        settings=validate_settings(raw)
        self.assertIn("bridge_read_admin",[x["name"] for x in definitions(settings)])
        msg={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"bridge_read_admin","arguments":{"dataset":"devices"}}}
        with patch("mcp_server.admin_read",return_value={"dataset":"devices","items":[],"total":0,"next_offset":None,"filtered":True}) as read:
            self.assertFalse(dispatch(msg,settings)["result"]["isError"])
            self.assertIn("error",dispatch(msg,{**settings,"read_scope":"selected"}))
            read.assert_called_once()

if __name__=="__main__":unittest.main()

class DiagnosticReadTests(unittest.TestCase):
    def test_repairs_filtered_and_sorted(self):
        rows=[{"domain":"demo","issue_id":"a","severity":"warning","ignored":False,"is_fixable":True,"translation_placeholders":{"message":"private-value"},"learn_more_url":"https://private.example/"},{"domain":"demo","issue_id":"b","severity":"error","ignored":True,"is_fixable":False}]
        ws=Mock(return_value={"issues":rows})
        r=admin_read(SETTINGS,{"dataset":"repairs","domains":["demo"]},ws)
        self.assertEqual(r["total"],1)
        self.assertNotIn("private-value",json.dumps(r))
        self.assertNotIn("https://",json.dumps(r))
        self.assertEqual(admin_read(SETTINGS,{"dataset":"repairs","include_ignored":True,"severity":"error"},ws)["items"][0]["issue_id"],"b")
        self.assertEqual(ws.call_args.args,("repairs/list_issues",{}))
        for args in ({"domains":["../demo"]},{"include_ignored":"yes"},{"severity":"debug"}):
            with self.assertRaises(BridgeError):admin_read(SETTINGS,{"dataset":"repairs",**args},ws)
    def test_recorder_metadata(self):
        rows=[{"statistic_id":"sensor.energy","name":"Energy","mean_type":0,"has_sum":True,"unit_class":"energy","statistics_unit_of_measurement":"kWh","private":"private-value"},{"statistic_id":"sensor.temp","name":"Temperature","has_mean":True,"has_sum":False,"unit_class":"temperature"},{"statistic_id":"sensor.api_key","mean_type":1,"has_sum":False}]
        ws=Mock(return_value=rows)
        a=admin_read(SETTINGS,{"dataset":"statistics_metadata","statistic_type":"sum","unit_class":"energy","query":"energy"},ws)
        self.assertEqual(a["total"],1);self.assertEqual(a["items"][0]["statistic_id"],"sensor.energy")
        self.assertNotIn("private-value",json.dumps(a))
        self.assertEqual(ws.call_args.args,("recorder/list_statistic_ids",{"statistic_type":"sum"}))
        self.assertEqual(admin_read(SETTINGS,{"dataset":"statistics_metadata","statistic_type":"mean"},ws)["items"][0]["mean_type"],1)
    def test_blueprints_project_no_inputs_or_errors(self):
        ws=Mock(return_value={"author/demo.yaml":{"metadata":{"name":"Demo","domain":"automation","description":"private-value","input":{"password":"private-value"}}},"author/invalid.yaml":{"error":"private-value"},"../secret.yaml":{"error":"private-value"}})
        a=admin_read(SETTINGS,{"dataset":"blueprints","domain":"automation"},ws)
        self.assertEqual(a["total"],2);self.assertNotIn("private-value",json.dumps(a))
        self.assertEqual(a["items"][1]["status"],"invalid")
        self.assertEqual(ws.call_args.args,("blueprint/list",{"domain":"automation"}))
    def test_integrations_filters_and_no_writes(self):
        ws=Mock(return_value=[{"entry_id":"one","domain":"demo","state":"setup_retry"},{"entry_id":"two","domain":"demo","state":"loaded"},{"entry_id":"three","domain":"other","state":"migration_error"}])
        self.assertEqual(admin_read(SETTINGS,{"dataset":"integrations","domains":["demo"],"status":"error"},ws)["items"][0]["entry_id"],"one")
        self.assertEqual(ws.call_args.args,("config_entries/get",{}))
        connect=Mock()
        for cmd,args in (("repairs/list_issues",{"domain":"demo"}),("blueprint/list",{"domain":"../"}),("recorder/list_statistic_ids",{"statistic_type":"bad"}),("recorder/clear_statistics",{})):
            with self.assertRaises(BridgeError):local_ws(cmd,args,token="synthetic",connect=connect)
        connect.assert_not_called()

class TraceAndLogTests(unittest.TestCase):
    def test_trace_binds_registry_id_and_omits_raw_steps(self):
        run="a"*32
        row={"domain":"automation","item_id":"original","run_id":run,"timestamp":{"start":"2026-01-01T10:00:00+00:00","finish":"2026-01-01T10:00:01+00:00"},"state":"stopped","script_execution":"finished","error":"private-value","last_step":"action/0"}
        entry={"entity_id":"automation.renamed","platform":"automation","unique_id":"original"}
        ws=Mock(side_effect=[entry,[row],entry,{**row,"trace":{"action/0":[{"path":"action/0","timestamp":row["timestamp"]["start"],"changed_variables":{"secret":"private-value"},"result":{"password":"private-value"}}]},"config":{"secret":"private-value"}}])
        r=admin_read(SETTINGS,{"dataset":"trace_list","entity_id":"automation.renamed"},ws)
        self.assertEqual(r["result"][0]["trace_id"],"automation.renamed:"+run)
        self.assertEqual(ws.call_args.args,("trace/list",{"domain":"automation","item_id":"original"}))
        detail=admin_read(SETTINGS,{"dataset":"trace_detail","trace_id":"automation.renamed:"+run},ws)
        self.assertEqual(detail["result"]["steps"][0]["has_result"],True)
        self.assertIs(detail["result"]["steps"][0]["has_template_error"],False)
        self.assertNotIn("private-value",json.dumps(detail))
        self.assertEqual(ws.call_args.args,("trace/get",{"domain":"automation","item_id":"original","run_id":run}))
        with self.assertRaisesRegex(BridgeError,"TRACE_ID_UNVERIFIED"):admin_read(SETTINGS,{"dataset":"trace_list","entity_id":"automation.renamed"},Mock(return_value={**entry,"entity_id":"automation.other"}))
        with self.assertRaises(BridgeError):admin_read(SETTINGS,{"dataset":"trace_detail","trace_id":"automation.renamed:short"},Mock())
    def test_log_metadata_only(self):
        rows=[{"name":"homeassistant.components.demo","level":"ERROR","count":3,"timestamp":1767261600.0,"first_occurred":1767261590.0,"message":["private-value"],"exception":"private-value","source":["private-value",1]},{"name":"other","level":"WARNING","count":1,"timestamp":1767261600.0,"first_occurred":1767261600.0}]
        ws=Mock(return_value=rows)
        a=admin_read(SETTINGS,{"dataset":"system_log","level":"error","logger":"demo"},ws)
        self.assertEqual(a["total"],1);self.assertEqual(a["items"][0]["count"],3)
        self.assertNotIn("private-value",json.dumps(a))
        self.assertEqual(ws.call_args.args,("system_log/list",{}))
        with self.assertRaises(BridgeError):admin_read(SETTINGS,{"dataset":"system_log","include_traceback":True},ws)

class HealthAdminTests(unittest.TestCase):
    def test_fixed_health_subscription_scope(self):
        ws=Mock(return_value={"domains":[{"domain":"homeassistant","available":3,"failed":0}],"core":{"version":"core-2026.12.0"},"completed":True})
        self.assertEqual(admin_read(SETTINGS,{"dataset":"system_health"},ws)["scope"],"health_check_availability")
        self.assertEqual(ws.call_args.args,("system_health/info",{}))
        with self.assertRaises(BridgeError):admin_read(SETTINGS,{"dataset":"system_health","limit":1},ws)
        with self.assertRaises(BridgeError):admin_read({**SETTINGS,"read_scope":"selected"},{"dataset":"system_health"},ws)

class RemainingReadTests(unittest.TestCase):
    def test_exact_blueprint_input_metadata(self):
        ws=Mock(return_value={"author/demo.yaml":{"metadata":{"domain":"automation","name":"Demo","input":{"room":{"name":"Room","default":"private-value","selector":{"entity":{"filter":"private-value"}}},"section":{"input":{"level":{"selector":{"number":{}}}}}}}}})
        args={"dataset":"blueprint_detail","domain":"automation","path":"author/demo.yaml"}
        r=admin_read(SETTINGS,args,ws)
        self.assertEqual(r["result"]["inputs"][0]["selector_type"],"entity")
        self.assertTrue(r["result"]["inputs"][0]["has_default"])
        self.assertNotIn("private-value",json.dumps(r))
        with self.assertRaises(BridgeError):admin_read(SETTINGS,{**args,"path":"../demo.yaml"},ws)
    def test_pending_flows_hide_id_and_context(self):
        ws=Mock(return_value=[{"handler":"demo","flow_id":"a"*32,"context":{"source":"reauth","token":"private-value"},"step_id":"confirm"},{"handler":"demo","flow_id":"b"*32,"context":{"source":"user"}}])
        r=admin_read(SETTINGS,{"dataset":"config_flows","domain":"demo"},ws)
        self.assertEqual(r["items"],[{"domain":"demo","source":"reauth","step_id":"confirm"}])
        self.assertNotIn("private-value",json.dumps(r))
    def test_catalog_config_flow_filter_brand_and_categories(self):
        ws=Mock(return_value={"core":{"integration":{"brand":{"name":"Demo Brand","integrations":{"demo":{"integration_type":"hub","name":"Demo","config_flow":True,"categories":["energy.solar"],"url":"private-value"}}},"yaml_only":{"integration_type":"hub","config_flow":False}},"helper":{}},"custom":{"integration":{},"helper":{}}})
        r=admin_read(SETTINGS,{"dataset":"integration_catalog","query":"brand","category":"energy"},ws)
        self.assertEqual(r["items"],[{"domain":"demo","name":"Demo","categories":["energy.solar"],"brand":"Demo Brand"}])
        self.assertNotIn("private-value",json.dumps(r))
    def test_exact_todo_and_clock(self):
        ws=Mock(return_value={"items":[{"summary":"Buy milk","status":"needs_action","due":"2026-12-10","uid":"private-value","description":"private-value"},{"summary":"Done","status":"completed"}]})
        read=Mock(return_value={"entity_id":"todo.demo","state":"1"})
        r=admin_read(SETTINGS,{"dataset":"todo_items","entity_id":"todo.demo"},ws,read)
        self.assertEqual(r["items"],[{"summary":"Buy milk","status":"needs_action","due":"2026-12-10"}])
        self.assertEqual(ws.call_args.args,("todo/item/list",{"entity_id":"todo.demo"}))
        self.assertNotIn("private-value",json.dumps(r))
        with self.assertRaises(BridgeError):admin_read(SETTINGS,{"dataset":"todo_items","entity_id":"sensor.demo"},ws,read)
        from admin_reads import local_clock
        from datetime import datetime,timezone
        r=local_clock({"dataset":"local_clock"},lambda _:{"time_zone":"Europe/Bucharest"},datetime(2026,12,9,10,tzinfo=timezone.utc))
        self.assertEqual(r["result"]["timestamp"],"2026-12-09T12:00:00+02:00")

class ContextReadTests(unittest.TestCase):
    def test_registry_search_by_name_and_disabled(self):
        ws=Mock(return_value=[{"entity_id":"sensor.a","name":"Room temperature","disabled_by":None,"options":{"token":"private-value"}},{"entity_id":"sensor.b","name":"Room temperature","disabled_by":"user"}])
        args={"dataset":"registry_search","query":"room temperature","search_type":"entity"}
        r=admin_read(SETTINGS,args,ws)
        self.assertEqual(r["items"],[{"type":"entity","id":"sensor.a","name":"Room temperature","disabled":False}])
        self.assertEqual(admin_read(SETTINGS,{**args,"include_disabled":True},ws)["total"],2)
        self.assertNotIn("private-value",json.dumps(r))
    def test_live_context_uses_device_area_fallback_and_masks_text(self):
        def ws(cmd,args):
            return {"config/area_registry/list":[{"area_id":"room","name":"Room"}],"config/entity_registry/list":[{"entity_id":"sensor.temp","device_id":"dev"},{"entity_id":"input_text.demo","area_id":"room"},{"entity_id":"sensor.other","area_id":"outside","device_id":"dev"}],"config/device_registry/list":[{"id":"dev","area_id":"room"}]}[cmd]
        def read(path):
            return [{"entity_id":eid,"state":state,"attributes":{"friendly_name":"Demo","password":"private-value"},"last_changed":"2026-01-01T10:00:00+00:00","last_updated":"2026-01-01T10:00:00+00:00"} for eid,state in (("sensor.temp","21"),("input_text.demo","private-value"),("sensor.other","30"))]
        r=admin_read(SETTINGS,{"dataset":"live_context","area":"Room"},ws,read)
        self.assertEqual([x["entity_id"] for x in r["items"]],["input_text.demo","sensor.temp"])
        self.assertEqual(r["items"][0]["state"],"[filtered]")
        self.assertNotIn("private-value",json.dumps(r))
        with self.assertRaisesRegex(BridgeError,"AREA_UNVERIFIED"):admin_read(SETTINGS,{"dataset":"live_context","area":"Unknown"},ws,read)
        with self.assertRaises(BridgeError):admin_read({**SETTINGS,"read_scope":"selected"},{"dataset":"live_context"},ws,read)
    def test_action_metadata_is_not_execution_permission(self):
        r=admin_read(SETTINGS,{"dataset":"action_search","query":"light turn on"},read=lambda _:[{"domain":"light","services":{"turn_on":{"name":"Turn on","fields":{"brightness":{"required":False,"default":"private-value"},"api_key":{}},"target":{"entity":{"domain":"light"}}}}}])
        self.assertEqual(len(r["items"]),1)
        item=r["items"][0]
        self.assertRegex(item.pop("native_schema_sha256"),r"^[a-f0-9]{64}$")
        self.assertEqual(item,{"action":"light.turn_on","name":"Turn on","fields":[{"key":"brightness","required":False,"selector_status":"not_advertised"}],"has_target":True,"target_summary":{"entity_filter_status":"projected","other_constraints_present":False,"native_schema_complete":False,"entity_filter_summary":{"form":"filter","groups":[{"domain":["light"]}],"complete":True}},"field_listing_complete":False,"omitted_field_entries":1,"fields_advertised":True})
        self.assertRegex(r["catalog_sha256"],r"^[a-f0-9]{64}$")
        self.assertNotIn("private-value",json.dumps(r))

    def test_dynamic_selector_metadata_is_partial_and_does_not_expose_values(self):
        def read(_):
            return [{"domain":"future_extension","services":{"adjust":{"fields":{
                "amount":{"required":True,"selector":{"number":{"min":0,"max":100,"step":0.5,"unit_of_measurement":"private-value"}}},
                "enabled":{"selector":{"boolean":None}},
                "mode":{"selector":{"select":{"multiple":True,"custom_value":False,"options":["private-value"]}}},
                "target":{"selector":{"entity":{"multiple":True,"filter":[{"integration":"private-value"}]}}},
                "unknown":{"selector":{"new_selector":{"data":"private-value"}}},
                "broken":{"selector":{"number":{"min":10,"max":0}}},
                "bad_step":{"selector":{"number":{"step":0}}},
                "missing":{},
                "ambiguous":{"selector":{"number":{},"boolean":{}}}
            }}}}]
        r=admin_read(SETTINGS,{"dataset":"action_search","query":"future_extension.adjust"},read=read)
        fields={f["key"]:f for f in r["items"][0]["fields"]}
        self.assertEqual(fields["amount"],{"key":"amount","required":True,"selector_status":"projected","selector_type":"number","selector_constraints":{"min":0,"max":100,"step":0.5}})
        self.assertEqual(fields["enabled"]["selector_type"],"boolean")
        self.assertEqual(fields["mode"]["selector_constraints"],{"multiple":True,"custom_value":False})
        # Invalid integration identifiers are not partially accepted as verified selectors.
        self.assertEqual(fields["target"],{"key":"target","required":False,"selector_status":"unverified"})
        self.assertEqual(fields["unknown"]["selector_constraints"],{})
        for key in ("broken","bad_step","ambiguous"):self.assertEqual(fields[key]["selector_status"],"unverified")
        self.assertEqual(fields["missing"]["selector_status"],"not_advertised")
        self.assertNotIn("private-value",json.dumps(r))

    def test_action_exact_id(self):
        r=admin_read(SETTINGS,{"dataset":"action_search","query":"light.turn_on"},read=lambda _:[{"domain":"light","services":{"turn_on":{},"turn_off":{}}}])
        self.assertEqual([x["action"] for x in r["items"]],["light.turn_on"])

class RegistrySnapshotTests(unittest.TestCase):
    def test_stable_entity_snapshot_and_helper_slug(self):
        ids=["sensor."+("long_entity_name_"*4)+"one","sensor."+("long_entity_name_"*4)+"two"]
        rows=[{"entity_id":i,"name":"Demo"} for i in ids]
        a=admin_read(SETTINGS,{"dataset":"entities","limit":1},lambda *_:rows)
        b=admin_read(SETTINGS,{"dataset":"entities","limit":1,"offset":1},lambda *_:list(reversed(rows)))
        self.assertEqual(a["snapshot"],b["snapshot"])
        self.assertNotEqual(a["items"][0]["entity_id"],b["items"][0]["entity_id"])
        changed=admin_read(SETTINGS,{"dataset":"entities","limit":1},lambda *_:[{**rows[0],"name":"Changed"},rows[1]])
        self.assertNotEqual(a["snapshot"],changed["snapshot"])
        slug="long_helper_name_"*3+"test"
        data=admin_read(SETTINGS,{"dataset":"helper_configs","helper_type":"input_number"},lambda *_:[{"id":slug,"min":0,"max":100,"step":0.1}])
        self.assertEqual(data["items"][0]["id"],slug)
        self.assertEqual(data["items"][0]["step"],0.1)
        with self.assertRaisesRegex(BridgeError,"HELPER_TYPE_REQUIRED"):
            admin_read(SETTINGS,{"dataset":"helper_configs"},lambda *_:self.fail("network"))

class NativeRegistryIdentityTests(unittest.TestCase):
    def test_native_reference_ids_survive_projection_and_secrets_do_not(self):
        did="0123456789abcdef"*2
        eid="01JABCDE1234567890ABCDEFGH"
        rows=[{"entity_id":"sensor.fixture","device_id":did,"config_entry_id":eid,"name":"Fixture","labels":["room"]},{"entity_id":"sensor.api_key","device_id":did}]
        out=admin_read(SETTINGS,{"dataset":"entities"},lambda *_:rows)
        self.assertEqual(out["total"],1)
        self.assertEqual(out["items"][0]["device_id"],did)
        self.assertEqual(out["items"][0]["config_entry_id"],eid)
        devices=admin_read(SETTINGS,{"dataset":"devices"},lambda *_:[{"id":did,"config_entries":[eid],"name":"Fixture","identifiers":[["serial","synthetic-private"]]}])
        self.assertEqual(devices["items"][0]["id"],did)
        self.assertEqual(devices["items"][0]["config_entries"],[eid])
        self.assertNotIn("synthetic-private",json.dumps(devices))


class NestedPresentationProjectionTests(unittest.TestCase):
    def test_filtered_leaf_projection_does_not_emit_opaque_values(self):
        from admin_reads import dashboard_projection
        raw={"type":"custom:future-card","display_options":{"font_size":12,"layout_options":{"color":"red","opaque":"synthetic-private"},"token":"synthetic-private","values":[1,{"token":"synthetic-private"}]}}
        self.assertEqual(dashboard_projection(raw),{"type":"custom:future-card","display_options":{"font_size":12,"layout_options":{"color":"red"}}})


class ConfigurationProviderTests(unittest.TestCase):
    def test_integration_managed_scene_does_not_guess_native_configuration_id(self):
        from admin_reads import entity_configuration
        read=Mock()
        ws=Mock(return_value={"entity_id":"scene.demo","platform":"tuya","unique_id":"demo"})
        with self.assertRaisesRegex(BridgeError,"CONFIG_PROVIDER_UNSUPPORTED"):
            entity_configuration("scene_config","scene.demo",ws,read)
        read.assert_not_called()
        for row in ({"entity_id":"scene.other","platform":"tuya"},{"entity_id":"scene.demo","platform":None},{"entity_id":"scene.demo","platform":"../invalid"}):
            with self.assertRaisesRegex(BridgeError,"CONFIG_ID_UNVERIFIED"):
                entity_configuration("scene_config","scene.demo",Mock(return_value=row),read)
        read.assert_not_called()
    def test_native_scene_uses_registry_unique_id_not_slug(self):
        from admin_reads import entity_configuration
        ws=Mock(return_value={"entity_id":"scene.renamed","platform":"homeassistant","unique_id":"native123"})
        read=Mock(return_value={"id":"native123","name":"Demo","entities":{"light.demo":{"state":"on"}}})
        r=entity_configuration("scene_config","scene.renamed",ws,read)
        read.assert_called_once_with("config/scene/config/native123")
        self.assertEqual(r["config_id"],"native123")
        self.assertFalse(r["editable"])
        read=Mock(return_value={"id":"other"})
        with self.assertRaisesRegex(BridgeError,"CONFIG_ID_UNVERIFIED"):
            entity_configuration("scene_config","scene.renamed",ws,read)


class ExactConfigurationProjectionTests(unittest.TestCase):
    def test_explicit_config_id_read_is_filtered_and_not_editable(self):
        settings={**SETTINGS,"core_reads":True}
        ws=Mock()
        read=Mock(return_value={"id":"123","alias":"Demo","actions":[{"action":"light.turn_on","target":{"entity_id":"light.demo"},"data":{"password":"synthetic-private"}}],"variables":{"private":"synthetic-private"}})
        result=admin_read(settings,{"dataset":"automation_config","config_id":"123"},ws,read)
        read.assert_called_once_with("config/automation/config/123")
        ws.assert_not_called()
        self.assertEqual(result["config_id"],"123")
        self.assertEqual(result["identity_source"],"native_config_id")
        self.assertFalse(result["configuration_complete"])
        self.assertFalse(result["editable"])
        self.assertNotIn("entity_id",result)
        self.assertNotIn("synthetic-private",json.dumps(result))
        read=Mock(return_value={"alias":"Demo","sequence":[{"delay":5}]})
        self.assertEqual(admin_read(settings,{"dataset":"script_config","config_id":"demo"},ws,read)["config_id"],"demo")
        read.assert_called_once_with("config/script/config/demo")
    def test_refuse_ambiguous_or_unauthorized_config_id_without_io(self):
        ws=Mock();read=Mock()
        settings={**SETTINGS,"core_reads":True}
        for args in ({"dataset":"automation_config","config_id":"../bad"},{"dataset":"automation_config","config_id":"123","entity_id":"automation.demo"},{"dataset":"script_config","config_id":"bad-id"},{"dataset":"scene_config","config_id":"demo"},{"dataset":"script_config","config_id":"demo","offset":1}):
            with self.assertRaises(BridgeError):admin_read(settings,args,ws,read)
        for scope in ({**settings,"read_scope":"selected"},{**settings,"core_reads":False}):
            with self.assertRaises(BridgeError):admin_read(scope,{"dataset":"script_config","config_id":"demo"},ws,read)
        read.assert_not_called();ws.assert_not_called()
    def test_reject_automation_identity_mismatch(self):
        with self.assertRaisesRegex(BridgeError,"CONFIG_ID_UNVERIFIED"):
            admin_read({**SETTINGS,"core_reads":True},{"dataset":"automation_config","config_id":"123"},Mock(),Mock(return_value={"id":"456"}))


class ConfigurationCoverageTests(unittest.TestCase):
    def test_counts_only_the_visible_filter_pass_without_exposing_omitted_data(self):
        from admin_reads import config_projection
        raw={"id":"123","alias":"Demo","variables":{"private":"synthetic-private"},
             "actions":[{"action":"light.turn_on","data":{"value":"{{ demo }}","private":"synthetic-private"}}]}
        result=config_projection("automation_config","123",raw)
        self.assertEqual(result["projection_coverage"],{"scope":"bridge_filter_pass","omitted_fields":2,"redacted_values":1})
        self.assertFalse(result["configuration_complete"])
        self.assertFalse(result["editable"])
        self.assertNotIn("synthetic-private",json.dumps(result))
        self.assertNotIn("{{ demo }}",json.dumps(result))
    def test_zero_counts_do_not_imply_editability(self):
        from admin_reads import config_projection
        result=config_projection("script_config","demo",{"alias":"Demo","sequence":[{"delay":5}]})
        self.assertEqual(result["projection_coverage"],{"scope":"bridge_filter_pass","omitted_fields":0,"redacted_values":0})
        self.assertFalse(result["configuration_complete"])
        self.assertFalse(result["editable"])
    def test_scene_filter_counts_omitted_entity_without_exposing_it(self):
        from admin_reads import config_projection
        result=config_projection("scene_config","123",{"id":"123","entities":{"light.demo":{"state":"on"},"input_text.demo":{"state":"synthetic-private"}}},"scene.demo")
        self.assertEqual(result["projection_coverage"]["omitted_fields"],1)
        self.assertEqual(result["result"]["entities"],{"light.demo":{"state":"on"}})
        self.assertNotIn("synthetic-private",json.dumps(result))


class NativeServiceSectionTests(unittest.TestCase):
    def test_native_section_fields_are_flat_and_domain_is_exact(self):
        rows=[{"domain":"future_extension","services":{"adjust":{"fields":{"advanced":{"collapsed":True,"fields":{"amount":{"required":True,"selector":{"number":{"min":0,"max":10}}},"api_key":{}}},"mode":{"selector":{"select":{"options":["synthetic-private"]}}}}}}},{"domain":"future_extension_extra","services":{"adjust":{"fields":{}}}}]
        result=admin_read(SETTINGS,{"dataset":"action_search","query":"adjust","domain":"future_extension"},read=lambda _:rows)
        self.assertEqual(len(result["items"]),1)
        item=result["items"][0]
        self.assertEqual(item["action"],"future_extension.adjust")
        self.assertEqual(item["fields"][0]["section"],"advanced")
        self.assertEqual(item["fields"][0]["key"],"amount")
        self.assertFalse(item["field_listing_complete"])
        self.assertEqual(item["omitted_field_entries"],1)
        self.assertNotIn("synthetic-private",json.dumps(result))
    def test_duplicate_grouped_parameter_is_rejected(self):
        rows=[{"domain":"future_extension","services":{"adjust":{"fields":{"advanced":{"fields":{"amount":{}}},"amount":{}}}}}]
        with self.assertRaisesRegex(BridgeError,"INVALID_UPSTREAM_RESPONSE"):
            admin_read(SETTINGS,{"dataset":"action_search","query":"adjust"},read=lambda _:rows)


class DynamicServiceRevisionTests(unittest.TestCase):
    def test_projected_catalog_revision_refresh_and_drift(self):
        rows=[{"domain":"future_extension","services":{"adjust":{"fields":{"amount":{"required":True,"selector":{"number":{"min":0,"max":10}}}}}}}]
        args={"dataset":"action_search","query":"future_extension","limit":1}
        one=admin_read(SETTINGS,args,read=lambda _:rows)
        same=admin_read(SETTINGS,{**args,"catalog_sha256":one["catalog_sha256"]},read=lambda _:rows)
        self.assertEqual(one,same)
        rows[0]["services"]["adjust"]["fields"]["amount"]["selector"]["number"]["max"]=9
        with self.assertRaisesRegex(BridgeError,"CATALOG_CHANGED"):
            admin_read(SETTINGS,{**args,"catalog_sha256":one["catalog_sha256"]},read=lambda _:rows)
        two=admin_read(SETTINGS,args,read=lambda _:rows)
        self.assertNotEqual(one["catalog_sha256"],two["catalog_sha256"])
        self.assertNotEqual(one["items"][0]["native_schema_sha256"],two["items"][0]["native_schema_sha256"])
        rows[0]["services"]["another"]={}
        three=admin_read(SETTINGS,args,read=lambda _:rows)
        self.assertEqual(three["total"],2)
        self.assertNotEqual(two["catalog_sha256"],three["catalog_sha256"])


class IntegrationRevisionTests(unittest.TestCase):
    def test_available_catalog_detects_additions_between_pages(self):
        def catalog(domains):
            return {"core":{"integration":{d:{"integration_type":"hub","name":d,"config_flow":True,"categories":["energy"]} for d in domains},"helper":{}},"custom":{"integration":{},"helper":{}}}
        args={"dataset":"integration_catalog","category":"energy","limit":1}
        ws=Mock(return_value=catalog(["demo_a","demo_b"]))
        first=admin_read(SETTINGS,args,ws)
        self.assertRegex(first["catalog_sha256"],r"^[a-f0-9]{64}$")
        ws.return_value=catalog(["demo_b","demo_a"])
        second=admin_read(SETTINGS,{**args,"offset":1,"catalog_sha256":first["catalog_sha256"]},ws)
        self.assertEqual(second["items"][0]["domain"],"demo_b")
        ws.return_value=catalog(["demo_a","demo_b","demo_c"])
        with self.assertRaisesRegex(BridgeError,"CATALOG_CHANGED"):
            admin_read(SETTINGS,{**args,"offset":1,"catalog_sha256":first["catalog_sha256"]},ws)
        ws.reset_mock()
        with self.assertRaisesRegex(BridgeError,"INVALID_ARGUMENTS"):
            admin_read(SETTINGS,{**args,"catalog_sha256":"invalid"},ws)
        ws.assert_not_called()

    def test_installed_integration_revision_is_sorted_and_filtered(self):
        rows=[{"entry_id":"entry_b","domain":"demo","title":"B","state":"loaded","data":{"private":"one"}},{"entry_id":"entry_a","domain":"demo","title":"A","state":"loaded"}]
        ws=Mock(return_value=rows)
        args={"dataset":"integrations","domains":["demo"],"status":"loaded","limit":1}
        first=admin_read(SETTINGS,args,ws)
        self.assertEqual(first["items"][0]["entry_id"],"entry_a")
        rows[0]["data"]["private"]="two"
        ws.return_value=list(reversed(rows))
        second=admin_read(SETTINGS,{**args,"offset":1,"catalog_sha256":first["catalog_sha256"]},ws)
        self.assertEqual(second["items"][0]["entry_id"],"entry_b")
        rows[0]["state"]="not_loaded"
        with self.assertRaisesRegex(BridgeError,"CATALOG_CHANGED"):
            admin_read(SETTINGS,{**args,"catalog_sha256":first["catalog_sha256"]},ws)
        ws.return_value=[rows[1],rows[1]]
        with self.assertRaisesRegex(BridgeError,"INVALID_UPSTREAM_RESPONSE"):
            admin_read(SETTINGS,args,ws)


class DashboardResourceCatalogTests(unittest.TestCase):
    def test_summary_detects_new_packages_without_urls_or_content(self):
        rows=[{"id":"a","url":"/hacsfiles/mushroom/mushroom.js?v=hidden-value","type":"module"},
              {"id":"b","url":"/local/private-file.js","type":"module"},
              {"id":"c","url":"https://example.invalid/private-url","type":"css"},
              {"id":"d","url":"data:text/javascript,private-source","type":"module"}]
        ws=Mock(return_value=rows)
        args={"dataset":"dashboard_resources"}
        result=admin_read(SETTINGS,args,ws)
        self.assertEqual(ws.call_args.args,("lovelace/resources/list",{}))
        self.assertEqual(sum(r["resource_count"] for r in result["items"]),4)
        self.assertIn({"origin":"hacsfiles","package":"mushroom","resource_type":"module","resource_count":1},result["items"])
        self.assertFalse(result["frontend_load_verified"])
        for value in ("hidden-value","private-file","private-url","private-source"):
            self.assertNotIn(value,json.dumps(result))
        ws.return_value=list(reversed(rows))
        self.assertEqual(admin_read(SETTINGS,{**args,"catalog_sha256":result["catalog_sha256"]},ws),result)
        ws.return_value=rows+[{"url":"/hacsfiles/future-card/card.js","type":"module"}]
        with self.assertRaisesRegex(BridgeError,"CATALOG_CHANGED"):
            admin_read(SETTINGS,{**args,"catalog_sha256":result["catalog_sha256"]},ws)
    def test_safe_grouping_and_scope(self):
        ws=Mock(return_value=[{"url":"/hacsfiles/api_key/card.js","type":"module"},
                             {"url":"/hacsfiles/demo/card.js","type":"future_type"},
                             {"url":"/hacsfiles/demo/card2.js","type":"future_type"}])
        args={"dataset":"dashboard_resources","limit":1}
        first=admin_read(SETTINGS,args,ws)
        self.assertEqual(first["total"],2)
        self.assertEqual(first["next_offset"],1)
        self.assertIsNone(first["items"][0]["package"])
        second=admin_read(SETTINGS,{**args,"offset":1,"catalog_sha256":first["catalog_sha256"]},ws)
        self.assertEqual(second["items"],[{"origin":"hacsfiles","package":"demo","resource_type":"other","resource_count":2}])
        self.assertNotIn("api_key",json.dumps(first))
        ws.reset_mock()
        for bad in ({**args,"catalog_sha256":"invalid"},{**args,"url":"https://example.invalid"}):
            with self.assertRaises(BridgeError):admin_read(SETTINGS,bad,ws)
        with self.assertRaises(BridgeError):admin_read({**SETTINGS,"read_scope":"selected"},args,ws)
        ws.assert_not_called()
        ws.return_value=[{"url":"/local/demo.js"}]
        with self.assertRaisesRegex(BridgeError,"INVALID_UPSTREAM_RESPONSE"):admin_read(SETTINGS,args,ws)


class VerifiedConfigIdentityTests(unittest.TestCase):
    def test_root_id_is_preserved_without_unmasking_nested_values(self):
        from admin_reads import config_projection
        identifier="a"*40
        raw={"id":identifier,"alias":identifier,"actions":[{"id":identifier,"data":{"token":"fixture"}}]}
        result=config_projection("automation_config",identifier,raw)
        self.assertEqual(result["result"]["id"],identifier)
        self.assertEqual(result["result"]["alias"],"[filtered]")
        self.assertEqual(result["result"]["actions"][0]["id"],"[filtered]")
        self.assertEqual(result["result"]["actions"][0]["data"],{})
        self.assertEqual(result["projection_coverage"],{"scope":"bridge_filter_pass","omitted_fields":1,"redacted_values":2})
        self.assertFalse(result["editable"])
        self.assertEqual(config_projection("scene_config",identifier,{"id":identifier},"scene.demo")["result"]["id"],identifier)
        self.assertEqual(config_projection("script_config","demo",{"id":identifier})["result"]["id"],"[filtered]")

    def test_unverified_or_sensitive_root_identity_is_rejected(self):
        from admin_reads import config_projection
        for identifier,actual in (("other","mismatch"),("api_key","api_key"),("bad/path","bad/path"),("","")):
            with self.subTest(identifier=identifier):
                with self.assertRaisesRegex(BridgeError,"CONFIG_ID_UNVERIFIED"):
                    config_projection("automation_config",identifier,{"id":actual})


class NegotiatedCatalogRevisionTests(unittest.TestCase):
    def test_registry_revisions_are_stable_and_detect_same_count_changes(self):
        for dataset,key in PRIMARY.items():
            if dataset in ("apps","integrations"):continue
            with self.subTest(dataset=dataset):
                rows=[{key:"demo.two","name":"Two"},{key:"demo.one","name":"One"}]
                ws=Mock(return_value=rows)
                args={"dataset":dataset,"limit":1,"include_catalog_sha256":True}
                legacy=admin_read(SETTINGS,{"dataset":dataset,"limit":1},ws)
                self.assertNotIn("catalog_sha256",legacy)
                first=admin_read(SETTINGS,args,ws)
                self.assertEqual(first["items"][0][key],"demo.one")
                self.assertRegex(first["catalog_sha256"],r"^[a-f0-9]{64}$")
                ws.return_value=list(reversed(rows))
                second=admin_read(SETTINGS,{**args,"offset":1,"catalog_sha256":first["catalog_sha256"]},ws)
                self.assertEqual(second["items"][0][key],"demo.two")
                self.assertEqual(second["catalog_sha256"],first["catalog_sha256"])
                ws.return_value=[{key:"demo.three","name":"Three"},rows[1]]
                with self.assertRaisesRegex(BridgeError,"CATALOG_CHANGED"):
                    admin_read(SETTINGS,{**args,"catalog_sha256":first["catalog_sha256"]},ws)
                ws.return_value=[rows[0],rows[0]]
                with self.assertRaisesRegex(BridgeError,"INVALID_UPSTREAM_RESPONSE"):
                    admin_read(SETTINGS,args,ws)
    def test_negotiation_arguments_fail_before_upstream(self):
        ws=Mock()
        for args in ({"dataset":"devices","catalog_sha256":"bad"},
                     {"dataset":"devices","include_catalog_sha256":"true"},
                     {"dataset":"devices","registry_id":"demo","include_catalog_sha256":True},
                     {"dataset":"devices","registry_id":"demo","catalog_sha256":"a"*64},
                     {"dataset":"energy","include_catalog_sha256":True}):
            with self.assertRaisesRegex(BridgeError,"INVALID_ARGUMENTS"):
                admin_read(SETTINGS,args,ws)
        ws.assert_not_called()
        with self.assertRaisesRegex(BridgeError,"OPERATION_NOT_ALLOWED"):
            admin_read({**SETTINGS,"read_scope":"selected"},{"dataset":"devices","include_catalog_sha256":True},ws)
        ws.assert_not_called()
    def test_helpers_search_and_store_revisions(self):
        rows=[{"entity_id":"input_number.two","platform":"input_number","name":"Demo Two"},
              {"entity_id":"input_number.one","platform":"input_number","name":"Demo One"}]
        ws=Mock(return_value=rows)
        for args in ({"dataset":"helpers"},{"dataset":"registry_search","query":"demo","search_type":"entity"}):
            args={**args,"include_catalog_sha256":True,"limit":1}
            first=admin_read(SETTINGS,args,ws)
            self.assertEqual(first["total"],2)
            self.assertRegex(first["catalog_sha256"],r"^[a-f0-9]{64}$")
            ws.return_value=list(reversed(rows))
            self.assertEqual(admin_read(SETTINGS,{**args,"catalog_sha256":first["catalog_sha256"]},ws)["catalog_sha256"],first["catalog_sha256"])
        ws.return_value=[{"id":"demo","name":"Demo","min":0,"max":10,"step":1}]
        args={"dataset":"helper_configs","helper_type":"input_number","include_catalog_sha256":True}
        first=admin_read(SETTINGS,args,ws)
        ws.return_value=[{"id":"demo","name":"Demo","min":0,"max":20,"step":1}]
        with self.assertRaisesRegex(BridgeError,"CATALOG_CHANGED"):
            admin_read(SETTINGS,{**args,"catalog_sha256":first["catalog_sha256"]},ws)
        for dataset,method,row in (
            ("app_store","app_store_catalog",{"slug":"fixture"}),
            ("marketplace_repositories","marketplace_catalog",{"id":"1"})):
            metadata={"metadata_only_rows":[]} if dataset=="marketplace_repositories" else {}
            with patch("system_operations."+method,return_value=([row],{"source_total":2,"omitted":{"protected":1},**metadata})) as mocked:
                args={"dataset":dataset,"include_catalog_sha256":True}
                first=admin_read(SETTINGS,args,ws)
                mocked.return_value=([row],{"source_total":2,"omitted":{"unsupported_metadata":1},**metadata})
                with self.assertRaisesRegex(BridgeError,"CATALOG_CHANGED"):
                    admin_read(SETTINGS,{**args,"catalog_sha256":first["catalog_sha256"]},ws)
                if dataset=="marketplace_repositories":
                    self.assertEqual(first["metadata_only"]["items"],[])
                    mocked.return_value=([row],{"source_total":2,"omitted":{"unsupported_metadata":1},"metadata_only_rows":[]})
                    base=admin_read(SETTINGS,args,ws)
                    mocked.return_value=([row],{"source_total":2,"omitted":{"unsupported_metadata":1},"metadata_only_rows":[{"id":"2","full_name":"demo/repo","domain":None,"metadata_status":"domain_unresolved","action_eligible":False}]})
                    with self.assertRaisesRegex(BridgeError,"CATALOG_CHANGED"):
                        admin_read(SETTINGS,{**args,"catalog_sha256":base["catalog_sha256"]},ws)


class DashboardProjectionCoverageTests(unittest.TestCase):
    def test_partial_coverage_is_diagnostic_and_does_not_change_projection(self):
        import copy
        from admin_reads import dashboard_projection
        raw={"views":[{"cards":[{"type":"conditional","conditions":[{"entity":"sensor.demo","state":"on"}],
              "card":{"type":"custom:future-card","title":"{{ demo }}","display_options":{"font_size":12,"opaque":"synthetic-private"},
                      "unknown":"synthetic-private","tap_action":{"action":"none"}}}]}]}
        original=copy.deepcopy(raw)
        result=admin_read(SETTINGS,{"dataset":"dashboard_config","dashboard":"dashboard-demo"},Mock(return_value=raw))
        self.assertEqual(raw,original)
        self.assertEqual(result["result"],dashboard_projection(raw))
        coverage=result["projection_coverage"]
        self.assertEqual(coverage,{"scope":"dashboard_filter_pass","omitted_fields":2,
            "filtered_markers":1,"partial_visual_fields":1,"custom_card_nodes":1,
            "configuration_complete":False,"frontend_load_verified":False,"custom_schema_verified":False})
        self.assertNotIn("synthetic-private",json.dumps(result))
        self.assertEqual(result["result"]["views"][0]["cards"][0]["card"]["display_options"],{"font_size":12})
    def test_omitted_tree_is_not_counted_as_traversed_card(self):
        raw={"views":[],"unrecognized":{"type":"custom:future-card","title":"{{ demo }}"}}
        result=admin_read(SETTINGS,{"dataset":"dashboard_config"},Mock(return_value=raw))
        c=result["projection_coverage"]
        self.assertEqual(c["omitted_fields"],1)
        self.assertEqual(c["custom_card_nodes"],0)
        self.assertEqual(c["filtered_markers"],0)
        self.assertFalse(c["configuration_complete"])


class DashboardCandidateDiscoveryTests(unittest.TestCase):
    def test_existing_fields_only_and_preserved_raw(self):
        import copy
        from dashboard_patch import patch_candidates
        raw={"views":[{"cards":[{"type":"conditional","conditions":[{"entity":"sensor.demo","state":"on"}],
            "card":{"type":"custom:future-card","title":"Demo","show_label":True,
                    "display_options":{"font_size":12,"opaque":"synthetic-private"},
                    "unknown":"synthetic-private"}}]}]}
        original=copy.deepcopy(raw)
        result=admin_read(SETTINGS,{"dataset":"dashboard_config","dashboard":"dashboard-demo"},Mock(return_value=raw))
        candidates=result["patch_candidates"]
        self.assertEqual(raw,original)
        self.assertEqual(candidates,patch_candidates(raw))
        base=["views",0,"cards",0,"card"]
        self.assertIn({"path":base+["title"],"kind":"typed_field"},candidates["items"])
        self.assertIn({"path":base+["show_label"],"kind":"visual_field"},candidates["items"])
        self.assertIn({"path":base+["display_options","font_size"],"kind":"visual_leaf"},candidates["items"])
        self.assertFalse(any("opaque" in x["path"] or "unknown" in x["path"] for x in candidates["items"]))
        self.assertTrue(all(set(x)=={"path","kind"} for x in candidates["items"]))
    def test_candidate_limit(self):
        from dashboard_patch import patch_candidates
        raw={"views":[{"cards":[{"type":"tile","title":"Demo"} for _ in range(50)]}]}
        result=patch_candidates(raw)
        self.assertEqual(len(result["items"]),40)
        self.assertTrue(result["truncated"])


class AdditionalDashboardPresentationMapsTests(unittest.TestCase):
    def test_existing_maps_partial_projection_and_exact_inverse(self):
        import copy
        from dashboard_patch import digest,prior_and_desired
        from visual_data import dashboard_visual_leaf_path,visual_leaf_path,visual_yaml_path
        for root in ("axis_options","legend_options","border_options","spacing_options","alignment_options","margin_options","padding_options","color_options"):
            with self.subTest(root=root):
                raw={"views":[{"cards":[{"type":"custom:future-card",root:{"width":12,"opaque":"synthetic-private"}}]}]}
                path=["views",0,"cards",0,root,"width"]
                self.assertTrue(dashboard_visual_leaf_path([root,"width"]))
                self.assertFalse(visual_leaf_path([root,"width"]))
                self.assertIsNone(visual_yaml_path(path))
                r=admin_read(SETTINGS,{"dataset":"dashboard_config","dashboard":"dashboard-demo"},Mock(return_value=raw))
                self.assertEqual(r["result"]["views"][0]["cards"][0][root],{"width":12})
                self.assertIn({"path":path,"kind":"visual_leaf"},r["patch_candidates"]["items"])
                op={"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps({"expected_sha256":digest(raw),"edits":[{"path":path,"value":15}]})}
                prior,wanted=prior_and_desired(op,raw)
                expected=copy.deepcopy(raw)
                expected["views"][0]["cards"][0][root]["width"]=15
                self.assertEqual(wanted,expected)
                inverse={"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps({"expected_sha256":digest(wanted),"result_sha256":prior["sha256"],"edits":[{"path":path,"value":prior["values"][0]["value"]}]})}
                self.assertEqual(prior_and_desired(inverse,wanted)[1],raw)


class NativePatchDiagnosticAndGridLeafTests(unittest.TestCase):
    def test_blueprint_and_existing_native_patch_diagnostics(self):
        from admin_reads import config_projection
        raw={"id":"123","alias":"Demo","use_blueprint":{"path":"demo/demo.yaml","input":{"opaque":"synthetic-private"}}}
        result=config_projection("automation_config","123",raw)
        self.assertEqual(result["patch_diagnostic"],{"scope":"native_patch_eligibility","reason":"blueprint_reference","authorization_checked":False})
        self.assertNotIn("configuration_sha256",result)
        self.assertNotIn("synthetic-private",json.dumps(result))
        valid={"id":"123","alias":"Demo","triggers":[{"trigger":"time","at":"08:00"}],"actions":[{"delay":2}]}
        result=config_projection("automation_config","123",valid)
        self.assertEqual(result["patch_diagnostic"]["reason"],"eligible_existing_fields")
        self.assertIn("configuration_sha256",result)
        result=config_projection("automation_config","123",{"id":"123","triggers":[{"trigger":"event","event_type":"fixture"}],"actions":[{"variables":{"opaque":"fixture"}}]})
        self.assertEqual(result["patch_diagnostic"]["reason"],"no_eligible_fields")
        result=config_projection("automation_config","123",{"id":"123","alias":"Demo"})
        self.assertEqual(result["patch_diagnostic"]["reason"],"configuration_unsupported")
        self.assertNotIn("configuration_sha256",result)
    def test_sections_grid_leaves_preserve_opaque_card_data(self):
        import copy
        from dashboard_patch import digest,prior_and_desired,patch_candidates
        raw={"views":[{"type":"sections","sections":[{"type":"grid","cards":[{"type":"custom:future-card","grid_options":{"columns":4,"rows":3,"opaque":"synthetic-private"},"unknown":"synthetic-private"}]}]}]}
        original=copy.deepcopy(raw)
        path=["views",0,"sections",0,"cards",0,"grid_options","columns"]
        op=lambda data,value,result=None:{"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps({"expected_sha256":digest(data),"edits":[{"path":path,"value":value}],**({"result_sha256":result} if result is not None else {})})}
        self.assertIn({"path":path,"kind":"grid_leaf"},patch_candidates(raw)["items"])
        prior,wanted=prior_and_desired(op(raw,8),raw)
        expected=copy.deepcopy(raw)
        expected["views"][0]["sections"][0]["cards"][0]["grid_options"]["columns"]=8
        self.assertEqual(wanted,expected)
        self.assertEqual(raw,original)
        self.assertEqual(prior_and_desired(op(wanted,4,prior["sha256"]),wanted)[1],raw)
        self.assertEqual(prior_and_desired(op(raw,"full"),raw)[1]["views"][0]["sections"][0]["cards"][0]["grid_options"]["columns"],"full")
        for value in (0,13,1.5,True,"auto"):
            with self.assertRaises(BridgeError):prior_and_desired(op(raw,value),raw)
        for view_type,section_type in (("masonry","grid"),("sections","other")):
            invalid=copy.deepcopy(raw)
            invalid["views"][0]["type"]=view_type
            invalid["views"][0]["sections"][0]["type"]=section_type
            with self.assertRaises(BridgeError):prior_and_desired(op(invalid,8),invalid)
            self.assertNotIn({"path":path,"kind":"grid_leaf"},patch_candidates(invalid)["items"])
        missing=copy.deepcopy(raw)
        del missing["views"][0]["sections"][0]["cards"][0]["grid_options"]["columns"]
        with self.assertRaises(BridgeError):prior_and_desired(op(missing,8),missing)


class SectionLayoutAndSelectorMetadataTests(unittest.TestCase):
    def test_existing_section_layout_pair_is_reversible_and_preserves_cards(self):
        import copy
        from dashboard_patch import digest,prior_and_desired,patch_candidates
        raw={"views":[{"type":"sections","max_columns":4,"sections":[{"type":"grid","column_span":3,"cards":[{"type":"custom:future-card","opaque":"synthetic-private"}]},{"type":"grid","column_span":2,"cards":[]}]}]}
        original=copy.deepcopy(raw)
        p=["views",0,"max_columns"]
        q=["views",0,"sections",0,"column_span"]
        def op(data,edits,result=None):
            return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps({"expected_sha256":digest(data),"edits":edits,**({"result_sha256":result} if result is not None else {})})}
        edits=[{"path":p,"value":2},{"path":q,"value":2}]
        for path in (p,q):
            self.assertIn({"path":path,"kind":"section_layout"},patch_candidates(raw)["items"])
        prior,wanted=prior_and_desired(op(raw,edits),raw)
        expected=copy.deepcopy(raw)
        expected["views"][0]["max_columns"]=2
        expected["views"][0]["sections"][0]["column_span"]=2
        self.assertEqual(wanted,expected)
        self.assertEqual(raw,original)
        inverse=[{"path":row["path"],"value":row["value"]} for row in prior["values"]]
        self.assertEqual(prior_and_desired(op(wanted,inverse,prior["sha256"]),wanted)[1],raw)
        with self.assertRaises(BridgeError):prior_and_desired(op(raw,[edits[0]]),raw)
        missing=copy.deepcopy(raw)
        del missing["views"][0]["max_columns"]
        with self.assertRaises(BridgeError):prior_and_desired(op(missing,edits),missing)
        for value in (0,9,True,1.5,"2"):
            with self.assertRaises(BridgeError):prior_and_desired(op(raw,[{"path":p,"value":value}]),raw)
    def test_native_selector_ui_shapes_only_and_revision_drift(self):
        fields={"amount":{"selector":{"number":{"mode":"slider","min":0,"max":100}}},"choice":{"selector":{"select":{"mode":"dropdown","options":["synthetic-private"]}}},"note":{"selector":{"text":{"multiline":True,"multiple":False,"type":"password","prefix":"synthetic-private"}}},"length":{"selector":{"duration":{"mode":"signed","enable_day":True,"enable_second":False,"enable_millisecond":True}}}}
        rows=[{"domain":"fixture","services":{"adjust":{"fields":fields}}}]
        args={"dataset":"action_search","query":"fixture.adjust"}
        result=admin_read(SETTINGS,args,read=lambda _:rows)
        got={f["key"]:f["selector_constraints"] for f in result["items"][0]["fields"]}
        self.assertEqual(got,{"amount":{"mode":"slider","min":0,"max":100},"choice":{"mode":"dropdown"},"note":{"multiline":True,"multiple":False},"length":{"mode":"signed","enable_day":True,"enable_second":False,"enable_millisecond":True}})
        self.assertNotIn("synthetic-private",json.dumps(result))
        self.assertNotIn("password",json.dumps(result))
        fields["amount"]["selector"]["number"]["mode"]="box"
        with self.assertRaisesRegex(BridgeError,"CATALOG_CHANGED"):
            admin_read(SETTINGS,{**args,"catalog_sha256":result["catalog_sha256"]},read=lambda _:rows)
        fields["amount"]["selector"]["number"]["mode"]="unknown"
        changed=admin_read(SETTINGS,args,read=lambda _:rows)
        item=next(f for f in changed["items"][0]["fields"] if f["key"]=="amount")
        self.assertEqual(item,{"key":"amount","required":False,"selector_status":"unverified"})


class NativeSelectorTargetSummaryTests(unittest.TestCase):
    def test_partial_entity_filters_and_target_hash(self):
        from admin_reads import action_schema
        raw={"fields":{"entity":{"selector":{"entity":{"multiple":True,"filter":[{"domain":["sensor","number"],"device_class":"temperature"},{"integration":"demo","manufacturer":"synthetic-private"}]}}}},"target":{"entity":{"domain":"light","supported_features":[1]},"device":{"manufacturer":"synthetic-private"}}}
        schema=action_schema(raw)
        field=schema["fields"][0]
        self.assertEqual(field["selector_constraints"],{"multiple":True,"filter_summary":{"form":"filter","groups":[{"domain":["sensor","number"],"device_class":["temperature"]},{"integration":"demo"}],"complete":False}})
        self.assertEqual(schema["target_summary"],{"entity_filter_status":"projected","other_constraints_present":True,"native_schema_complete":False,"entity_filter_summary":{"form":"filter","groups":[{"domain":["light"]}],"complete":False}})
        self.assertNotIn("synthetic-private",json.dumps(schema))
        raw["target"]["entity"]["domain"]="sensor"
        self.assertNotEqual(action_schema(raw)["native_schema_sha256"],schema["native_schema_sha256"])
    def test_filter_bounds_legacy_and_invalid_target(self):
        from admin_reads import action_selector,action_schema
        self.assertEqual(action_selector({"selector":{"entity":{"domain":"sensor"}}})["selector_constraints"]["filter_summary"],{"form":"legacy","groups":[{"domain":["sensor"]}],"complete":True})
        self.assertEqual(action_selector({"selector":{"entity":{"multiple":False}}})["selector_constraints"],{"multiple":False})
        for config in ({"filter":[]},{"filter":[{}]*9},{"filter":{"domain":["sensor","sensor"]}},{"filter":{"domain":"sensor\n"}},{"filter":{"integration":"api_key"}},{"filter":{"domain":"sensor"},"domain":"light"}):
            self.assertEqual(action_selector({"selector":{"entity":config}}),{"selector_status":"unverified"})
        self.assertEqual(action_schema({"target":{"entity":None}})["target_summary"],{"entity_filter_status":"unverified","other_constraints_present":False,"native_schema_complete":False})
        self.assertNotIn("target_summary",action_schema({}))
    def test_action_catalog_revision_changes_for_projected_target_filters(self):
        rows=[{"domain":"fixture","services":{"adjust":{"fields":{},"target":{"entity":{"domain":"light"}}}}}]
        args={"dataset":"action_search","query":"fixture.adjust"}
        one=admin_read(SETTINGS,args,read=lambda _:rows)
        rows[0]["services"]["adjust"]["target"]["entity"]["domain"]="sensor"
        with self.assertRaisesRegex(BridgeError,"CATALOG_CHANGED"):
            admin_read(SETTINGS,{**args,"catalog_sha256":one["catalog_sha256"]},read=lambda _:rows)
