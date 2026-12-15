import sys
import json
import unittest
from pathlib import Path
from datetime import datetime,timezone
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from core_reads import core_read,recorder_request
from mcp_server import definitions,dispatch,validate_settings

NOW=datetime(2026,1,3,tzinfo=timezone.utc)
START="2026-01-01T00:00:00Z";END="2026-01-02T00:00:00Z"
ENTITY="sensor.demo"
SETTINGS={"extended_read":True,"read_scope":"all","entities":frozenset({ENTITY}),"extended_entities":frozenset({ENTITY})}
HISTORY={"dataset":"history","entity_id":ENTITY,"start_time":START,"end_time":END}
STATS={"dataset":"statistics","statistic_ids":[ENTITY],"period":"hour","start_time":START,"end_time":END}

class CoreReads(unittest.TestCase):
    def test_history_projection_scope_and_pagination(self):
        row={"entity_id":ENTITY,"state":"21.5","last_changed":START,"attributes":{"unit_of_measurement":"°C","password":"synthetic-secret","arbitrary":"diagnostic detail"}}
        reader=Mock(return_value=[[row,{**row,"state":"22"}]])
        result=core_read(SETTINGS,{**HISTORY,"limit":1},reader,NOW)
        self.assertEqual(result["total"],2)
        self.assertEqual(result["next_offset"],1)
        self.assertEqual(result["items"][0]["attributes"],{"unit_of_measurement":"°C","arbitrary":"diagnostic detail"})
        self.assertEqual(result["items"][0]["attribute_scope"],"diagnostic_filtered")
        self.assertEqual(result["items"][0]["attributes_redacted"],1)
        selected=core_read({**SETTINGS,"read_scope":"selected"},{**HISTORY,"limit":1},reader,NOW)
        self.assertEqual(selected["items"][0]["attributes"],{"unit_of_measurement":"°C"})
        self.assertEqual(selected["items"][0]["attribute_scope"],"standard_filtered")
        self.assertNotIn("synthetic-secret",json.dumps(result))
        self.assertIn("filter_entity_id=sensor.demo",reader.call_args.args[0])
        self.assertEqual(core_read(SETTINGS,{**HISTORY,"offset":1,"limit":1},reader,NOW)["items"][0]["state"],"22")
        for args in [{**HISTORY,"entity_id":"sensor.other"},{**HISTORY,"end_time":"2026-01-03T00:00:00Z"},{**HISTORY,"start_time":"2026-01-01T00:00:00"},{**HISTORY,"path":"services"}]:
            with self.assertRaises(BridgeError):core_read({**SETTINGS,"read_scope":"selected"},args,reader,NOW)
        with self.assertRaisesRegex(BridgeError,"INVALID_HISTORY_RESPONSE"):
            core_read(SETTINGS,HISTORY,lambda _:[[{"entity_id":"sensor.other","state":"10"}]],NOW)
    def test_system_metadata_projects_only_known_fields(self):
        config={"version":"2026.1.0","state":"RUNNING","time_zone":"Europe/Bucharest","components":["sensor","recorder"],"latitude":45,"access_token":"synthetic"}
        v=core_read(SETTINGS,{"dataset":"core"},lambda _:config)
        self.assertEqual(v["result"]["version"],"2026.1.0")
        self.assertNotIn("latitude",v["result"])
        self.assertNotIn("access_token",v["result"])
        v=core_read(SETTINGS,{"dataset":"services"},lambda _:[{"domain":"light","services":{"turn_on":{"fields":{"token":"synthetic"}}}}])
        self.assertEqual(v["items"],[{"domain":"light","services":[{"id":"turn_on"}]}])
        for dataset in ("core","services"):
            with self.assertRaisesRegex(BridgeError,"OPERATION_NOT_ALLOWED"):
                core_read({**SETTINGS,"read_scope":"selected"},{"dataset":dataset},lambda _:self.fail("network"))
    def test_service_catalog_refuses_duplicate_domain_even_outside_requested_page(self):
        rows=[{"domain":"demo_"+str(i),"services":{"inspect":{}}} for i in range(151)]
        page=core_read(SETTINGS,{"dataset":"services","offset":100,"limit":1},lambda _:rows)
        self.assertEqual(page["total"],151)
        self.assertEqual(page["items"],[{"domain":"demo_100","services":[{"id":"inspect"}]}])
        for offset in (0,100,151):
            with self.assertRaisesRegex(BridgeError,"INVALID_UPSTREAM_RESPONSE"):
                core_read(SETTINGS,{"dataset":"services","offset":offset,"limit":1},lambda _:[*rows,rows[-1]])

    def test_statistics_filtering_and_scope(self):
        row={"start":1767225600000,"end":1767229200000,"mean":20.5,"sum":None,"extra":"synthetic"}
        ws=Mock(return_value={ENTITY:[row]})
        result=core_read(SETTINGS,STATS,now=NOW,ws=ws)
        self.assertEqual(result["series"][ENTITY][0]["mean"],20.5)
        self.assertNotIn("extra",result["series"][ENTITY][0])
        self.assertEqual(ws.call_args.args[0]["statistic_ids"],[ENTITY])
        for args in [{**STATS,"statistic_ids":["sensor.other"]},{**STATS,"statistic_ids":["sensor.api_key"]},{**STATS,"period":"invalid"},{**STATS,"statistic_ids":[ENTITY,ENTITY]},{**STATS,"type":"call_service"}]:
            with self.assertRaises(BridgeError):core_read({**SETTINGS,"read_scope":"selected"},args,now=NOW,ws=ws)
        with self.assertRaisesRegex(BridgeError,"INVALID_UPSTREAM_RESPONSE"):
            core_read(SETTINGS,STATS,now=NOW,ws=lambda _:{ENTITY:[{**row,"end":row["start"]}]})
        self.assertEqual(ws.call_count,1)
    def test_fixed_websocket_handshake(self):
        ws=Mock()
        ws.recv.side_effect=[json.dumps(x) for x in [{"type":"auth_required"},{"type":"auth_ok"},{"id":1,"type":"result","success":True,"result":{ENTITY:[]}}]]
        conn=Mock();conn.return_value.__enter__=Mock(return_value=ws);conn.return_value.__exit__=Mock(return_value=False)
        self.assertEqual(recorder_request({"statistic_ids":[ENTITY]},token="synthetic",connect=conn),{ENTITY:[]})
        self.assertEqual(conn.call_args.args[0],"ws://supervisor/core/websocket")
        self.assertIsNone(conn.call_args.kwargs["proxy"])
        self.assertEqual(json.loads(ws.send.call_args_list[0].args[0]),{"type":"auth","access_token":"synthetic"})
        self.assertEqual(json.loads(ws.send.call_args_list[1].args[0])["type"],"recorder/statistics_during_period")
    def test_mcp_catalog_and_dispatch_are_scope_bound(self):
        raw={"remote_enabled":True,"remote_provider":"tailscale","remote_host":"demo.example.ts.net","remote_token":"a"*64,"remote_entities":[],"remote_extended_read":True,"remote_read_scope":"all"}
        settings=validate_settings(raw)
        self.assertTrue(settings["enabled"])
        self.assertIn("bridge_read_core",[x["name"] for x in definitions(settings)])
        msg={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"bridge_read_core","arguments":{"dataset":"core"}}}
        with patch("mcp_server.core_read",return_value={"dataset":"core","result":{}}) as read:
            self.assertFalse(dispatch(msg,settings)["result"]["isError"])
            self.assertIn("error",dispatch(msg,{**settings,"core_reads":False}))
            read.assert_called_once()

if __name__=="__main__":unittest.main()

class HealthEventsTests(unittest.TestCase):
    def fixture(self,events):
        ws=Mock()
        ws.recv.side_effect=[json.dumps(x) for x in [{"type":"auth_required"},{"type":"auth_ok"},{"id":1,"type":"result","success":True}]+[{"id":1,"type":"event","event":e} for e in events]]
        conn=Mock();conn.return_value.__enter__=Mock(return_value=ws);conn.return_value.__exit__=Mock(return_value=False)
        return conn,ws
    def test_consumes_subscription_and_only_projects_safe_facts(self):
        from core_reads import local_ws
        initial={"type":"initial","data":{"homeassistant":{"info":{"version":"core-2026.12.0","docker":True,"user":"private-value","config_dir":"/private/path"}},"cloud":{"manage_url":"https://private.example","info":{"remote_server":{"type":"pending"},"other":"private-value"}}}}
        update={"type":"update","domain":"cloud","key":"remote_server","success":False,"error":{"type":"failed","error":"private-value"}}
        conn,ws=self.fixture([initial,update,{"type":"finish"}])
        result=local_ws("system_health/info",{},token="synthetic",connect=conn)
        self.assertEqual(result,{"domains":[{"domain":"cloud","available":1,"failed":1},{"domain":"homeassistant","available":4,"failed":0}],"core":{"version":"core-2026.12.0","docker":True},"completed":True})
        self.assertNotIn("private",json.dumps(result))
        self.assertEqual(json.loads(ws.send.call_args_list[1].args[0]),{"id":1,"type":"system_health/info"})
    def test_no_partial_success_on_finish_with_pending(self):
        from core_reads import local_ws
        conn,ws=self.fixture([{"type":"initial","data":{"cloud":{"info":{"server":{"type":"pending"}}}}},{"type":"finish"}])
        with self.assertRaisesRegex(BridgeError,"HEALTH_UNVERIFIED"):
            local_ws("system_health/info",{},token="synthetic",connect=conn)
        with self.assertRaises(BridgeError):local_ws("system_health/info",{"url":"https://other.example"},token="synthetic",connect=conn)

class SafeProtocolErrors(unittest.TestCase):
    def test_error_allowlist(self):
        from core_reads import local_ws
        for code,expected in [("unauthorized","PERMISSION_DENIED"),("not_found","NOT_FOUND"),("unknown_command","ADMIN_READ_UNAVAILABLE"),("synthetic-secret","ADMIN_READ_FAILED")]:
            ws=Mock()
            ws.recv.side_effect=[json.dumps(x) for x in [{"type":"auth_required"},{"type":"auth_ok"},{"id":1,"type":"result","success":False,"error":{"code":code,"message":"synthetic-secret"}}]]
            conn=Mock();conn.return_value.__enter__=Mock(return_value=ws);conn.return_value.__exit__=Mock(return_value=False)
            with self.assertRaisesRegex(BridgeError,"^"+expected+"$"):
                local_ws("energy/get_prefs",{},token="synthetic",connect=conn)
