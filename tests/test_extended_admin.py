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
        record={"slug":"demo_backup","name":"HA Control "+id,"type":"partial","date":date.isoformat(),"protected":False,"size_bytes":123,"location":None,"locations":[None],"location_attributes":{".local":{"size_bytes":123,"protected":False}},"homeassistant_exclude_database":False,"homeassistant":"2026.12.1","addons":[{"slug":"demo","version":"1.0"}],"folders":["share"]}
        calls=[]
        def ws(cmd,args):
            calls.append(args)
            route=args["endpoint"]
            if route=="/core/info":return {"version":"2026.12.1"}
            if route=="/addons/demo/info":return {"slug":"demo","version":"1.0","state":"started"}
            if route=="/backups/new/partial":
                self.assertEqual(args["data"],{"name":"HA Control "+id,"homeassistant":True,"homeassistant_exclude_database":False,"addons":["demo"],"folders":["share"],"background":False,"location":[None]})
                return {"slug":"demo_backup"}
            if route=="/backups/demo_backup/info":return dict(record)
            raise AssertionError(route)
        prior=b.inspect(op,ws);receipts=[]
        stage,out=b.dispatch(op,prior,id,ws,receipts.append,lambda f:f(),date)
        self.assertEqual(stage,"done")
        self.assertEqual(out["folders"],["share"])
        self.assertEqual(out["verification"],"native_partial_inventory_v2")
        self.assertIs(out["local_only"],True)
        self.assertIs(out["database_excluded"],False)
        metadata=record.pop("location_attributes")
        with self.assertRaisesRegex(BridgeError,"BACKUP_UNVERIFIED"):
            b.verify(op,prior,id,receipts[0],ws,date-timedelta(seconds=60),date+timedelta(seconds=60))
        record["location_attributes"]=metadata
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

    def test_backup_staleness_policy_exact_inverse(self):
        val=7
        writes=[]
        def ws(cmd,args):
            nonlocal val
            if args["endpoint"]=="/backups/info":return {"days_until_stale":val,"backups":[{"private":"not returned"}]}
            if args["endpoint"]=="/backups/options":
                writes.append(args["data"]);val=args["data"]["days_until_stale"];return {}
            raise AssertionError(args)
        old=m.read("supervisor_backup_policy","local",ws)
        self.assertEqual(old,{"days_until_stale":7})
        new=m.update("supervisor_backup_policy","local",old,{"days_until_stale":14},ws)
        self.assertEqual(new,{"days_until_stale":14})
        self.assertEqual(m.update("supervisor_backup_policy","local",new,old,ws),old)
        self.assertEqual(writes,[{"days_until_stale":14},{"days_until_stale":7}])
        for bad in (True,0,3651,"7"):
            with self.assertRaises(BridgeError):m.normalize("supervisor_backup_policy","local",{"days_until_stale":bad})
