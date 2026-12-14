import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ha_control_bridge"))
from bridge import BridgeError
from operation_registry import ACTIONS, OPERATIONS, REGISTRY_VERSION, capability_snapshot, validate_operation
import system_operations
import helper_operations

class RegistryTests(unittest.TestCase):
    def test_existing_actions(self):
        self.assertEqual(len(ACTIONS), 17)
        self.assertEqual(ACTIONS, system_operations.ACTIONS)
        self.assertEqual({a for a in ACTIONS if OPERATIONS[a]["required_access"] == "read_write"},
                         {"dashboard_patch", *helper_operations.ACTIONS})
        self.assertTrue(all(v["current_gate"] == "full_access" for v in OPERATIONS.values()))

    def test_adapter_and_unknown(self):
        self.assertEqual(system_operations.parse({"action":"backup_full"}), {"action":"backup_full"})
        for value in (None, {}, {"action":[]}, {"action":"future_action"}, {"action":"backup_full","target":"extra"}):
            with self.assertRaises(BridgeError):
                system_operations.parse(value)
        with self.assertRaises(BridgeError):
            validate_operation({"action":"backup_full"}, lambda _: {"action":"restart_core"})
        with self.assertRaises(BridgeError):
            validate_operation({"action":"install_update"}, lambda _: {"action":"install_update","target":"update.x","version":"1","backup":1})

    def test_discovery_is_not_authorization(self):
        self.assertEqual(capability_snapshot([]), {"schema_version":REGISTRY_VERSION,"available_actions":[]})
        self.assertEqual(capability_snapshot(["unknown","helper_create"]), {"schema_version":1,"available_actions":["helper_create"]})
        self.assertFalse(system_operations.enabled({"writes_enabled":True}))

    def test_metadata_immutable(self):
        with self.assertRaises(TypeError):
            OPERATIONS["backup_full"]["risk"] = "low"

if __name__ == "__main__":
    unittest.main()
