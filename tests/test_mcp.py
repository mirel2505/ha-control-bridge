import json
import sys
import threading
import unittest
from pathlib import Path
from http.client import HTTPConnection
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ha_control_bridge"))
import mcp_server as m

# Synthetic test credential only, never a production secret.
TOKEN = "test_" + "x" * 45
RAW = {"remote_enabled": True, "remote_provider": "tailscale",
       "remote_token": TOKEN, "remote_host": "bridge.example.ts.net",
       "remote_entities": ["sensor.test"]}

class MCPTests(unittest.TestCase):
    def test_default_disabled(self):
        self.assertFalse(m.validate_settings({})["enabled"])

    def test_invalid_settings_fail_closed(self):
        for changes in ({"remote_token": "short"}, {"remote_entities": []},
                        {"remote_host": "example.com"}, {"remote_entities": ["switch.a"]},
                        {"remote_provider": "unknown"}):
            self.assertFalse(m.validate_settings(RAW | changes)["enabled"])

    def test_authentication(self):
        s = m.validate_settings(RAW)
        self.assertTrue(m.authorized(s, "Bearer " + TOKEN, RAW["remote_host"], None))
        self.assertFalse(m.authorized(s, "Bearer incorrect", RAW["remote_host"], None))
        self.assertFalse(m.authorized(s, "Bearer " + TOKEN, "wrong.example", None))
        self.assertFalse(m.authorized(s, "Bearer " + TOKEN, RAW["remote_host"], "https://example.org"))

    def test_tool_allowlist(self):
        s = m.validate_settings(RAW)
        call = {"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"bridge_get_state","arguments":{"entity_id":"sensor.other"}}}
        result = m.dispatch(call, s, state_reader=lambda _: self.fail("forbidden access"))
        self.assertTrue(result["result"]["isError"])
        call["params"]["arguments"]["entity_id"] = "sensor.test"
        result = m.dispatch(call, s, state_reader=lambda _: {"state":"3"})
        self.assertFalse(result["result"]["isError"])

    def test_no_write_tool(self):
        self.assertEqual(len(m.definitions()), 3)
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in m.definitions()))

    def test_notification(self):
        self.assertIsNone(m.dispatch({"jsonrpc":"2.0","method":"notifications/initialized"}, m.validate_settings(RAW)))

    def test_http_transport(self):
        server = m.RemoteServer(("127.0.0.1", 0), m.validate_settings(RAW))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def request(method, path="/mcp", auth=True, origin=None, data=None):
            headers = {"Host": RAW["remote_host"], "Content-Type":"application/json",
                       "Accept":"application/json, text/event-stream"}
            if auth:
                headers["Authorization"] = "Bearer " + TOKEN
            if origin:
                headers["Origin"] = origin
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                conn.request(method, path, body=json.dumps(data) if data is not None else None, headers=headers)
                resp = conn.getresponse()
                return resp.status, resp.read()
            finally:
                conn.close()
        try:
            init = {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":m.PROTOCOL}}
            self.assertEqual(request("POST", auth=False, data=init)[0], 403)
            self.assertEqual(request("POST", origin="https://evil.example", data=init)[0], 403)
            self.assertEqual(request("POST", path="/", data=init)[0], 404)
            code, body = request("POST", data=init)
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(body)["result"]["protocolVersion"], m.PROTOCOL)
            self.assertEqual(request("GET")[0], 405)
            self.assertEqual(request("POST", data={"jsonrpc":"2.0","method":"notifications/initialized"})[0], 202)
            code, body = request("POST", data={"jsonrpc":"2.0","id":2,"method":"tools/list"})
            self.assertEqual(len(json.loads(body)["result"]["tools"]), 3)
            self.assertEqual(code, 200)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)

    def test_exact_yaml_capability_matches_advertised_scoped_read(self):
        base=RAW|{"remote_extended_read":True,"remote_read_scope":"all","remote_yaml_files":["ha_control_test.yaml"],"remote_write_scope":"approved"}
        call={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"bridge_read_capabilities","arguments":{}}}
        for changes,expected in (
            ({},False),
            ({"remote_yaml_raw_read_files":["ha_control_test.yaml"]},True),
            ({"remote_writes_enabled":True,"remote_yaml_write_files":["ha_control_test.yaml"]},True),
            ({"remote_writes_enabled":True,"remote_managed_files_enabled":True,"remote_yaml_files":[]},True),
            ({"remote_writes_enabled":False,"remote_managed_files_enabled":True},False),
        ):
            settings=m.validate_settings(base|changes)
            self.assertTrue(settings["enabled"])
            data=json.loads(m.dispatch(call,settings)["result"]["content"][0]["text"])
            self.assertIs(data["yaml_exact_read"],expected)
            self.assertIs(data["yaml_raw"],False)
            self.assertEqual(expected,"bridge_yaml_read_exact" in {x["name"] for x in m.definitions(settings)})

if __name__ == "__main__":
    unittest.main()
