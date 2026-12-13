import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
from urllib.error import HTTPError
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from core_reads import supervisor_direct_read, supervisor_read
from admin_reads import admin_read

class SupervisorAccessTests(unittest.TestCase):
    def test_native_fallback_only_for_fixed_reads_and_same_token(self):
        exchange=Mock(side_effect=BridgeError("SUPERVISOR_UPSTREAM_FAILED"))
        direct=Mock(return_value={"version":"2026.12.0"})
        self.assertEqual(supervisor_read("/supervisor/info","synthetic",direct=direct,exchange=exchange),{"version":"2026.12.0"})
        direct.assert_called_once_with("/supervisor/info","synthetic")
        for code in ("PERMISSION_DENIED","AUTHENTICATION_FAILED","INVALID_UPSTREAM_RESPONSE"):
            direct.reset_mock()
            exchange.side_effect=BridgeError(code)
            with self.assertRaisesRegex(BridgeError,code):supervisor_read("/supervisor/info","synthetic",direct=direct,exchange=exchange)
            direct.assert_not_called()
        for path in ("/addons/self/restart","/core/api/hassio_auth","http://example.invalid","/addons?x=1"):
            with self.assertRaisesRegex(BridgeError,"OPERATION_NOT_ALLOWED"):supervisor_read(path,"synthetic",direct=direct,exchange=exchange)
    def test_direct_transport_no_redirect_no_new_credential(self):
        opener=Mock()
        response=io.BytesIO(b'{"result":"ok","data":{"version":"2026.12.0"}}')
        opener.open.return_value=response
        self.assertEqual(supervisor_direct_read("/os/info","synthetic",opener),{"version":"2026.12.0"})
        request=opener.open.call_args.args[0]
        self.assertEqual(request.full_url,"http://supervisor/os/info")
        self.assertEqual(request.get_method(),"GET")
        self.assertEqual(request.get_header("Authorization"),"Bearer synthetic")
        opener.open.side_effect=HTTPError("http://supervisor/os/info",403,"private",{},None)
        with self.assertRaisesRegex(BridgeError,"SUPERVISOR_DIRECT_PERMISSION_REQUIRED"):supervisor_direct_read("/os/info","synthetic",opener)
    def test_probe_never_claims_empty_response_available(self):
        def ws(cmd,args):
            endpoint=args["endpoint"]
            if endpoint=="/os/info":raise BridgeError("PERMISSION_DENIED")
            if endpoint=="/supervisor/info":return {"version":"2026.12.0","token":"synthetic"}
            if endpoint=="/addons":return {"addons":[]}
            return {}
        results=[admin_read({"extended_read":True,"read_scope":"all"},{"dataset":"supervisor_access","category":name},ws=ws) for name in ("supervisor","os","hardware","apps")]
        rows={r["result"]["dataset"]:r["result"] for r in results}
        self.assertEqual(rows["supervisor"]["status"],"available")
        self.assertEqual(rows["os"]["code"],"PERMISSION_DENIED")
        self.assertEqual(rows["hardware"]["status"],"unavailable")
        self.assertEqual(rows["apps"]["status"],"available")
        self.assertNotIn("synthetic",json.dumps(results))
        with self.assertRaises(BridgeError):admin_read({"extended_read":True,"read_scope":"selected"},{"dataset":"supervisor_access"},ws=ws)
