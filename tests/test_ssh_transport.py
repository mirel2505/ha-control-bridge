"""P104 local SSH pinning fixtures; all network commands mocked."""
import base64
import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import ssh_identity as i
import ssh_transport as s
from bridge import BridgeError

BLOB=b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"+bytes(range(32))
KEY=base64.b64encode(BLOB).decode()
LINE=("core-ssh ssh-ed25519 "+KEY+"\n").encode()
FP="SHA256:"+base64.b64encode(hashlib.sha256(BLOB).digest()).decode().rstrip("=")
IDENTITY={"public_key":"synthetic","fingerprint":"synthetic"}

class SSHTransportTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)/"identity"
        root.mkdir(mode=0o700)
        key=root/i.KEY_NAME
        key.write_bytes(b"synthetic")
        key.chmod(0o600)
        for obj,name,value in ((i,"ROOT",root),(i,"_state",lambda:IDENTITY),(s,"LAST_TEST",None)):
            patcher=patch.object(obj,name,value)
            patcher.start();self.addCleanup(patcher.stop)
        s.NONCES.clear()
        self.addCleanup(s.NONCES.clear)
    def pin(self):
        with patch.object(s.subprocess,"run",return_value=SimpleNamespace(stdout=LINE)) as run:
            s.local_action("pin",s.view()["pin_nonce"],FP)
            self.assertEqual(run.call_args.args[0],["/usr/bin/ssh-keyscan","-T","4","-t","ed25519","-p","22","core-ssh"])
    def test_exact_fingerprint_and_pin(self):
        self.assertEqual(s.parse_scan(LINE),(LINE.decode(),FP))
        for bad in (b"",LINE+LINE,LINE.replace(b"core-ssh",b"other"),LINE.replace(b"ssh-ed25519",b"ssh-rsa")):
            with self.assertRaises(BridgeError):s.parse_scan(bad)
        self.pin()
        self.assertEqual(s.view()["host_fingerprint"],FP)
        self.assertEqual((i.ROOT/s.PIN_NAME).stat().st_mode&0o777,0o600)
    def test_wrong_fingerprint_and_nonce_not_reused(self):
        nonce=s.view()["pin_nonce"]
        with patch.object(s.subprocess,"run",return_value=SimpleNamespace(stdout=LINE)):
            with self.assertRaisesRegex(BridgeError,"SSH_HOST_FINGERPRINT_MISMATCH"):
                s.local_action("pin",nonce,"SHA256:"+"A"*43)
        self.assertFalse((i.ROOT/s.PIN_NAME).exists())
        with self.assertRaisesRegex(BridgeError,"SSH_CONFIRMATION_EXPIRED"):
            s.local_action("pin",nonce,FP)
    def test_connection_pinned_and_non_mutating(self):
        self.pin()
        nonce=s.view()["test_nonce"]
        with patch.object(s.subprocess,"run",return_value=SimpleNamespace(returncode=0)) as run:
            self.assertEqual(s.local_action("test",nonce)["status"],"authenticated")
            args=run.call_args.args[0]
            self.assertEqual(args[-2:],["root@core-ssh","true"])
            for opt in ("StrictHostKeyChecking=yes","BatchMode=yes","IdentityAgent=none","ProxyCommand=none","UpdateHostKeys=no"):
                self.assertIn(opt,args)
        self.assertEqual(s.view()["last_test"]["status"],"authenticated")
        with patch.object(s.subprocess,"run",return_value=SimpleNamespace(returncode=255)):
            self.assertEqual(s.local_action("test",s.view()["test_nonce"])["status"],"failed")
        s.local_action("forget",s.view()["forget_nonce"])
        self.assertEqual(s.view()["status"],"not_pinned")
        self.assertTrue((i.ROOT/i.KEY_NAME).exists())
    def test_bad_pin_file_and_action_refused(self):
        self.pin()
        (i.ROOT/s.PIN_NAME).chmod(0o644)
        self.assertEqual(s.view(),{"status":"unavailable"})
        with self.assertRaises(BridgeError):s.local_action("arbitrary","anything")

if __name__=="__main__":unittest.main()
