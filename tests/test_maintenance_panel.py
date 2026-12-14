import sys
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import bridge
from maintenance_panel import render_maintenance

class MaintenancePanelTests(unittest.TestCase):
    def test_idle_and_invalid_requests_do_not_read(self):
        reader=Mock()
        self.assertEqual(render_maintenance({},reader),"")
        for value in (["backups","updates"],["other"],[],["<script>"]):
            result=render_maintenance({"maintenance":value},reader)
            self.assertIn('role="alert"',result)
            self.assertNotIn("<script>",result)
        reader.assert_not_called()
    def test_updates_are_metadata_and_never_report_installation(self):
        reader=Mock(return_value={"dataset":"maintenance_audit","filtered":True,"scope":"native_maintenance_metadata","result":{"category":"updates","total":3,"counts":{"available":1,"not_available":1,"unknown":0,"unavailable":1,"other":0},"progress":{"active":1,"inactive":1,"unverified":1},"installation_verified":False}})
        result=render_maintenance({"maintenance":["updates"]},reader)
        reader.assert_called_once_with("updates")
        self.assertIn("Disponibile",result)
        self.assertIn("nu confirmă instalarea",result)
        self.assertIn("Actualizări · 3",result)
        reader.return_value["result"]["installation_verified"]=True
        self.assertIn('role="alert"',render_maintenance({"maintenance":["updates"]},reader))
    def test_upstream_errors_are_not_exposed(self):
        reader=Mock(side_effect=bridge.BridgeError("private diagnostic detail"))
        result=render_maintenance({"maintenance":["backups"]},reader)
        self.assertNotIn("private diagnostic detail",result)
        self.assertIn("neverificate",result)
    def test_maintenance_details_open_only_when_requested(self):
        with patch.object(bridge,"connection",return_value={"connected":False,"error":"test"}),patch("maintenance_panel.read_maintenance") as reader,patch.object(bridge,"render_setup",return_value=""),patch.object(bridge,"render_yaml_scope",return_value=""),patch.object(bridge,"render_pairing",return_value=""),patch.object(bridge,"render_permissions",return_value=""),patch.object(bridge,"render_write_plans",return_value=""),patch.object(bridge,"render_local_diagnostics",return_value=""),patch.object(bridge,"render_read_policy",return_value=""),patch.object(bridge,"render_local_history",return_value=""):
            page=bridge.render({},"fixture")
            self.assertIn('id="maintenance">',page)
            self.assertNotIn("{{MAINTENANCE",page)
            reader.assert_not_called()
            page=bridge.render({"maintenance":["invalid"]},"fixture")
            self.assertIn('id="maintenance" open>',page)
            reader.assert_not_called()

    def test_apps_maintenance_counts_and_unverified_health(self):
        raw={"dataset":"maintenance_audit","filtered":True,"scope":"native_maintenance_metadata","result":{"category":"apps","total":2,"counts":{"started":1,"stopped":0,"transitioning":0,"error":1,"unverified":0},"updates":{"available":1,"not_available":0,"unverified":1},"management":{"system_managed":0,"user_managed":1,"unverified":1},"health_verified":False,"operation_verified":False}}
        reader=Mock(return_value=raw)
        result=render_maintenance({"maintenance":["apps"]},reader)
        reader.assert_called_once_with("apps")
        self.assertIn("Aplicații · 2",result)
        self.assertIn("nu confirmă sănătatea",result)
        raw["result"]["operation_verified"]=True
        self.assertIn('role="alert"',render_maintenance({"maintenance":["apps"]},reader))
        raw["result"]["operation_verified"]=False
        raw["result"]["updates"]["available"]=2
        self.assertIn('role="alert"',render_maintenance({"maintenance":["apps"]},reader))

class RetentionPanelTests(unittest.TestCase):
    def test_policy_is_read_only_and_private(self):
        result={"category":"backup_retention","total":2,"counts":{"inherits_global":1,"custom_limited":0,"custom_unlimited":0,"unverified":1},"global_retention":{"copies":7,"days":None},"automatic_backups_configured":True,"deletion_verified":False}
        raw={"dataset":"maintenance_audit","filtered":True,"scope":"native_maintenance_metadata","result":result}
        reader=Mock(return_value=raw)
        page=render_maintenance({"maintenance":["backup_retention"]},reader)
        self.assertIn("Retenție",page)
        self.assertIn("Fără limită",page)
        self.assertIn("doar citită",page)
        reader.assert_called_once_with("backup_retention")
        result["deletion_verified"]=True
        self.assertIn('role="alert"',render_maintenance({"maintenance":["backup_retention"]},reader))
