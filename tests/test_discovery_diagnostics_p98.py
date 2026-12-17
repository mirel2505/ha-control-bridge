"""P98 filtered marketplace discovery and exception taxonomy."""
import json,sys,unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from system_operations import marketplace_catalog
from admin_reads import log_exception_kind,system_log

class Diagnostics98(unittest.TestCase):
    def test_log_terminal_class_only(self):
        for value,kind in [
            (None,"none"),("","none"),("Traceback (most recent call last):\n  File \"/private/file.py\"\nTimeoutError: private", "timeout"),
            ("aiohttp.client_exceptions.ClientConnectorError: private", "connection_error"),
            ("jinja2.exceptions.UndefinedError: private", "template_error"),
            ("CustomError: private", "unknown"),({"private":"data"},"unknown"),
            ("TimeoutError: message\ncontinued private text", "unknown")]:
            self.assertEqual(log_exception_kind(value),kind)
        base={"name":"homeassistant.demo","level":"ERROR","count":2,"timestamp":1700000000,"first_occurred":1699999999}
        rows=[{**base,"exception":"TimeoutError: private"},{**base,"exception":"UnknownError: private"},base]
        out=system_log({},Mock(return_value=rows),0,3)
        self.assertEqual([x["exception_kind"] for x in out["items"]],["timeout","unknown","none"])
        counts=out["occurrence_summary"]["exception_kind_counts"]
        self.assertEqual(sum(counts.values()),3)
        self.assertEqual(counts["timeout"],1)
        self.assertEqual(counts["unknown"],1)
        self.assertNotIn("private",json.dumps(out))
    def test_marketplace_redacted_names(self):
        base={"category":"integration","domain":"demo","installed":False,"can_install":True,"custom":False,"installed_version":"","available_version":"1.0"}
        names=[None,"","bad shape","demo/token","demo/"+"a"*40,"demo/normal"]
        rows=[{**base,"id":str(i+1),"full_name":name} for i,name in enumerate(names)]
        rows.extend([{**base,"id":"7","full_name":None,"domain":"ha_control"},{**base,"id":"8","full_name":"ha-control invalid"},{**base,"id":"9","full_name":None,"domain":None}])
        strict,summary=marketplace_catalog(Mock(return_value=rows),with_summary=True,with_diagnostics=True,with_metadata_only=True)
        self.assertEqual([x["id"] for x in strict],["6"])
        redacted=summary["metadata_only_rows"]
        self.assertEqual([x["id"] for x in redacted],["1","2","3","4","5"])
        self.assertTrue(all(x["full_name"] is None and x["metadata_status"]=="repository_name_filtered" and x["action_eligible"] is False for x in redacted))
        self.assertNotIn("demo/token",json.dumps(summary))
