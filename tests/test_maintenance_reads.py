import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from admin_reads import admin_read
from maintenance_reads import backups,updates,apps

class MaintenanceTests(unittest.TestCase):
    def test_backup_metadata_no_archive_claim(self):
        raw={"backups":[{"backup_id":"a","date":"2026-12-13T23:00:00+02:00","agents":{"private_agent":{"size":100}},"failed_agent_ids":[]},{"backup_id":"b","failed_agent_ids":["private_agent"]},{"backup_id":"c","name":"private_name"}],"agent_errors":{"private_agent":"private_error"},"next_automatic_backup":"2026-12-15T00:00:00Z"}
        ws=Mock(return_value=raw)
        result=admin_read({"extended_read":True,"read_scope":"all"},{"dataset":"maintenance_audit","category":"backups"},ws,Mock())["result"]
        self.assertEqual(result["counts"],{"reported_stored":1,"reported_destination_failure":1,"unverified_metadata":1})
        self.assertEqual(result["latest_reported_stored"],"2026-12-13T21:00:00+00:00")
        self.assertEqual(result["agent_error_count"],1)
        self.assertFalse(result["archive_verified"])
        self.assertFalse(result["restore_verified"])
        self.assertNotIn("private_",str(result))
        ws.assert_called_once_with("backup/info",{})
        with self.assertRaises(BridgeError):backups({"backups":[raw["backups"][0]]*2})
    def test_update_observation_counts(self):
        raw=[{"entity_id":"update.a","state":"on","attributes":{"in_progress":True}},{"entity_id":"update.b","state":"off","attributes":{"in_progress":False}},{"entity_id":"update.c","state":"unavailable","attributes":{"in_progress":True}},{"entity_id":"sensor.private","state":"private"}]
        out=updates(raw)
        self.assertEqual(out["counts"],{"available":1,"not_available":1,"unknown":0,"unavailable":1,"other":0})
        self.assertEqual(out["progress"],{"active":1,"inactive":1,"unverified":1})
        self.assertFalse(out["installation_verified"])
    def test_scope_and_arguments(self):
        ws=Mock()
        for settings,args in [({"extended_read":True,"read_scope":"selected"},{"dataset":"maintenance_audit","category":"backups"}),({"extended_read":True,"read_scope":"all"},{"dataset":"maintenance_audit","category":"backups","limit":1}),({"extended_read":True,"read_scope":"all"},{"dataset":"maintenance_audit","category":"invalid"})]:
            with self.assertRaises(BridgeError):admin_read(settings,args,ws,Mock())
        ws.assert_not_called()

    def test_installed_apps_metadata_uses_fixed_read_and_no_names(self):
        raw={"addons":[{"slug":"a","name":"private_app","state":"started","update_available":True,"system_managed":False},{"slug":"b","state":"startup","update_available":False,"system_managed":True},{"slug":"c","state":"error","update_available":1,"system_managed":0},{"slug":"d","state":"future"}]}
        ws=Mock(return_value=raw);read=Mock()
        out=admin_read({"extended_read":True,"read_scope":"all"},{"dataset":"maintenance_audit","category":"apps"},ws,read)["result"]
        self.assertEqual(out["counts"],{"started":1,"stopped":0,"transitioning":1,"error":1,"unverified":1})
        self.assertEqual(out["updates"],{"available":1,"not_available":1,"unverified":2})
        self.assertEqual(out["management"],{"system_managed":1,"user_managed":1,"unverified":2})
        self.assertIs(out["health_verified"],False);self.assertIs(out["operation_verified"],False)
        self.assertNotIn("private_app",str(out))
        ws.assert_called_once_with("supervisor/api",{"endpoint":"/addons","method":"get"})
        read.assert_not_called()
        self.assertEqual(apps({"result":"ok","data":raw}),apps(raw))
        for bad in ({"result":"error","data":raw},{"addons":[raw["addons"][0]]*2},{"addons":[{"slug":"../bad"}]},{"apps":[]},{"addons":None}):
            with self.assertRaises(BridgeError):apps(bad)
        self.assertEqual(apps({"addons":[]})["total"],0)

class RetentionPolicyTests(unittest.TestCase):
    def test_retention_projection_does_not_expose_agent_ids_or_password(self):
        from maintenance_reads import retention_config,maintenance_read
        raw={"config":{"retention":{"copies":7,"days":None},"automatic_backups_configured":True,"create_backup":{"agent_ids":["private_a","private_b","private_c","private_d"],"password":"secret_fixture"},"agents":{"private_a":{"retention":None},"private_b":{"retention":{"copies":3,"days":10}},"private_c":{"retention":{"copies":None,"days":None}}}}}
        expected={"total":4,"counts":{"inherits_global":1,"custom_limited":1,"custom_unlimited":1,"unverified":1},"global_retention":{"copies":7,"days":None},"automatic_backups_configured":True,"deletion_verified":False}
        self.assertEqual(retention_config(raw),expected)
        ws=Mock(return_value=raw)
        result=maintenance_read({"dataset":"maintenance_audit","category":"backup_retention"},ws,Mock())
        self.assertEqual(result["result"],{"category":"backup_retention",**expected})
        ws.assert_called_once_with("backup/config/info",{})
        self.assertNotIn("private_",str(result))
        self.assertNotIn("secret_fixture",str(result))
        for bad in (True,0,-1,1.5,"7",2147483648):
            raw["config"]["retention"]["copies"]=bad
            with self.assertRaises(BridgeError):retention_config(raw)
