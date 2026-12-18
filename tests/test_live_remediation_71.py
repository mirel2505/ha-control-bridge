"""P71 synthetic native helper identity and repeated-log regressions."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from helper_operations import helper_object_id,parse,inspect,verify,fingerprint
from admin_reads import admin_read,system_log,log_occurrence_summary

class Remediation71Tests(unittest.TestCase):
    def test_typed_segmented_helper_identity(self):
        slug="heating_circuit_return_temperature_demo"
        self.assertGreaterEqual(len(slug),36)
        self.assertTrue(helper_object_id(slug))
        for bad in (None,"a"*36,"demo_token_long_segmented_identifier","demo_wifi_key_config","demo_"+"a"*36,"demo/normal","demo\n","a"*121):
            self.assertFalse(helper_object_id(bad))
        original={"name":"Demo","min":0,"max":100,"step":1,"mode":"box"}
        op=parse({"action":"helper_update","target":"input_number."+slug,"configuration":'{"name":"Demo","min":0,"max":120,"step":1,"mode":"box"}'})
        ws=Mock(return_value=[{"id":slug,**original}])
        prior=inspect(op,ws)
        self.assertEqual(prior,{"id":slug,"configuration":original,"collection":fingerprint({})})
        observed={**original,"max":120}
        ws.return_value=[{"id":slug,**observed}]
        self.assertEqual(verify(op,prior,{"id":slug},ws),{"id":slug,"exists":True,"configuration":observed,"collection":fingerprint({})})
        for bad in ("a"*36,"demo_wifi_key_config","demo/"+"abc","demo_"+"a"*36):
            with self.assertRaises(BridgeError):parse({**op,"target":"input_number."+bad})
        data=admin_read({"extended_read":True,"read_scope":"all"},{"dataset":"helper_configs","helper_type":"input_number"},Mock(return_value=[{"id":slug,**original}]))
        self.assertEqual(data["items"][0]["update_candidate_status"],"validated")
    def test_log_occurrences_cover_all_matches_not_only_page(self):
        row={"name":"homeassistant.demo","level":"ERROR","count":80,"timestamp":1700000000,"first_occurred":1699999999}
        rows=[row,{**row,"name":"homeassistant.other","count":5},{**row,"level":"WARNING","count":2},{**row,"name":"token_hidden","count":100}]
        v=system_log({},Mock(return_value=rows),0,1)
        self.assertEqual(v["total"],3)
        counts=v["occurrence_summary"]["exception_kind_counts"]
        self.assertEqual(counts["none"],3);self.assertEqual(sum(counts.values()),3)
        self.assertEqual({k:x for k,x in v["occurrence_summary"].items() if k!="exception_kind_counts"},{"scope":"filtered_log_matches","matched_rows":3,"severity_occurrences":{"warning":2,"error":85,"critical":0},"total_occurrences":87,"repeated_rows":3,"exception_rows":0,"cause_confirmed":False,"complete":False})
        filtered=system_log({"level":"error"},Mock(return_value=rows),0,1)
        self.assertEqual(filtered["occurrence_summary"]["total_occurrences"],85)
        self.assertEqual(system_log({},Mock(return_value=[]),0,1)["occurrence_summary"]["total_occurrences"],0)
        self.assertIsNone(log_occurrence_summary([{"level":"error","count":2**53-1,"has_exception":False},{"level":"warning","count":1,"has_exception":False}]))

if __name__=="__main__":unittest.main()
