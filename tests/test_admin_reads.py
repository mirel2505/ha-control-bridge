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
        with self.assertRaises(BridgeError):admin_read(SETTINGS,{"dataset":"dashboard_config","dashboard":"../../test"},ws)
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
