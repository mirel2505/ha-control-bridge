import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from backup_operations import local_metadata

class PartialBackupMetadataTests(unittest.TestCase):
    def test_exact_native_local_metadata(self):
        for location in (None,".local"):
            for core in (True,False):
                raw={"size_bytes":123,"protected":False,"location":location,"locations":[location],"location_attributes":{".local":{"size_bytes":123,"protected":False}},"homeassistant_exclude_database":False if core else None}
                self.assertEqual(local_metadata(raw,core),{"local_only":True,"database_excluded":False if core else None})
                for field,value in (("size_bytes",True),("size_bytes",9007199254740992),("location","local"),("locations",[None,"remote"]),("location_attributes",{}),("location_attributes",{".local":{"size_bytes":124,"protected":False}}),("location_attributes",{".local":{"size_bytes":123,"protected":True}}),("homeassistant_exclude_database",True)):
                    with self.subTest(field=field,value=value),self.assertRaises(BridgeError):local_metadata({**raw,field:value},core)
                for field in raw:
                    with self.subTest(missing=field),self.assertRaises(BridgeError):local_metadata({k:v for k,v in raw.items() if k!=field},core)
