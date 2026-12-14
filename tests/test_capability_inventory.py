import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from bridge_actions import Plans, RULES
from capability_inventory import GROUPS, capability_inventory
from mcp_server import definitions
import config_editor
import managed_files
from core_reads import DATASETS as CORE
from admin_reads import DATASETS as ADMIN

class CapabilityInventoryTests(unittest.TestCase):
    def test_actual_registered_schemas(self):
        rw={"extended_read":True,"core_reads":True,"read_scope":"all","writes_enabled":True,
            "write_scope":"approved","config_writes":True,"managed_files":True,"system_writes":False}
        plans=Plans()
        plans.system_journal=object()
        with patch("mcp_server.PLANS",plans):
            value=capability_inventory(definitions(rw))
            read=capability_inventory(definitions({**rw,"writes_enabled":False}))
        self.assertEqual(value["schema_version"],2)
        self.assertEqual(set(value["groups"]),set(GROUPS))
        self.assertEqual(set(value["groups"]["core_datasets"]),set(CORE))
        self.assertEqual(set(value["groups"]["admin_datasets"]),set(ADMIN))
        self.assertEqual(set(value["groups"]["services"]),set(RULES))
        self.assertEqual(set(value["groups"]["configuration_domains"]),set(config_editor.DOMAINS))
        self.assertEqual(set(value["groups"]["readable_configuration_domains"]),set(config_editor.DOMAINS))
        self.assertEqual(set(read["groups"]["readable_configuration_domains"]),set(config_editor.read_domains({**rw,"writes_enabled":False})))
        self.assertNotIn("supervisor_app_options",read["groups"]["readable_configuration_domains"])
        self.assertEqual(set(value["groups"]["configuration_operations"]),{"create","update","delete"})
        self.assertEqual(set(value["groups"]["managed_file_actions"]),set(managed_files.ACTIONS))
        for group in ("services","configuration_domains","configuration_operations","managed_file_actions"):
            self.assertEqual(read["groups"][group],[])
        self.assertEqual(set(read["groups"]["admin_datasets"]),set(ADMIN))

    def test_read_only_configuration_projection_does_not_advertise_write(self):
        tool={"name":"bridge_read_editable_config","inputSchema":{"properties":{"domain":{"enum":["script","dashboard"]}}}}
        result=capability_inventory([tool])
        self.assertEqual(result["groups"]["readable_configuration_domains"],["script","dashboard"])
        self.assertEqual(result["groups"]["configuration_domains"],[])
        self.assertEqual(result["groups"]["configuration_operations"],[])

    def test_duplicate_catalog_fails(self):
        with self.assertRaises(BridgeError):
            capability_inventory([{"name":"duplicate"},{"name":"duplicate"}])

if __name__=="__main__":
    unittest.main()
