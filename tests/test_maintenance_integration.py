import sys
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from core_reads import supervisor_system_request
from admin_reads import admin_read

class MaintenanceIntegrationTests(unittest.TestCase):
    def test_exact_partial_payload_and_no_remote_or_database_exclusion(self):
        for core in (True,False):
            payload={"name":"HA Control "+"a"*32,"homeassistant":core,"addons":[],"folders":["share"],"background":False,"location":[None]}
            if core:payload["homeassistant_exclude_database"]=False
            args={"endpoint":"/backups/new/partial","method":"post","timeout":90,"data":payload}
            with patch("core_reads._supervisor_native",return_value={"slug":"demo"}) as native:
                self.assertEqual(supervisor_system_request(args),{"slug":"demo"})
                native.assert_called_once_with(args["endpoint"],"POST",None,None,payload,90)
                native.reset_mock()
                for bad in ({**payload,"homeassistant_exclude_database":True},{**payload,"location":["remote"]},{**payload,"password":"synthetic"},{**payload,"background":True},{**payload,"homeassistant":1}):
                    with self.assertRaises(BridgeError):supervisor_system_request({**args,"data":bad})
                if core:
                    missing={k:v for k,v in payload.items() if k!="homeassistant_exclude_database"}
                    with self.assertRaises(BridgeError):supervisor_system_request({**args,"data":missing})
                else:
                    with self.assertRaises(BridgeError):supervisor_system_request({**args,"data":{**payload,"homeassistant_exclude_database":False}})
                native.assert_not_called()
    def test_native_supervisor_reported_flags(self):
        settings={"extended_read":True,"read_scope":"all"}
        for healthy,supported,wanted in ((True,False,(True,False)),(1,"yes",(None,None)),(None,None,(None,None))):
            ws=Mock(return_value={"version":"2026.12.0","healthy":healthy,"supported":supported,"private":"synthetic"})
            result=admin_read(settings,{"dataset":"supervisor"},ws,Mock())["result"]
            self.assertEqual((result["healthy"],result["supported"]),wanted)
            self.assertNotIn("private",result)
            ws.assert_called_once_with("supervisor/api",{"endpoint":"/supervisor/info","method":"get"})
