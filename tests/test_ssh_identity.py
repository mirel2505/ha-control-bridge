"""P103 local SSH identity fixtures; no connection and no production key."""
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import ssh_identity as s
from bridge import BridgeError

class SSHIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"identity"
        self.root.mkdir(mode=0o700)
        p=patch.object(s,"ROOT",self.root)
        p.start();self.addCleanup(p.stop)
        s.NONCES.clear()
        self.addCleanup(s.NONCES.clear)

    def test_view_and_invalid_nonce_do_not_create_identity(self):
        view=s.view()
        self.assertEqual(view["status"],"not_generated")
        with self.assertRaisesRegex(BridgeError,"SSH_IDENTITY_CONFIRMATION_EXPIRED"):
            s.generate("invalid")
        self.assertFalse((self.root/s.KEY_NAME).exists())

    def test_symlink_and_unsafe_permissions_refused(self):
        outside=Path(self.temp.name)/"outside"
        outside.write_text("synthetic")
        key=self.root/s.KEY_NAME
        key.symlink_to(outside)
        self.assertEqual(s.view(),{"status":"unavailable"})
        key.unlink()
        key.write_text("synthetic")
        key.chmod(0o644)
        self.assertEqual(s.view(),{"status":"unavailable"})
        key.unlink()
        self.root.chmod(0o755)
        self.assertEqual(s.view(),{"status":"unavailable"})

    @unittest.skipUnless(shutil.which("ssh-keygen"),"OpenSSH keygen not installed")
    def test_real_local_generation_persistence_and_no_overwrite(self):
        with patch.object(s,"KEYGEN",shutil.which("ssh-keygen")):
            first=s.view()
            stale=s.view()["nonce"]
            result=s.generate(first["nonce"])
            self.assertTrue(result["public_key"].startswith("ssh-ed25519 "))
            self.assertTrue(result["fingerprint"].startswith("SHA256:"))
            key=self.root/s.KEY_NAME
            original=key.read_bytes()
            self.assertEqual(stat.S_IMODE(key.stat().st_mode),0o600)
            self.assertEqual(s.view(),{"status":"generated",**result})
            with self.assertRaisesRegex(BridgeError,"SSH_IDENTITY_CONFIRMATION_EXPIRED"):
                s.generate(stale)
            self.assertEqual(key.read_bytes(),original)
            self.assertNotIn("PRIVATE KEY",str(result))
            self.assertEqual([p.name for p in self.root.iterdir()],[s.KEY_NAME])

    def test_subprocess_failure_consumes_confirmation(self):
        nonce=s.view()["nonce"]
        with patch.object(s.subprocess,"run",side_effect=OSError("synthetic")):
            with self.assertRaisesRegex(BridgeError,"SSH_IDENTITY_GENERATION_FAILED"):
                s.generate(nonce)
        with self.assertRaisesRegex(BridgeError,"SSH_IDENTITY_CONFIRMATION_EXPIRED"):
            s.generate(nonce)
        self.assertEqual(list(self.root.iterdir()),[])

if __name__=="__main__":unittest.main()
