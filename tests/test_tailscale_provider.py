import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ha_control_bridge"))
from tailscale_provider import node_host, validate_node, TunnelError, command_env, DedicatedNode, classify_cli_failure
from main import managed, resolve_managed_settings, run_remote, retryable_tunnel_error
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

    def test_retry_classification_is_fail_closed(self):
        for code in ("TAILSCALE_STATUS_TIMEOUT","TAILSCALE_CONNECTION_LOST","TAILSCALE_UP_NETWORK_OR_SOCKET_ERROR"):
            self.assertTrue(retryable_tunnel_error(code))
        for code in ("TAILSCALE_HOST_CHANGED","TAILSCALE_UP_AUTH_KEY_REJECTED","TAILSCALE_FUNNEL_POLICY_OR_FEATURE_DENIED","TAILSCALE_DEVICE_APPROVAL_REQUIRED","INVALID_TAILSCALE_HOSTNAME"):
            self.assertFalse(retryable_tunnel_error(code))
    def test_retry_backoff_preserves_identity_without_mutating_original(self):
        raw={"remote_provider":"tailscale","tailscale_managed":True,"remote_host":""}
        stop=Mock();stop.is_set.return_value=False;stop.wait.return_value=False
        seen=[]
        def attempt(pinned,*_):
            seen.append(pinned["remote_host"])
            pinned["remote_host"]="bridge.example.ts.net"
            return len(seen)<4
        with patch("main.run_remote_once",side_effect=attempt):
            run_remote(raw,stop)
        self.assertEqual(seen,["","bridge.example.ts.net","bridge.example.ts.net","bridge.example.ts.net"])
        self.assertEqual([x.args[0] for x in stop.wait.call_args_list],[5,10,20])
        self.assertEqual(raw["remote_host"],"")
    def test_external_proxy_is_not_automatically_restarted(self):
        stop=Mock();stop.is_set.return_value=False
        with patch("main.run_remote_once",return_value=True) as attempt:
            run_remote({"remote_provider":"custom_https"},stop)
        attempt.assert_called_once()
        stop.wait.assert_not_called()

    def test_reset_dedicated_funnel(self):
        node = DedicatedNode({})
        with patch.object(node, "cli") as cli:
            node.unpublish()
            cli.assert_called_once_with("funnel", "reset", timeout=15)

if __name__ == "__main__":
    unittest.main()
