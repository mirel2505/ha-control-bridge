import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from bridge_actions import Plans
import permission_setup as p

class PermissionSetupTests(unittest.TestCase):
    def setUp(self):
        p.NONCES.clear()
        self.plans=Plans()
        self.options={"remote_enabled":True,"remote_extended_read":True,"remote_read_scope":"all","remote_yaml_files":["*"],"remote_provider":"tailscale","remote_host":"","remote_token":"x"*64,"remote_entities":[],"remote_write_scope":"selected","remote_writes_enabled":False,"remote_write_entities":[],"remote_yaml_write_files":[],"remote_managed_files_enabled":False,"remote_config_writes_enabled":False,"remote_system_writes_enabled":False,"remote_app_option_slugs":[],"tailscale_managed":True,"tailscale_auth_key":"synthetic-private","control_panel_url":"https://panel.example.org"}
        self.posts=0
    def request(self,op,payload=None):
        if op=="info":return {"options":self.options.copy()}
        if op=="options":
            self.posts+=1
            self.options=payload["options"].copy()
            return None
        raise AssertionError(op)
    def fields(self,mode,**extra):
        f=p.form(self.request)
        self.assertNotIn("remote_token",f)
        self.assertNotIn("tailscale_auth_key",f)
        return {"nonce":f["nonce"],"consent":"yes","mode":mode,"app_slugs":"\n".join(f["app_slugs"]),**{k:"on" for k in p.FLAGS if f[k]},**extra}
    def save(self,fields):
        return p.save(fields,self.request,self.plans)
    def test_enable_exact_approved_and_independent_flags(self):
        before=self.options.copy()
        self.assertTrue(self.save(self.fields("approved",managed="on",config="on",app_slugs="demo_app")))
        self.assertEqual(self.options["remote_write_scope"],"approved")
        self.assertTrue(self.options["remote_writes_enabled"])
        self.assertTrue(self.options["remote_managed_files_enabled"])
        self.assertTrue(self.options["remote_config_writes_enabled"])
        self.assertFalse(self.options["remote_system_writes_enabled"])
        self.assertEqual(self.options["remote_app_option_slugs"],["demo_app"])
        for k in ("remote_token","tailscale_auth_key","remote_read_scope","remote_yaml_files","control_panel_url"):
            self.assertEqual(self.options[k],before[k])
        self.assertTrue(self.plans.scope_change_pending)
    def test_revoke_with_queued_plan_and_keep_settings(self):
        self.options.update(remote_write_scope="approved",remote_writes_enabled=True,remote_system_writes_enabled=True)
        self.plans._save({"kind":"number"})
        self.assertTrue(self.save(self.fields("read_only")))
        self.assertFalse(self.options["remote_writes_enabled"])
        self.assertTrue(self.options["remote_system_writes_enabled"])
        self.assertEqual(self.options["remote_write_scope"],"approved")
        self.assertTrue(self.plans.scope_change_pending)
        with self.assertRaisesRegex(BridgeError,"SCOPE_RESTART_REQUIRED"):self.plans._save({"kind":"number"})
    def test_refuse_broadening_selected_read_or_unauthorized_apps(self):
        self.options.update(remote_read_scope="selected",remote_entities=["sensor.demo"],remote_yaml_files=[])
        with self.assertRaisesRegex(BridgeError,"INVALID_WRITE_SCOPE"):self.save(self.fields("approved"))
        self.options.update(remote_read_scope="all",remote_yaml_files=["*"])
        for slugs in ("*","self","demo_ha_control_bridge","demo\ndemo"):
            with self.assertRaises(BridgeError):self.save(self.fields("approved",config="on",app_slugs=slugs))
        with self.assertRaisesRegex(BridgeError,"INVALID_APP_OPTION_SCOPE"):self.save(self.fields("approved",app_slugs="demo_app"))
        self.assertEqual(self.posts,0)
    def test_conflict_pending_and_selected_scope_preserved(self):
        fields=self.fields("approved")
        self.options["remote_token"]="y"*64
        with self.assertRaisesRegex(BridgeError,"SETTINGS_CONFLICT"):self.save(fields)
        self.plans._save({"kind":"number"})
        with self.assertRaisesRegex(BridgeError,"PLAN_BLOCKED"):self.save(self.fields("approved"))
        self.plans=Plans()
        self.options["remote_write_entities"]=["number.demo"]
        self.assertTrue(self.save(self.fields("selected")))
        self.assertEqual(self.options["remote_write_entities"],["number.demo"])
        self.assertEqual(self.options["remote_write_scope"],"selected")
