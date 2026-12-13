import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from core_reads import history_row
from admin_reads import admin_read

class ReadDiagnosticsTests(unittest.TestCase):
    def test_broad_history_preserves_nested_diagnostic_not_secret(self):
        row={"entity_id":"sensor.fixture","state":"1","last_changed":"2026-12-13T10:00:00Z","attributes":{"diagnostic":{"reason":"multiple_or_unknown_circuits","api_token":"synthetic"},"friendly_name":"Fixture"}}
        result=history_row(row,row["entity_id"],True)
        self.assertEqual(result["attributes"]["diagnostic"],{"reason":"multiple_or_unknown_circuits"})
        self.assertEqual(result["attributes_redacted"],1)
        self.assertNotIn("diagnostic",history_row(row,row["entity_id"])["attributes"])
    def test_energy_absence_not_permission_error(self):
        settings={"extended_read":True,"read_scope":"all"}
        self.assertEqual(admin_read(settings,{"dataset":"energy"},ws=Mock(side_effect=BridgeError("NOT_FOUND")))["configured"],False)
        with self.assertRaisesRegex(BridgeError,"PERMISSION_DENIED"):
            admin_read(settings,{"dataset":"energy"},ws=Mock(side_effect=BridgeError("PERMISSION_DENIED")))
