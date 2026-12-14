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
