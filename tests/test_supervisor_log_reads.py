import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
from datetime import datetime,timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from supervisor_log_reads import read_log_sample,fetch_log

NOW=datetime(2026,12,9,10,tzinfo=timezone.utc)
class SupervisorLogTests(unittest.TestCase):
    def test_fixed_source_and_sample_no_message(self):
        fetch=Mock(return_value="2026-12-09 09:59:00.000+00:00 ERROR private-value\ncontinuation private-value\n2026-12-09 09:59:01.000+00:00 INFO private-value\n")
        result=read_log_sample({"dataset":"supervisor_log_sample","source":["core"],"level":"error"},Mock(),fetch,NOW)
        self.assertEqual(result["result"],[{"timestamp":"2026-12-09T09:59:00.000Z","level":"error"}])
        self.assertEqual(result["unparsed_lines"],1)
        self.assertFalse(result["complete"])
        self.assertNotIn("private-value",str(result))
        for args in ({"source":["../config"]},{"source":["core","host"]},{"contains":"secret"},{"start_time":"2026-12-07T10:00:00Z"}):
            with self.assertRaises(BridgeError):read_log_sample({"dataset":"supervisor_log_sample",**args},Mock(),fetch,NOW)
    def test_app_must_be_installed(self):
        ws=Mock(return_value={"result":"ok","data":{"addons":[{"slug":"demo_app"}]}})
        fetch=Mock(return_value="2026-12-09 09:59:00.000+00:00 private-value")
        r=read_log_sample({"dataset":"supervisor_log_sample","source":["app:demo_app"]},ws,fetch,NOW)
        self.assertEqual(r["result"][0]["level"],None)
        self.assertEqual(ws.call_args.args,("supervisor/api",{"endpoint":"/addons","method":"get"}))
        with self.assertRaisesRegex(BridgeError,"NOT_FOUND"):read_log_sample({"dataset":"supervisor_log_sample","source":["app:other"]},ws,fetch,NOW)
    def test_transport_fixed_get_range_and_no_redirect(self):
        response=Mock();response.headers={"Content-Type":"text/plain"};response.read.side_effect=[b"sample",b""]
        opener=Mock();opener.open.return_value.__enter__=Mock(return_value=response);opener.open.return_value.__exit__=Mock(return_value=False)
        self.assertEqual(fetch_log("core",NOW,NOW,token="synthetic",opener=opener),"sample")
        req=opener.open.call_args.args[0]
        self.assertTrue(req.full_url=="http://supervisor/core/logs?format=timestamp&no_colors=1")
        self.assertEqual(req.get_method(),"GET")
        self.assertTrue(req.get_header("Range").startswith("realtime="))
        self.assertEqual(req.get_header("Authorization"),"Bearer synthetic")

    def test_level_filter_not_claimed_for_unknown_severity_source(self):
        with self.assertRaises(BridgeError):read_log_sample({"dataset":"supervisor_log_sample","source":["host"],"level":"error"},Mock(),Mock(),NOW)

    def test_sample_coverage_distinguishes_empty_window_and_filter(self):
        def sample(body,**args):
            return read_log_sample({"dataset":"supervisor_log_sample","source":["core"],**args},Mock(),Mock(return_value=body),NOW)
        lines="2026-12-09 09:59:00+00:00 ERROR private-value\n2026-12-09 09:59:01+00:00 INFO private-value\n2026-12-09 08:00:00+00:00 ERROR private-value\ncontinuation\n"
        r=sample(lines,level="error",limit=1)
        self.assertEqual(r["sample_coverage"],{"in_window_lines":2,"outside_window_lines":1,"matched_lines":1,"severity_counts":{"debug":0,"info":1,"warning":0,"error":1,"critical":0,"unknown":0},"reason":"records_returned"})
        self.assertEqual(r["scanned_lines"],4)
        self.assertFalse(r["output_limited"])
        for body,reason in (("","empty_sample"),("continuation","no_parseable_records"),("2026-12-09 08:00:00+00:00 ERROR private-value","outside_window"),("2026-12-09 09:59:00+00:00 INFO private-value","level_not_matched")):
            result=sample(body,level="error")
            self.assertEqual(result["sample_coverage"]["reason"],reason)
            self.assertEqual(result["sample_coverage"]["matched_lines"],0)
            self.assertFalse(result["complete"])
        r=sample(lines,limit=1)
        self.assertTrue(r["output_limited"])
        self.assertEqual(r["sample_coverage"]["matched_lines"],2)
        self.assertNotIn("private-value",str(r))
