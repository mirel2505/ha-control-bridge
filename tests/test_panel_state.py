import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import panel_state as p
from bridge import BridgeError
from mcp_server import dispatch,definitions

class LocalDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        os.chmod(self.root,0o700)
        p.NONCES.clear()
    def tearDown(self):
        self.temp.cleanup()
    def fields(self,**values):
        f=p.form(self.root)
        return {"nonce":f["nonce"],"consent":"yes",**{k:"" for k in p.FIELDS},**values}
    def test_empty_and_persist(self):
        self.assertEqual(p.load(self.root),{"revision":0,"entities":{},"share":False})
        new=p.save(self.fields(sensor="sensor.demo",thermostat="climate.demo"),self.root)
        self.assertEqual(p.load(self.root),new)
        self.assertEqual((self.root/p.FILE).stat().st_mode&0o777,0o600)
        self.assertEqual(new["entities"],{"sensor":"sensor.demo","thermostat":"climate.demo"})
        self.assertEqual(p.save(self.fields(),self.root)["entities"],{})
    def test_domain_and_unknown_fields_rejected(self):
        for bad in [{"sensor":"climate.demo"},{"thermostat":"sensor.demo"},{"sensor":"sensor.hello world"},{"other":"sensor.demo"},{"share":"yes"}]:
            with self.assertRaises(BridgeError):p.save(self.fields(**bad),self.root)
        self.assertEqual(p.load(self.root)["revision"],0)
    def test_consent_replay_and_stale(self):
        first=self.fields(sensor="sensor.first")
        second=self.fields(sensor="sensor.second")
        p.save(first,self.root)
        for f in [first,second,self.fields(consent="no")]:
            with self.assertRaises(BridgeError):p.save(f,self.root)
        self.assertEqual(p.load(self.root)["entities"],{"sensor":"sensor.first"})
    def test_expired_nonce(self):
        f=p.form(self.root,clock=lambda:10)
        fields={"nonce":f["nonce"],"consent":"yes",**{k:"" for k in p.FIELDS}}
        with self.assertRaises(BridgeError):p.save(fields,self.root,clock=lambda:311)
    def test_share_only_opted_full_read(self):
        full={"extended_read":True,"read_scope":"all"}
        self.assertIsNone(p.shared(full,self.root))
        p.save(self.fields(sensor="sensor.demo",share="on"),self.root)
        self.assertEqual(p.shared({"extended_read":True,"read_scope":"selected"},self.root),{"status":"local_only"})
        self.assertEqual(p.shared({"extended_read":False,"read_scope":"all"},self.root),{"status":"local_only"})
        self.assertEqual(p.shared(full,self.root),{"status":"configured","revision":1,"entities":{"sensor":"sensor.demo"}})
        p.save(self.fields(),self.root)
        self.assertEqual(p.shared(full,self.root),{"status":"local_only"})
    def test_symlink_and_invalid_store_denied(self):
        target=self.root/"target"
        target.write_text("unchanged")
        (self.root/p.FILE).symlink_to(target)
        with self.assertRaises(BridgeError):p.load(self.root)
        self.assertEqual(target.read_text(),"unchanged")
        (self.root/p.FILE).unlink()
        (self.root/p.FILE).write_text("{}")
        os.chmod(self.root/p.FILE,0o600)
        with self.assertRaises(BridgeError):p.load(self.root)
        self.assertEqual(p.shared({"extended_read":True,"read_scope":"all"},self.root),{"status":"unavailable"})
    def test_probe_independent_and_no_reads_for_missing(self):
        calls=[]
        def reader(id):
            calls.append(id)
            if id=="sensor.missing":raise BridgeError("NOT_FOUND")
            return {"entity_id":id,"state":"21"}
        rows=p.probe({"sensor":"sensor.demo","supply":"sensor.missing"},reader)
        self.assertEqual(calls,["sensor.demo","sensor.missing"])
        self.assertEqual([r["status"] for r in rows],["passed","failed","not_configured","not_configured","not_configured"])
    def test_status_extension_no_new_tool_or_write(self):
        settings={"provider":"tailscale","writes_enabled":False,"entities":[],"extended_read":False}
        rpc={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"bridge_status","arguments":{}}}
        with patch("panel_state.shared",return_value={"status":"configured","revision":1,"entities":{"sensor":"sensor.demo"}}):
            value=json.loads(dispatch(rpc,settings,status_reader=lambda:{"connected":True})["result"]["content"][0]["text"])
        self.assertTrue(value["connected"])
        self.assertEqual(value["local_diagnostics"]["revision"],1)
        self.assertNotIn("bridge_set_diagnostics",[t["name"] for t in definitions(settings)])
