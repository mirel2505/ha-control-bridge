import sys
import unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import backup_operations as b
import metadata_editor as m
class ExtendedAdminTests(unittest.TestCase):
    def test_partial_exact_selection(self):
        id="a"*32
        op=b.parse({"action":"backup_partial","target":"local","configuration":'{"homeassistant":true,"apps":["demo"],"folders":["share"]}'})
        date=datetime.now(timezone.utc)
        record={"slug":"demo_backup","name":"HA Control "+id,"type":"partial","date":date.isoformat(),"protected":False,"size_bytes":123,"location":None,"locations":[None],"homeassistant":"2026.12.1","addons":[{"slug":"demo","version":"1.0"}],"folders":["share"]}
        calls=[]
        def ws(cmd,args):
            calls.append(args)
            route=args["endpoint"]
            if route=="/core/info":return {"version":"2026.12.1"}
            if route=="/addons/demo/info":return {"slug":"demo","version":"1.0","state":"started"}
            if route=="/backups/new/partial":return {"slug":"demo_backup"}
            if route=="/backups/demo_backup/info":return dict(record)
            raise AssertionError(route)
        prior=b.inspect(op,ws);receipts=[]
        stage,out=b.dispatch(op,prior,id,ws,receipts.append,lambda f:f(),date)
        self.assertEqual(stage,"done")
        self.assertEqual(out["folders"],["share"])
        self.assertEqual(receipts,[{"accepted":True,"backup":"demo_backup"}])
        record["folders"]=["media"]
        with self.assertRaises(BridgeError):b.verify(op,prior,id,receipts[0],ws,date-timedelta(seconds=60),date+timedelta(seconds=60))
    def test_area_references_and_label_style(self):
        desired={"temperature_entity_id":"sensor.room","humidity_entity_id":None,"occupancy_entity_id":None}
        self.assertEqual(m.normalize("area_sensors","room",desired),desired)
        def ws(cmd,args):return {"entity_id":args["entity_id"],"disabled_by":None,"original_device_class":"temperature"}
        m.validate_references("area_sensors",desired,ws)
        with self.assertRaises(BridgeError):m.validate_references("area_sensors",{**desired,"humidity_entity_id":"sensor.room"},ws)
        self.assertEqual(m.normalize("label_style","room",{"color":"#12AB34","description":None}),{"color":"#12AB34","description":None})
