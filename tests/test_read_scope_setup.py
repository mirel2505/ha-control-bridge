import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from bridge_actions import Plans
import read_scope_setup as r

class ReadScopeTests(unittest.TestCase):
    def setUp(self):
        r.NONCES.clear();r.PAUSED.clear()
        self.plans=Plans()
        self.options={"remote_enabled":True,"remote_extended_read":True,"remote_read_scope":"all","remote_yaml_files":["*"],"remote_provider":"tailscale","remote_host":"","remote_token":"x"*64,"remote_entities":[],"remote_write_scope":"selected","remote_writes_enabled":False,"remote_write_entities":[],"remote_yaml_write_files":[],"remote_managed_files_enabled":False,"remote_config_writes_enabled":False,"remote_system_writes_enabled":False,"remote_app_option_slugs":[],"tailscale_managed":True,"tailscale_auth_key":"synthetic-private","control_panel_url":"https://panel.example.org"}
        self.posts=0
    def tearDown(self):
        r.PAUSED.clear();r.NONCES.clear()
    def request(self,op,payload=None):
        if op=="info":return {"options":self.options.copy()}
        if op=="options":
            self.posts+=1
            self.options=payload["options"].copy()
            return None
        raise AssertionError(op)
    def fields(self,**changes):
        f=r.form(self.request)
        self.assertNotIn("remote_token",f)
        self.assertNotIn("tailscale_auth_key",f)
        return {"nonce":f["nonce"],"consent":"yes","scope":f["scope"],"entities":"\n".join(f["entities"]),"yaml":"\n".join(f["yaml"]),**changes}
    def test_selected_preserves_credentials_and_writes(self):
        before=self.options.copy()
        self.assertTrue(r.save(self.fields(scope="selected",entities="sensor.demo\nswitch.demo",yaml="automations.yaml"),self.request,self.plans))
        self.assertEqual(self.options["remote_read_scope"],"selected")
        self.assertEqual(self.options["remote_entities"],["sensor.demo","switch.demo"])
        self.assertEqual(self.options["remote_yaml_files"],["automations.yaml"])
        for k,v in before.items():
            if k not in ("remote_read_scope","remote_entities","remote_yaml_files"):self.assertEqual(self.options[k],v)
        self.assertTrue(r.PAUSED.is_set())
        self.assertTrue(self.plans.scope_change_pending)
    def test_conflict_does_not_change_permissions(self):
        self.options.update(remote_write_scope="approved",remote_writes_enabled=True)
        with self.assertRaisesRegex(BridgeError,"READ_SCOPE_CONFLICT"):r.save(self.fields(scope="selected",entities="sensor.demo"),self.request,self.plans)
        self.assertFalse(r.PAUSED.is_set());self.assertEqual(self.posts,0)
    def test_invalid_inputs(self):
        for changes in ({"scope":"selected","entities":""},{"entities":"not an entity"},{"entities":"sensor.demo\nsensor.demo"},{"yaml":"secrets.yaml"},{"yaml":"*\na.yaml"},{"consent":"no"}):
            with self.assertRaises(BridgeError):r.save(self.fields(**changes),self.request,self.plans)
        self.assertEqual(self.posts,0)
    def test_pending_and_stale_block(self):
        fields=self.fields(yaml="")
        self.options["remote_token"]="y"*64
        with self.assertRaisesRegex(BridgeError,"SETTINGS_CONFLICT"):r.save(fields,self.request,self.plans)
        self.plans._save({"kind":"system"})
        with self.assertRaisesRegex(BridgeError,"PLAN_BLOCKED"):r.save(self.fields(yaml=""),self.request,self.plans)
        self.assertFalse(r.PAUSED.is_set());self.assertEqual(self.posts,0)
    def test_ambiguous_save_remains_paused(self):
        fields=self.fields(yaml="")
        def fail(op,payload=None):
            if op=="options":raise BridgeError("SETUP_SUPERVISOR_REQUEST_FAILED")
            return self.request(op,payload)
        with self.assertRaises(BridgeError):r.save(fields,fail,self.plans)
        self.assertTrue(r.PAUSED.is_set())
        self.assertTrue(self.plans.scope_change_pending)

    def test_explicit_raw_yaml_read_scope_preserves_write_policy(self):
        fields=self.fields(raw_yaml="ha_control_test.yaml")
        self.assertTrue(r.save(fields,self.request,self.plans))
        self.assertEqual(self.options["remote_yaml_raw_read_files"],["ha_control_test.yaml"])
        self.assertEqual(self.options["remote_yaml_write_files"],[])
        self.assertFalse(self.options["remote_writes_enabled"])
