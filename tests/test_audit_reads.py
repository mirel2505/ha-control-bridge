import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from admin_reads import admin_read

SETTINGS={"extended_read":True,"read_scope":"all"}
class AuditTests(unittest.TestCase):
    def call(self,args,ws=None,read=None,settings=SETTINGS):
        return admin_read(settings,args,ws or Mock(side_effect=AssertionError("unexpected WS")),read or Mock(side_effect=AssertionError("unexpected REST")))["result"]
    def test_state_health(self):
        data=[{"entity_id":"sensor.a","state":"unavailable"},{"entity_id":"sensor.b","state":"unknown"},{"entity_id":"sensor.c","state":"42"},{"entity_id":"sensor.api_key","state":"unavailable"},{"entity_id":"input_text.private","state":"unknown"}]
        out=self.call({"dataset":"health_audit","category":"states"},read=Mock(return_value=data))
        self.assertEqual(out["counts"],{"unavailable":1,"unknown":1})
        self.assertEqual(out["excluded"],2)
        self.assertEqual(out["scanned"],5)
        self.assertFalse(out["complete"])
        self.assertNotIn("api_key",str(out))
    def test_integration_health(self):
        ws=Mock(return_value=[{"entry_id":"demo1","domain":"mqtt","state":"setup_error"},{"entry_id":"demo2","domain":"mqtt","state":"not_loaded","disabled_by":"user"},{"entry_id":"demo3","domain":"mqtt","state":"not_loaded"}])
        out=self.call({"dataset":"health_audit","category":"integrations"},ws=ws)
        self.assertEqual(out["counts"],{"error":1,"not_loaded":1})
        self.assertEqual(len(out["findings"]),2)
        ws.assert_called_once_with("config_entries/get",{})
    def test_native_related(self):
        ws=Mock(return_value={"automation":["automation.demo"],"script":["script.demo","script.api_key"],"device":["private-device-id"]})
        out=self.call({"dataset":"entity_dependencies","entity_id":"sensor.demo"},ws=ws)
        self.assertEqual(out["total"],2)
        self.assertEqual(out["excluded"],1)
        self.assertFalse(out["complete"])
        self.assertNotIn("private-device-id",str(out))
        ws.assert_called_once_with("search/related",{"item_type":"entity","item_id":"sensor.demo","include_disabled_entities":True})
    def test_dashboard_literal_scan(self):
        ws=Mock(return_value={"views":[{"cards":[{"entity":"sensor.demo"},{"secondary":"{{ states('sensor.demo') }}"}]},{"entity":"sensor.demo_extra"}],"foo":{"sensor.demo":True}})
        out=self.call({"dataset":"dashboard_references","dashboard":"dashboard-home","entity_id":"sensor.demo"},ws=ws)
        self.assertEqual(out["total"],3)
        self.assertEqual(out["views"],[{"view_index":0,"matches":2}])
        self.assertEqual(out["other_matches"],1)
        self.assertFalse(out["complete"])
        self.assertNotIn("states(",str(out))
    def test_rejects_bad_scope_and_parameters(self):
        for args in ({"dataset":"health_audit","category":"bad"},{"dataset":"entity_dependencies","entity_id":"sensor.api_key"},{"dataset":"dashboard_references","entity_id":"sensor.demo","dashboard":"../test"},{"dataset":"entity_dependencies","entity_id":"sensor.demo","limit":1}):
            with self.assertRaises(BridgeError):self.call(args)
        with self.assertRaisesRegex(BridgeError,"OPERATION_NOT_ALLOWED"):
            self.call({"dataset":"health_audit","category":"states"},settings={"extended_read":True,"read_scope":"selected"})
    def test_duplicate_and_truncation(self):
        row={"entity_id":"sensor.a","state":"unknown"}
        with self.assertRaises(BridgeError):
            self.call({"dataset":"health_audit","category":"states"},read=Mock(return_value=[row,row]))
        data=[{"entity_id":f"sensor.demo_{i}","state":"unknown"} for i in range(101)]
        out=self.call({"dataset":"health_audit","category":"states"},read=Mock(return_value=data))
        self.assertEqual(out["counts"]["unknown"],101)
        self.assertEqual(len(out["findings"]),100)
        self.assertTrue(out["truncated"])

    def test_helper_delete_dependency_guard(self):
        from audit_reads import helper_delete_preflight
        registry=[{"platform":"input_number","unique_id":"fixture","entity_id":"input_number.renamed"}]
        def ws(cmd,args):
            if cmd=="config/entity_registry/list":return registry
            if cmd=="search/related":
                self.assertEqual(args["item_id"],"input_number.renamed")
                return {}
            if cmd=="lovelace/dashboards/list":return [{"mode":"storage","url_path":"dashboard-home"}]
            if cmd=="lovelace/config":return {"views":[{"cards":[{"entity":"input_number.renamed"}]}]}
            raise AssertionError(cmd)
        with self.assertRaisesRegex(BridgeError,"HELPER_DEPENDENCY_FOUND"):
            helper_delete_preflight("input_number.fixture",ws)
        with self.assertRaisesRegex(BridgeError,"DEPENDENCY_UNVERIFIED"):
            helper_delete_preflight("input_number.fixture",Mock(side_effect=BridgeError("ADMIN_READ_UNAVAILABLE")))
        with self.assertRaisesRegex(BridgeError,"DEPENDENCY_UNVERIFIED"):
            helper_delete_preflight("input_number.fixture",Mock(side_effect=[registry,{},[{"mode":"yaml","url_path":"dashboard-home"}]]))
        helper_delete_preflight("input_number.fixture",Mock(side_effect=[registry,{},[{"mode":"storage","url_path":"dashboard-home"}],{"views":[]}]))

        with self.assertRaisesRegex(BridgeError,"DEPENDENCY_UNVERIFIED"):
            helper_delete_preflight("input_number.fixture",Mock(return_value=[]))
