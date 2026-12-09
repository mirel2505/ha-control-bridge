import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from bridge_actions import Plans
import scope_setup as s

class ScopeSetupTests(unittest.TestCase):
    def setUp(self):
        s.NONCES.clear()
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        (self.root/"test.yaml").write_text("value: 1")
        (self.root/"unsafe.yaml").write_text("password: hidden")
        self.options={"remote_enabled":True,"remote_extended_read":True,"remote_writes_enabled":True,"remote_read_scope":"all","remote_write_scope":"approved","remote_yaml_files":["*"],"remote_yaml_write_files":[],"remote_token":"synthetic-private","tailscale_auth_key":"synthetic-private"}
        self.plans=Plans()
        self.posts=0
    def request(self,op,payload=None):
        if op=="info":return {"options":self.options.copy()}
        if op=="options":
            self.posts+=1
            self.options=payload["options"].copy()
            return None
        raise AssertionError(op)
    def form(self,paths):
        info=s.scope_form(self.request)
        self.assertNotIn("remote_token",info)
        return {"nonce":info["nonce"],"paths":paths,"consent":"yes"}
    def save(self,fields):
        return s.save_scope(fields,self.request,self.plans,self.root)
    def test_exact_scope_preserves_credentials_and_pauses_plans(self):
        fields=self.form("test.yaml")
        self.assertTrue(self.save(fields))
        self.assertEqual(self.options["remote_yaml_write_files"],["test.yaml"])
        self.assertEqual(self.options["remote_token"],"synthetic-private")
        self.assertEqual(self.options["tailscale_auth_key"],"synthetic-private")
        self.assertTrue(self.plans.scope_change_pending)
        with self.assertRaisesRegex(BridgeError,"SCOPE_RESTART_REQUIRED"):self.plans._save({"kind":"system"})
        with self.assertRaisesRegex(BridgeError,"YAML_SCOPE_CONFIRMATION_EXPIRED"):self.save(fields)
        self.assertEqual(self.posts,1)
    def test_reject_wildcard_unsafe_missing_or_unreadable(self):
        for path in ("*","../test.yaml","unsafe.yaml","missing.yaml","secrets.yaml"):
            with self.subTest(path=path),self.assertRaises(BridgeError):self.save(self.form(path))
        self.assertEqual(self.posts,0)
        self.assertFalse(self.plans.scope_change_pending)
    def test_conflict_pending_and_restricted_read(self):
        fields=self.form("test.yaml")
        self.options["remote_token"]="changed"
        with self.assertRaisesRegex(BridgeError,"SETTINGS_CONFLICT"):self.save(fields)
        self.options["remote_yaml_files"]=[]
        with self.assertRaisesRegex(BridgeError,"YAML_WRITE_NOT_ALLOWED"):self.save(self.form("test.yaml"))
        self.options["remote_yaml_files"]=["*"]
        self.plans._save({"kind":"number"})
        with self.assertRaisesRegex(BridgeError,"PLAN_BLOCKED"):self.save(self.form("test.yaml"))
        self.assertEqual(self.posts,0)
    def test_remove_stale_path(self):
        self.options["remote_yaml_write_files"]=["missing.yaml"]
        self.assertTrue(self.save(self.form("")))
        self.assertEqual(self.options["remote_yaml_write_files"],[])
    def test_read_only_has_no_form(self):
        self.options["remote_writes_enabled"]=False
        self.assertIsNone(s.scope_form(self.request))
