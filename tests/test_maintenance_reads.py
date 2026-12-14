import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from admin_reads import admin_read
from maintenance_reads import backups,updates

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
