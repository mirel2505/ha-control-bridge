import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from system_operations import marketplace_catalog, marketplace_state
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
