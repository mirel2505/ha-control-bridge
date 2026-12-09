import sys
import json
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError,render_pairing,render_pairing_export
import pairing as p

class PairingTests(unittest.TestCase):
    def setUp(self):
        p.deactivate();self.addCleanup(p.deactivate)
        self.token="s"*64
        self.settings={"enabled":True,"host":"bridge-demo.example.ts.net","token":self.token,"provider":"tailscale","read_scope":"all","writes_enabled":False}
    def test_explicit_export_only_and_replay_denied(self):
        self.assertIsNone(p.form())
        p.activate(self.settings)
        f=p.form()
        self.assertNotIn("token",f)
        self.assertNotIn(self.token,json.dumps(f))
        with patch("setup_wizard.stored_options",return_value={"control_panel_url":"https://panel.example.org/","remote_token":self.token}):
            html=render_pairing()
            self.assertIn("https://panel.example.org/",html)
            self.assertNotIn(self.token,html)
        fields={"nonce":f["nonce"],"consent":"yes"}
        bundle=p.export(fields)
        self.assertEqual(json.loads(bundle[len(p.PREFIX):]),{"version":1,"endpoint":"https://bridge-demo.example.ts.net/mcp","token":self.token})
        self.assertIn(self.token,render_pairing_export(bundle,"synthetic-nonce"))
        with self.assertRaisesRegex(BridgeError,"PAIRING_CONFIRMATION_EXPIRED"):p.export(fields)
    def test_invalidation_on_restart_and_expiry(self):
        p.activate(self.settings)
        f=p.form(clock=lambda:0)
        with self.assertRaisesRegex(BridgeError,"PAIRING_CONFIRMATION_EXPIRED"):
            p.export({"nonce":f["nonce"],"consent":"yes"},clock=lambda:121)
        f=p.form()
        p.deactivate();p.activate({**self.settings,"token":"z"*64})
        with self.assertRaisesRegex(BridgeError,"PAIRING_CONFIRMATION_EXPIRED"):p.export({"nonce":f["nonce"],"consent":"yes"})
    def test_requires_consent_and_no_token_in_link(self):
        p.activate(self.settings)
        f=p.form()
        with self.assertRaisesRegex(BridgeError,"PAIRING_INVALID_FORM"):p.export({"nonce":f["nonce"],"consent":"no"})
        for value in ("http://example.org","https://user:pass@example.org","https://example.org/?token=secret","https://example.org/#secret","javascript:alert(1)","https://example.org/path","https://example.org\\evil.com"):
            self.assertIsNone(p.panel_url(value))
        self.assertEqual(p.panel_url("https://panel.example.org"),"https://panel.example.org/")

    def test_local_panel_link_never_contains_credentials_and_reconnect_guidance(self):
        p.activate(self.settings)
        with patch("setup_wizard.stored_options",return_value={"control_panel_url":"https://panel.example.org/?token=secret"}):
            html=render_pairing()
            self.assertNotIn("?token=secret",html)
            self.assertIn("verified reconnect option",html)
            self.assertNotIn(self.token,html)
