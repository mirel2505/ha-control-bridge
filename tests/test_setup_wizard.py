import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError,render_setup
import setup_wizard as w

class SetupTests(unittest.TestCase):
    def setUp(self):
        w.NONCES.clear()
        self.options={"remote_enabled":False,"remote_provider":"tailscale","remote_token":"","tailscale_auth_key":""}
        self.fields={"remote_token":"a"*64,"tailscale_auth_key":"tskey-auth-"+"b"*32,"consent":"yes","nonce":w.issue_nonce()}
    def fake_supervisor(self,operation,payload=None):
        if operation=="info":return {"options":self.options}
        if operation=="options":
            self.options=payload["options"].copy()
            return None
        raise AssertionError(operation)
    def test_setup_read_only_and_preserves_no_secret_in_output(self):
        self.assertTrue(w.save_fresh(self.fields,self.fake_supervisor))
        self.assertTrue(self.options["remote_enabled"])
        self.assertTrue(self.options["tailscale_managed"])
        self.assertTrue(self.options["remote_extended_read"])
        self.assertEqual(self.options["remote_read_scope"],"all")
        self.assertEqual(self.options["remote_yaml_files"],["*"])
        self.assertFalse(self.options["remote_writes_enabled"])
        self.assertEqual(self.options["remote_provider"],"tailscale")
        self.assertEqual(self.options["remote_yaml_write_files"],[])
        self.assertRegex(self.options["tailscale_hostname"],r"^ha-control-bridge-[a-f0-9]{8}$")
        with self.assertRaisesRegex(BridgeError,"SETUP_CONFIRMATION_EXPIRED"):
            w.save_fresh(self.fields,self.fake_supervisor)
    def test_native_default_system_flag_does_not_break_fresh_setup(self):
        self.options["remote_system_writes_enabled"]=False
        self.assertTrue(w.fresh(self.options))
        self.assertTrue(w.save_fresh(self.fields,self.fake_supervisor))
        self.assertFalse(self.options["remote_system_writes_enabled"])
    def test_enable_write_per_plan_but_no_file_scope(self):
        self.fields["enable_write"]="on"
        w.save_fresh(self.fields,self.fake_supervisor)
        self.assertTrue(self.options["remote_writes_enabled"])
        self.assertEqual(self.options["remote_write_scope"],"approved")
        self.assertEqual(self.options["remote_yaml_write_files"],[])
    def test_existing_config_and_advanced_proxy_are_preserved(self):
        for old in ({"remote_token":"old"},{"remote_provider":"cloudflare"},{"remote_host":"old.example.org"},{"remote_yaml_write_files":["test.yaml"]},{"tailscale_managed":True},{"unknown":"option"}):
            with self.subTest(old=old):
                self.options={**self.options,**old}
                self.fields["nonce"]=w.issue_nonce()
                before=self.options.copy()
                with self.assertRaisesRegex(BridgeError,"SETUP_ALREADY_CONFIGURED"):
                    w.save_fresh(self.fields,self.fake_supervisor)
                self.assertEqual(before,self.options)
                self.options={"remote_enabled":False,"remote_provider":"tailscale","remote_token":"","tailscale_auth_key":""}
    def test_consent_and_key_are_required(self):
        for fields,code in (({**self.fields,"consent":"no"},"SETUP_INVALID_FORM"),({**self.fields,"tailscale_auth_key":"bad"},"SETUP_INVALID_TAILSCALE_KEY")):
            with self.assertRaisesRegex(BridgeError,code):w.save_fresh(fields,self.fake_supervisor)
        self.assertFalse(self.options["remote_enabled"])
    def test_fixed_self_api(self):
        opener=Mock()
        opener.open.return_value=io.BytesIO(b'{"result":"ok","data":{"options":{}}}')
        self.assertEqual(w.request_self("info",token="synthetic",opener=opener),{"options":{}})
        self.assertEqual(opener.open.call_args.args[0].full_url,"http://supervisor/addons/self/info")
        with self.assertRaisesRegex(BridgeError,"SETUP_OPERATION_NOT_ALLOWED"):
            w.request_self("../other/options",token="synthetic",opener=opener)
    def test_render_never_returns_stored_credentials(self):
        with patch("setup_wizard.stored_options",return_value=self.options):
            page=render_setup()
            self.assertIn('action="./setup"',page)
            self.assertIn('name="consent"',page)
            self.assertIn('name="enable_write"',page)
        with patch("setup_wizard.stored_options",return_value={"remote_token":"secret-test"}):
            self.assertEqual(render_setup(),"")

if __name__=="__main__":unittest.main()

class OptionalPanelLinkTests(unittest.TestCase):
    def test_setup_panel_origin_is_navigation_only(self):
        token="a"*64;key="tskey-auth-"+"b"*32
        old={"remote_token":"","remote_enabled":False}
        options=w.make_options(old,token,key,False,"https://panel.example.org")
        self.assertEqual(options["control_panel_url"],"https://panel.example.org/")
        self.assertFalse(options["remote_writes_enabled"])
        for url in ("http://panel.example.org","https://panel.example.org/?token=secret","https://panel.example.org/#secret","https://user:pass@panel.example.org"):
            with self.assertRaisesRegex(BridgeError,"SETUP_INVALID_PANEL_URL"):
                w.make_options(old,token,key,False,url)
        with patch("setup_wizard.stored_options",return_value={**old,"control_panel_url":"https://panel.example.org/"}):
            self.assertIn('name="control_panel_url"',render_setup())
            self.assertNotIn(token,render_setup())
