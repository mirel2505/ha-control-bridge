"""P72 candidate pagination and managed-file request validation."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from config_editor import patch_candidates_page,patch_candidates,patch_digest
from admin_reads import config_projection,admin_read
from managed_files import operation

class Remediation72Tests(unittest.TestCase):
    def test_native_candidate_pages(self):
        raw={"id":"123","alias":"Demo","triggers":[],"actions":[{"delay":"00:01:00","alias":"Pause","enabled":True} for _ in range(25)]}
        rev=patch_digest("automation","123",raw)
        first,p1=patch_candidates_page("automation",raw,0,40)
        second,p2=patch_candidates_page("automation",raw,p1["next_offset"],40)
        self.assertEqual(p1["next_offset"],40)
        self.assertEqual(p2["next_offset"],80)
        third,p3=patch_candidates_page("automation",raw,80,40)
        self.assertIsNone(p3["next_offset"])
        all_items=first["items"]+second["items"]+third["items"]
        self.assertEqual(len(all_items),101)
        self.assertEqual(len({tuple(r["path"]) for r in all_items}),101)
        self.assertEqual(sum(r["kind"]=="structural_action" for r in all_items),25)
        self.assertEqual(first,patch_candidates("automation",raw))
        self.assertFalse(p2["scan_limited"])
        self.assertFalse({tuple(r["path"]) for r in first["items"]}&{tuple(r["path"]) for r in second["items"]})
        out=config_projection("automation_config","123",raw,candidate_args={"offset":40,"catalog_sha256":rev})
        self.assertEqual(out["patch_candidates"],second)
        self.assertEqual(out["candidate_page"],p2)
        routed=admin_read({"extended_read":True,"read_scope":"all","core_reads":True},{"dataset":"automation_config","config_id":"123","offset":40,"catalog_sha256":rev},read=lambda path:raw)
        self.assertEqual(routed["candidate_page"],p2)
        self.assertEqual(routed["patch_candidates"],second)
        with self.assertRaisesRegex(BridgeError,"CATALOG_CHANGED"):
            config_projection("automation_config","123",raw,candidate_args={"offset":40,"catalog_sha256":"0"*64})
    def test_scan_limit_reported_even_when_deep_branch_not_supported(self):
        node={"delay":"00:01:00"}
        for _ in range(4):node={"sequence":[node]}
        out,page=patch_candidates_page("script",{"sequence":[node]})
        self.assertTrue(page["scan_limited"])
        self.assertTrue(out["truncated"])
    def test_invalid_hash_does_not_read_file(self):
        settings={"managed_files":True,"writes_enabled":True,"write_scope":"approved","read_scope":"all"}
        for action in ("edit_file","delete_file","copy_file","rename_file"):
            args={"action":action,"path":"ha_control_managed/demo.yaml","sha256":"bad"}
            if action=="edit_file":args["content"]="demo: 1\n"
            if action in ("copy_file","rename_file"):args["destination"]="ha_control_managed/other.yaml"
            with patch("managed_files.inspect") as inspect:
                with self.assertRaisesRegex(BridgeError,"MANAGED_HASH_INVALID"):operation(settings,args)
                inspect.assert_not_called()
        with patch("managed_files.inspect") as inspect:
            with self.assertRaisesRegex(BridgeError,"MANAGED_PATH_NOT_ALLOWED"):
                operation(settings,{"action":"delete_file","path":"outside.yaml","sha256":"bad"})
            inspect.assert_not_called()
if __name__=="__main__":unittest.main()
