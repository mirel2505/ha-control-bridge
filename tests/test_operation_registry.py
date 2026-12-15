import sys
import unittest
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ha_control_bridge"))
from bridge import BridgeError
from operation_registry import ACTIONS, CONFIG_ACTIONS, OPERATIONS, REGISTRY_VERSION, capability_snapshot, validate_operation
from bridge_actions import Plans
from mcp_server import definitions
import system_operations
import helper_operations

class RegistryTests(unittest.TestCase):
    def test_existing_actions(self):
        self.assertEqual(len(ACTIONS), 27)
        self.assertEqual(REGISTRY_VERSION,5)
        self.assertEqual(ACTIONS, system_operations.ACTIONS)
        self.assertEqual({a for a in ACTIONS if OPERATIONS[a]["required_access"] == "read_write"},
                         {"dashboard_patch", "native_config_patch", "registry_create", "group_create", "template_create", *helper_operations.ACTIONS})
        self.assertTrue(all(v["current_gate"] == v["required_access"] for v in OPERATIONS.values()))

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
        self.assertEqual(capability_snapshot(["unknown","helper_create"]), {"schema_version":REGISTRY_VERSION,"available_actions":["helper_create"]})
        self.assertFalse(system_operations.enabled({"writes_enabled":True}))

    def test_configuration_scope_is_not_system_scope(self):
        plans=Plans()
        plans.system_journal=object()
        rw={"extended_read":True,"core_reads":True,"read_scope":"all","writes_enabled":True,
            "write_scope":"approved","config_writes":True,"system_writes":False}
        self.assertTrue(plans.configuration_action_enabled(rw))
        self.assertFalse(plans.system_enabled(rw))
        for action in ACTIONS:
            self.assertEqual(plans.system_operation_enabled(rw,action), action in CONFIG_ACTIONS)
        self.assertFalse(plans.system_operation_enabled({**rw,"system_writes":True,"config_writes":False},"native_config_patch"))
        for settings in ({**rw,"writes_enabled":False},{**rw,"config_writes":False},
                         {**rw,"write_scope":"selected"},{**rw,"read_scope":"selected"}):
            self.assertFalse(plans.system_operation_enabled(settings,"helper_create"))
        with patch("mcp_server.PLANS",plans):
            tools={t["name"]:t for t in definitions(rw)}
        self.assertNotIn("bridge_prepare_system_action",tools)
        self.assertEqual(tools["bridge_prepare_config_action"]["inputSchema"]["properties"]["action"]["enum"],list(CONFIG_ACTIONS))
        with patch("system_operations.inspect") as inspect:
            with self.assertRaisesRegex(BridgeError,"OPERATION_NOT_ALLOWED"):
                plans.prepare_system(rw,{"action":"restart_core"},configuration=True)
            inspect.assert_not_called()
        with patch("system_operations.inspect",return_value={"count":0,"identity":"a"*64}):
            row=plans.prepare_system(rw,{"action":"helper_create","target":"input_boolean","configuration":'{"name":"Fixture"}'},configuration=True)
        self.assertEqual(row["stage"],"pending")
        with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):
            plans.execute(rw,row["id"])
        nonce=plans.local_pending()[0]["nonce"]
        plans.local_decision(row["id"],nonce,"approve")
        with patch("system_operations.dispatch") as dispatch:
            with self.assertRaisesRegex(BridgeError,"WRITE_DISABLED"):
                plans.execute({**rw,"config_writes":False},row["id"])
            dispatch.assert_not_called()

    def test_metadata_immutable(self):
        with self.assertRaises(TypeError):
            OPERATIONS["backup_full"]["risk"] = "low"

if __name__ == "__main__":
    unittest.main()
