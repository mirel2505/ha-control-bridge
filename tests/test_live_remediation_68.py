"""P68 diagnostics regression: synthetic, no native HA or network."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from system_operations import repository_name_reason,marketplace_catalog
from admin_reads import admin_read,system_log,backup_size_evidence

class Remediation68Tests(unittest.TestCase):
    def test_marketplace_rejected_names_classified_without_disclosure(self):
        names=[None,"","bad shape","demo/token","demo/"+"a"*40,"demo/normal"]
        expected=["missing","missing","shape","sensitive_filter","opaque_filter","accepted"]
        self.assertEqual([repository_name_reason(v) for v in names],expected)
        raw=[{"id":str(i+1),"full_name":name,"category":"integration","domain":"demo","installed":False,"can_install":True,"custom":False,"installed_version":"","available_version":"1.0"} for i,name in enumerate(names)]
        rows,summary=marketplace_catalog(Mock(return_value=raw),with_summary=True,with_diagnostics=True)
        self.assertEqual(len(rows),1)
        self.assertEqual(summary["repository_name_rejections"],{"missing":2,"shape":1,"sensitive_filter":1,"opaque_filter":1})
        self.assertEqual(summary["metadata_coverage"]["unsupported_fields"]["repository_name"],{"missing":2,"invalid":3})
    def test_log_coverage_distinguishes_filtered_from_empty(self):
        row={"name":"homeassistant.demo","level":"ERROR","count":1,"timestamp":1700000000,"first_occurred":1699999999}
        rows=[row,{**row,"name":"token_hidden"},{**row,"level":"WARNING"}]
        out=system_log({"level":"error"},Mock(return_value=rows),0,1)
        self.assertEqual(out["log_coverage"],{"source_rows":3,"filtered_name":1,"filter_mismatch":1,"matched_rows":1,"cause_confirmed":False,"complete":False})
        empty=system_log({},Mock(return_value=[]),0,1)
        self.assertEqual(empty["log_coverage"]["source_rows"],0)
    def test_helper_candidate_status(self):
        settings={"extended_read":True,"read_scope":"all","core_reads":True}
        row={"id":"demo","name":"Demo","minimum":0,"maximum":10,"initial":1,"step":1,"restore":True}
        def status(r):
            return admin_read(settings,{"dataset":"helper_configs","helper_type":"counter"},Mock(return_value=[r]))["items"][0]
        self.assertEqual(status(row)["update_candidate_status"],"validated")
        self.assertEqual(status({**row,"unknown":True})["update_candidate_status"],"configuration_unsupported")
        self.assertIsNone(status({**row,"unknown":True})["update_candidate"])
    def test_backup_sizes_do_not_infer_archive_validity(self):
        self.assertEqual(backup_size_evidence({"size_bytes":10}),(10,"reported_native_size"))
        self.assertEqual(backup_size_evidence({"agents":{"a":{"size":10},"b":{"size":10}}}),(10,"reported_destinations_agree"))
        for row in ({},{ "size_bytes":True},{"agents":{}},{"agents":{"a":{"size":10},"b":{}}},{"agents":{"a":{"size":10},"b":{"size":20}}},{"agents":{"a":{"size":10},"b":False}},{"size_bytes":11,"agents":{"a":{"size":10}}}):
            self.assertEqual(backup_size_evidence(row),(None,"unverified"))

if __name__=="__main__":unittest.main()
