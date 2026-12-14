import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import metadata_editor as m

class RelationshipTests(unittest.TestCase):
    def test_exact_area_links_update_and_inverse_preserve_unrelated_metadata(self):
        row={"area_id":"living","name":"Living","icon":"mdi:home","labels":["old"],"aliases":["Room"],"floor_id":"ground"}
        writes=[]
        def ws(cmd,args):
            if cmd=="config/area_registry/list":return [dict(row)]
            if cmd=="config/label_registry/list":return [{"label_id":"old"},{"label_id":"new"}]
            if cmd=="config/floor_registry/list":return [{"floor_id":"ground"},{"floor_id":"upper"}]
            if cmd=="config/area_registry/update":
                writes.append(dict(args));row.update(args);return dict(row)
            raise AssertionError(cmd)
        old=m.read("area_links","living",ws)
        new={"labels":["new"],"aliases":["Room","Living room"],"floor_id":"upper"}
        after=m.update("area_links","living",old,new,ws)
        self.assertEqual(after,m.normalize("area_links","living",new))
        self.assertEqual(row["name"],"Living")
        self.assertEqual(row["icon"],"mdi:home")
        self.assertEqual(m.update("area_links","living",after,old,ws),old)
        self.assertEqual(len(writes),2)
        with self.assertRaisesRegex(BridgeError,"REGISTRY_ID_UNVERIFIED"):m.update("area_links","living",old,{**new,"floor_id":"missing"},ws)
        self.assertEqual(len(writes),2)

    def test_entity_aliases_and_device_labels_are_exact_and_bounded(self):
        val={"labels":["b","a"],"aliases":["Room",None],"hidden_by":None}
        self.assertEqual(m.normalize("entity_links","sensor.demo",val),{"labels":["a","b"],"aliases":[None,"Room"],"hidden_by":None})
        for v in ({**val,"hidden_by":"integration"},{**val,"labels":["a","a"]},{**val,"aliases":[" Room"]},{**val,"labels":["password"]},{**val,"entity_id":"sensor.other"}):
            with self.assertRaises(BridgeError):m.normalize("entity_links","sensor.demo",v)
        self.assertEqual(m.normalize("device_links","fixture",{"labels":[]}),{"labels":[]})
