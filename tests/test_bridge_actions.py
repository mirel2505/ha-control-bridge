import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from bridge_actions import Plans, operation
from mcp_server import definitions, dispatch, validate_settings

class BridgeWriteTests(unittest.TestCase):
    def setUp(self):
        self.now=1000
        self.plans=Plans(lambda:self.now)
        self.state={"entity_id":"number.demo","state":"5","attributes":{"min":0,"max":10,"step":1}}
        self.calls=0
        self.settings=validate_settings({"remote_enabled":True,"remote_provider":"tailscale","remote_host":"demo.example.ts.net","remote_token":"z"*64,"remote_entities":["number.demo"],"remote_extended_read":True,"remote_read_scope":"selected","remote_writes_enabled":True,"remote_write_entities":["number.demo"]})
        self.args={"entity_id":"number.demo","service":"number.set_value","value":7}
    def read(self,path):
        self.assertEqual(path,"states/number.demo")
        return self.state
    def write(self,op):
        self.assertEqual(op["data"],{"entity_id":"number.demo","value":7})
        self.calls+=1
        self.state["state"]="7"
    def prepare(self):
        return self.plans.prepare(self.settings,self.args,self.read)
    def approve(self,p):
        nonce=self.plans.local_pending()[0]["nonce"]
        self.plans.local_decision(p["id"],nonce,"approve")
    def test_opt_in_and_catalog(self):
        self.assertTrue(self.settings["writes_enabled"])
        names={v["name"]:v for v in definitions(self.settings)}
        self.assertEqual(len(names),12)
        self.assertIn("bridge_read_core",names)
        self.assertFalse(names["bridge_execute_change"]["annotations"]["readOnlyHint"])
        self.assertTrue(names["bridge_change_status"]["annotations"]["readOnlyHint"])
        self.assertNotIn("bridge_approve_change",names)
        rpc={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"bridge_approve_change","arguments":{}}}
        self.assertEqual(dispatch(rpc,self.settings)["error"]["code"],-32602)
        with self.assertRaisesRegex(BridgeError,"WRITE_DISABLED"):
            operation({**self.settings,"writes_enabled":False},self.args,self.read)
        with self.assertRaisesRegex(BridgeError,"OPERATION_NOT_ALLOWED"):
            operation(self.settings,{**self.args,"entity_id":"number.other"},self.read)
    def test_approved_scope_requires_full_read_and_explicit_write(self):
        raw={"remote_enabled":True,"remote_provider":"tailscale","remote_host":"demo.example.ts.net","remote_token":"z"*64,"remote_entities":[],"remote_extended_read":True,"remote_read_scope":"all","remote_writes_enabled":True,"remote_write_scope":"approved","remote_write_entities":[]}
        settings=validate_settings(raw)
        self.assertTrue(settings["enabled"])
        self.assertEqual(settings["write_scope"],"approved")
        self.assertFalse(validate_settings({**raw,"remote_read_scope":"selected"})["enabled"])
        self.assertFalse(validate_settings({**raw,"remote_write_scope":"selected"})["enabled"])
        p=self.plans.prepare(settings,self.args,self.read)
        with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):
            self.plans.execute(settings,p["id"],self.read,self.write)
        self.approve(p)
        self.assertEqual(self.plans.execute(settings,p["id"],self.read,self.write)["observed"],7)
        with self.assertRaisesRegex(BridgeError,"WRITE_DISABLED"):
            operation({**settings,"writes_enabled":False},self.args,self.read)
        for args in ({**self.args,"service":"shell_command.demo"},{**self.args,"entity_id":"number.api_key"}):
            with self.assertRaisesRegex(BridgeError,"OPERATION_NOT_ALLOWED"):operation(settings,args,self.read)

    def test_exact_approval_and_single_execution(self):
        p=self.prepare()
        self.assertNotIn("nonce",p)
        self.assertEqual(p["operation"]["prior"],5)
        with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):
            self.plans.execute(self.settings,p["id"],self.read,self.write)
        with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):
            self.plans.local_decision(p["id"],"wrong","approve")
        self.approve(p)
        result=self.plans.execute(self.settings,p["id"],self.read,self.write)
        self.assertEqual(result["stage"],"done")
        self.assertEqual(result["observed"],7)
        self.assertEqual(self.plans.execute(self.settings,p["id"],self.read,self.write)["stage"],"done")
        self.assertEqual(self.calls,1)
    def test_stale_and_expired_fail_closed(self):
        p=self.prepare();self.approve(p);self.state["state"]="6"
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):
            self.plans.execute(self.settings,p["id"],self.read,self.write)
        p=self.prepare();self.approve(p);self.now+=301
        with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):
            self.plans.execute(self.settings,p["id"],self.read,self.write)
        self.assertEqual(self.calls,0)
    def test_uncertain_never_retries(self):
        p=self.prepare();self.approve(p)
        def uncertain(_):
            self.calls+=1
            raise BridgeError("WRITE_UNVERIFIED")
        with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):
            self.plans.execute(self.settings,p["id"],self.read,uncertain)
        self.assertEqual(self.plans.status(p["id"])["stage"],"uncertain")
        with self.assertRaisesRegex(BridgeError,"PLAN_BLOCKED"):
            self.prepare()
        local=self.plans.local_pending()[0]
        self.plans.local_decision(p["id"],local["nonce"],"acknowledge")
        self.assertEqual(self.plans.status(p["id"])["stage"],"acknowledged_uncertain")
        self.assertEqual(self.calls,1)

if __name__=="__main__":
    unittest.main()
