import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ha_control_bridge"))
from tailscale_provider import node_host, validate_node, TunnelError, command_env, DedicatedNode, classify_cli_failure
from main import managed, resolve_managed_settings
from unittest.mock import patch

class TransportTests(unittest.TestCase):
    def test_explicit_managed_opt_in(self):
        self.assertFalse(managed({}))
        self.assertFalse(managed({"remote_provider":"cloudflare","tailscale_managed":True}))
        self.assertTrue(managed({"remote_provider":"tailscale","tailscale_managed":True}))

    def test_no_shell_hostname(self):
        with self.assertRaises(TunnelError):
            validate_node({"tailscale_hostname":"bad;echo"})
        self.assertEqual(validate_node({}), ("ha-control-bridge", ""))

    def test_auth_key_validation(self):
        with self.assertRaises(TunnelError):
            validate_node({"tailscale_auth_key":"not-an-auth-key"})

    def test_node_dns(self):
        self.assertEqual(node_host({"BackendState":"Running","Self":{"DNSName":"bridge.example.ts.net."}}),
                         "bridge.example.ts.net")
        for status in ({}, {"BackendState":"NeedsLogin"},
                       {"BackendState":"Running","Self":{"DNSName":"example.org"}}):
            with self.assertRaises(TunnelError):
                node_host(status)

    def test_host_mismatch_fails_closed(self):
        self.assertFalse(resolve_managed_settings({"remote_host":"other.example.ts.net"},
                                                  "bridge.example.ts.net")["enabled"])

    def test_discovery_uses_own_host(self):
        raw = {"remote_enabled":True,"remote_provider":"tailscale","remote_host":"",
               "remote_token":"x"*43,"remote_entities":["sensor.example"]}
        self.assertEqual(resolve_managed_settings(raw,"bridge.example.ts.net")["host"],
                         "bridge.example.ts.net")

    def test_no_secret_environment(self):
        with patch.dict("os.environ", {"SUPERVISOR_TOKEN":"synthetic", "PATH":"/bin"}, clear=True):
            self.assertEqual(command_env(), {"PATH":"/bin"})

    def test_status_json_nonzero(self):
        node = DedicatedNode({})
        with patch("tailscale_provider.subprocess.run", return_value=Mock(returncode=1,
                   stdout=b'{"BackendState":"NeedsLogin"}', stderr=b"logged out")):
            self.assertEqual(node.status()["BackendState"], "NeedsLogin")

    def test_error_does_not_leak_stderr(self):
        self.assertEqual(classify_cli_failure(b"invalid auth key SECRET"), "AUTH_KEY_REJECTED")
        self.assertEqual(classify_cli_failure(b"arbitrary secret"), "COMMAND_FAILED")

    def test_reset_dedicated_funnel(self):
        node = DedicatedNode({})
        with patch.object(node, "cli") as cli:
            node.unpublish()
            cli.assert_called_once_with("funnel", "reset", timeout=15)

if __name__ == "__main__":
    unittest.main()
