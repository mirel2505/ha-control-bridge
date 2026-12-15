import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from system_operations import marketplace_catalog, marketplace_state, app_store_catalog, app_store_state
class MarketplaceCatalogTests(unittest.TestCase):
    def test_partial_catalog_and_ambiguous_identity(self):
        row={"id":"123","full_name":"demo/integration","domain":"demo","category":"integration","installed":False,"can_install":True,"custom":False,"installed_version":"","available_version":"1.0"}
        source=[row,{**row,"id":"456","full_name":"demo/"+"x"*36},{**row,"id":"789"},{**row,"id":"789"},{**row,"id":"012","domain":"ha_control"},{**row,"id":None},{**row,"id":"345","can_install":None}]
        ws=Mock(return_value=source)
        rows,summary=marketplace_catalog(ws,with_summary=True)
        self.assertEqual([x["id"] for x in rows],["123"])
        self.assertEqual(summary,{"source_total":7,"omitted":{"unsupported_identity":1,"duplicate_identity":2,"protected":1,"unsupported_metadata":2}})
        for target in ("456","789","012","345"):
            with self.assertRaisesRegex(BridgeError,"MARKETPLACE_REPOSITORY_UNVERIFIED"):marketplace_state(target,ws)
        self.assertEqual(marketplace_state("123",ws),rows[0])
        with self.assertRaisesRegex(BridgeError,"INVALID_UPSTREAM_RESPONSE"):marketplace_catalog(Mock(return_value={}))


    def test_metadata_diagnostics_do_not_expand_eligibility(self):
        row={"id":"123","full_name":"demo/integration","domain":"demo","category":"integration","installed":False,"can_install":True,"custom":False,"installed_version":"","available_version":"1.0"}
        data=[row,{**row,"id":"124","domain":None},{**row,"id":"125","can_install":"yes"},{**row,"id":"126","available_version":None},{**row,"id":"127","full_name":"bad name"}]
        ws=Mock(return_value=data)
        rows,summary=marketplace_catalog(ws,with_summary=True,with_diagnostics=True)
        self.assertEqual(rows,marketplace_catalog(ws))
        self.assertEqual(summary["omitted"]["unsupported_metadata"],4)
        counts=summary["metadata_coverage"]["unsupported_fields"]
        self.assertEqual(counts["domain"],{"missing":1,"invalid":0})
        self.assertEqual(counts["flags"],{"missing":0,"invalid":1})
        self.assertEqual(counts["available_version"],{"missing":1,"invalid":0})
        self.assertEqual(counts["repository_name"],{"missing":0,"invalid":1})
        self.assertEqual(summary["metadata_coverage"]["eligible_missing_version"],{"installed_version":1,"available_version":0})
        self.assertFalse(summary["metadata_coverage"]["authorization_verified"])
        self.assertNotIn("metadata_coverage",marketplace_catalog(ws,with_summary=True)[1])
        for bad in data[1:]:
            with self.assertRaisesRegex(BridgeError,"MARKETPLACE_REPOSITORY_UNVERIFIED"):marketplace_state(bad["id"],ws)


    def test_app_store_metadata_diagnostics_preserve_strict_eligibility(self):
        row={"slug":"demo","repository":"core","version":None,"version_latest":"1.0","installed":False,"available":True}
        bad=[{**row,"slug":"missing_repo","repository":None},{**row,"slug":"bad_flags","available":"yes"},{**row,"slug":"missing_version","version_latest":""},{**row,"slug":"bad_installed","installed":True,"version":"invalid version"}]
        ws=Mock(return_value={"result":"ok","data":{"addons":[row,*bad]}})
        rows,summary=app_store_catalog(ws,with_summary=True,with_diagnostics=True)
        self.assertEqual(rows,app_store_catalog(ws))
        self.assertEqual(summary["omitted"]["unsupported_metadata"],4)
        counts=summary["metadata_coverage"]["unsupported_fields"]
        self.assertEqual(counts["repository"],{"missing":1,"invalid":0})
        self.assertEqual(counts["available_version"],{"missing":1,"invalid":0})
        self.assertEqual(counts["flags"],{"missing":0,"invalid":1})
        self.assertEqual(counts["installed_version"],{"missing":0,"invalid":1})
        self.assertEqual(summary["metadata_coverage"]["eligible_missing_version"],{"version":1,"version_latest":0})
        self.assertFalse(summary["metadata_coverage"]["authorization_verified"])
        self.assertNotIn("metadata_coverage",app_store_catalog(ws,with_summary=True)[1])
        for item in bad:
            with self.assertRaisesRegex(BridgeError,"APP_STORE_UNVERIFIED"):app_store_state(item["slug"],ws)

    def test_unresolved_domain_read_only_projection(self):
        row={"id":"123","full_name":"demo/integration","domain":"demo","category":"integration","installed":False,"can_install":True,"custom":False,"installed_version":"","available_version":"1.0"}
        candidates=[{**row,"id":"124","domain":None},{**row,"id":"125","domain":None,"installed":True},
                    {**row,"id":"126","domain":None,"full_name":"demo/ha-control"},
                    {**row,"id":"127","domain":None,"can_install":None},
                    {**row,"id":"128","domain":None,"available_version":None},
                    {**row,"id":"129","domain":None},{**row,"id":"129","domain":None},
                    {k:v for k,v in {**row,"id":"130"}.items() if k!="domain"},
                    {**row,"id":"131","domain":""}]
        ws=Mock(return_value=[row,*candidates])
        rows,summary=marketplace_catalog(ws,with_summary=True,with_diagnostics=True,with_metadata_only=True)
        strict,legacy=marketplace_catalog(ws,with_summary=True,with_diagnostics=True)
        self.assertEqual(rows,strict)
        self.assertEqual(summary.pop("metadata_only_rows"),[{"id":"124","full_name":"demo/integration","domain":None,"metadata_status":"domain_unresolved","action_eligible":False}])
        self.assertEqual(summary,legacy)
        for candidate in candidates:
            with self.assertRaisesRegex(BridgeError,"MARKETPLACE_REPOSITORY_UNVERIFIED"):
                marketplace_state(candidate["id"],ws)

    def test_native_commit_references_and_placeholder_identity_stay_read_only(self):
        row={"id":"123","full_name":"demo/integration","domain":"demo","category":"integration","installed":False,"can_install":True,"custom":False,"installed_version":"","available_version":"1.0"}
        commit="a"*40
        cases=[{**row,"id":"124","available_version":commit},
               {**row,"id":"125","installed":True,"installed_version":commit},
               {**row,"id":"126","available_version":commit,"domain":None},
               {**row,"id":"127","available_version":"x"*40},
               {**row,"id":"128","available_version":commit,"installed_version":None},
               {**row,"id":"129","available_version":commit,"domain":"ha_control"},
               {**row,"id":"0"}]
        ws=Mock(return_value=[row,*cases])
        rows,summary=marketplace_catalog(ws,with_summary=True,with_diagnostics=True,with_metadata_only=True)
        self.assertEqual([x["id"] for x in rows],["123"])
        partial=summary["metadata_only_rows"]
        self.assertEqual([(x["id"],x["metadata_status"]) for x in partial],[("124","commit_reference"),("125","commit_reference"),("126","domain_unresolved")])
        self.assertTrue(all(x["action_eligible"] is False for x in partial))
        self.assertNotIn(commit,str(partial))
        self.assertEqual(summary["omitted"]["unsupported_identity"],1)
        for candidate in cases:
            with self.assertRaisesRegex(BridgeError,"MARKETPLACE_REPOSITORY_UNVERIFIED"):
                marketplace_state(candidate["id"],ws)
