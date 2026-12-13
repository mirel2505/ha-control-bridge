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

    def test_selected_entity_editor_preserves_all_other_options(self):
        before=self.options.copy()
        self.assertTrue(self.save(self.fields("selected",write_entities="switch.demo\nnumber.demo")))
        self.assertEqual(self.options["remote_write_entities"],["number.demo","switch.demo"])
        self.assertTrue(self.options["remote_writes_enabled"])
        for k,v in before.items():
            if k not in ("remote_write_entities","remote_writes_enabled"):self.assertEqual(self.options[k],v)
        self.assertTrue(self.plans.scope_change_pending)
    def test_selected_entities_cannot_exceed_read_scope_or_include_unsafe_domains(self):
        self.options.update(remote_read_scope="selected",remote_entities=["switch.demo"],remote_yaml_files=[])
        for values in ("switch.other","sensor.demo","switch.demo\nswitch.demo","switch.api_token"):
            with self.assertRaises(BridgeError):self.save(self.fields("selected",write_entities=values))
        self.assertEqual(self.posts,0)
    def test_read_only_and_approved_cannot_silently_change_exact_list(self):
        for mode in ("read_only","approved"):
            with self.assertRaisesRegex(BridgeError,"SELECTED_MODE_REQUIRED"):self.save(self.fields(mode,write_entities="switch.demo"))
        self.assertEqual(self.posts,0)
    def test_selected_list_removal_requires_another_authorized_target(self):
        self.options.update(remote_write_scope="selected",remote_writes_enabled=True,remote_write_entities=["switch.demo"])
        with self.assertRaisesRegex(BridgeError,"INVALID_WRITE_SCOPE"):self.save(self.fields("selected",write_entities=""))
        self.assertEqual(self.options["remote_write_entities"],["switch.demo"])

    def test_presets_are_explicit_and_keep_credentials_and_scopes(self):
        before=self.options.copy()
        for preset,system in (("read_write",False),("full_access",True),("read",True)):
            info=p.form(self.request)
            self.assertTrue(self.save({"nonce":info["nonce"],"consent":"yes","preset":preset}))
            self.assertEqual(p.effective_preset(self.options),preset)
            self.assertEqual(self.options["remote_system_writes_enabled"],system)
            self.assertEqual(self.options["remote_writes_enabled"],preset!="read")
            for key in ("remote_token","tailscale_auth_key","remote_yaml_files","remote_yaml_write_files","remote_app_option_slugs","control_panel_url"):
                self.assertEqual(self.options[key],before[key])
            self.plans=Plans()
    def test_presets_do_not_migrate_or_escalate_without_consent(self):
        self.options.update(remote_read_scope="selected",remote_entities=["sensor.demo"],remote_yaml_files=[])
        info=p.form(self.request)
        self.assertEqual(info["preset"],"custom")
        self.assertEqual(self.posts,0)
        with self.assertRaises(BridgeError):self.save({"nonce":info["nonce"],"consent":"no","preset":"full_access"})
        self.assertEqual(self.posts,0)
        self.assertTrue(self.save({"nonce":info["nonce"],"consent":"yes","preset":"full_access"}))
        self.assertEqual(self.options["remote_read_scope"],"all")
        self.assertEqual(self.options["remote_yaml_files"],[])
