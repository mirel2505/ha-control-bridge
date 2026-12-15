"""Repeated reads must see source changes; no real installation is contacted."""
import sys
import unittest
import json
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from admin_reads import admin_read,PRIMARY,REVISION_DATASETS,ADMIN_COMMANDS
from extended_read import inventory_page

SETTINGS={"extended_read":True,"read_scope":"all","entities":[]}
class DynamicCatalogRefreshTests(unittest.TestCase):
    def assert_drift(self,args,read,mutate):
        first=read(args)
        mutate()
        fresh=read(args)
        self.assertNotEqual(first["catalog_sha256"],fresh["catalog_sha256"])
        self.assertNotEqual(first["items"],fresh["items"])
        with self.assertRaisesRegex(BridgeError,"CATALOG_CHANGED"):
            read({**args,"catalog_sha256":first["catalog_sha256"]})
        self.assertEqual(read({**args,"catalog_sha256":fresh["catalog_sha256"]}),fresh)
        return first,fresh
    def test_runtime_new_domain_and_removal(self):
        rows=[{"entity_id":"sensor.base"}]
        read=Mock(side_effect=lambda path:rows)
        args={"limit":100}
        old,new=self.assert_drift(args,lambda a:inventory_page(SETTINGS,a,read),
                                  lambda:rows.append({"entity_id":"fixture2.new"}))
        self.assertIn("fixture2.new",new["items"])
        self.assertEqual(inventory_page(SETTINGS,{"domain":"fixture2"},read)["items"],["fixture2.new"])
        rows.pop()
        self.assertEqual(inventory_page(SETTINGS,args,read)["catalog_sha256"],old["catalog_sha256"])
        self.assertTrue(all(call.args==("states",) for call in read.call_args_list))
    def test_registry_catalogs_refetch_after_baseline(self):
        for dataset,key in PRIMARY.items():
            if dataset=="apps":continue
            with self.subTest(dataset=dataset):
                one={key:"sensor.fixture2_one" if dataset=="entities" else "fixture2_one","name":"Fixture One"}
                two={key:"sensor.fixture2_two" if dataset=="entities" else "fixture2_two","name":"Fixture Two"}
                rows=[one]
                ws=Mock(side_effect=lambda command,args:rows)
                args={"dataset":dataset,"limit":100,**({"include_catalog_sha256":True} if dataset in REVISION_DATASETS else {})}
                old,new=self.assert_drift(args,lambda a:admin_read(SETTINGS,a,ws),lambda:rows.append(two))
                self.assertEqual(new["total"],2)
                rows.pop()
                self.assertEqual(admin_read(SETTINGS,args,ws)["catalog_sha256"],old["catalog_sha256"])
                self.assertTrue(all(call.args==(ADMIN_COMMANDS[dataset],{}) for call in ws.call_args_list))
    def test_custom_resource_and_integration_descriptions_refetch(self):
        rows=[{"url":"/local/base.js","type":"module"}]
        ws=Mock(side_effect=lambda command,args:rows)
        args={"dataset":"dashboard_resources"}
        old,new=self.assert_drift(args,lambda a:admin_read(SETTINGS,a,ws),lambda:rows.append({"url":"/hacsfiles/future-card/main.js?fixture=private-value","type":"module"}))
        self.assertIn("future-card",[r["package"] for r in new["items"]])
        self.assertNotIn("private-value",json.dumps(new))
        self.assertFalse(new["frontend_load_verified"])
        rows.pop()
        self.assertEqual(admin_read(SETTINGS,args,ws)["catalog_sha256"],old["catalog_sha256"])
        source={"core":{"integration":{},"helper":{}},"custom":{"integration":{},"helper":{}}}
        ws=Mock(side_effect=lambda command,args:source)
        args={"dataset":"integration_catalog","query":"fixture2"}
        old,new=self.assert_drift(args,lambda a:admin_read(SETTINGS,a,ws),lambda:source["custom"]["integration"].update({"fixture2":{"integration_type":"hub","config_flow":True,"name":"Fixture2","categories":["hub"]}}))
        self.assertEqual(new["items"],[{"domain":"fixture2","name":"Fixture2","categories":["hub"]}])
        source["custom"]["integration"].clear()
        self.assertEqual(admin_read(SETTINGS,args,ws)["catalog_sha256"],old["catalog_sha256"])
    def test_new_native_service_visible_without_grant(self):
        rows=[]
        read=Mock(side_effect=lambda path:rows)
        args={"dataset":"action_search","query":"fixture2"}
        old,new=self.assert_drift(args,lambda a:admin_read(SETTINGS,a,read=read),lambda:rows.append({"domain":"fixture2","services":{"example":{"name":"Fixture2 Example","fields":{}}}}))
        self.assertEqual(new["items"][0]["action"],"fixture2.example")
        self.assertEqual(new["scope"],"service_metadata_only")
        rows.clear()
        self.assertEqual(admin_read(SETTINGS,args,read=read)["catalog_sha256"],old["catalog_sha256"])
