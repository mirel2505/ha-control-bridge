import sys
import json
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from admin_reads import admin_read, HELPER_TYPES
from core_reads import local_ws

SETTINGS={"extended_read":True,"read_scope":"all"}

class ConfigReadTests(unittest.TestCase):
    def test_helpers_scope_and_data_projection(self):
        for kind in HELPER_TYPES:
            with self.subTest(kind=kind):
                ws=Mock(return_value=[{"id":"demo","name":"Demo","min":0,"max":100,"initial":"synthetic-private","options":["A","B"],"password":"synthetic-private"}])
                result=admin_read(SETTINGS,{"dataset":"helper_configs","helper_type":kind},ws)
                self.assertEqual(ws.call_args.args,(kind+"/list",{}))
                self.assertEqual(result["helper_type"],kind)
                self.assertEqual(result["total"],1)
                self.assertNotIn("password",result["items"][0])
                if kind=="input_text":
                    self.assertNotIn("initial",result["items"][0])
                if kind!="input_select":
                    self.assertNotIn("options",result["items"][0])
        ws=Mock(return_value=[{"entity_id":"input_number.demo","platform":"input_number"},{"entity_id":"sensor.other","platform":"mqtt"},{"entity_id":"sensor.energy","platform":"utility_meter"},{"entity_id":"input_text.api_key","platform":"input_text"}])
        result=admin_read(SETTINGS,{"dataset":"helpers"},ws)
        self.assertEqual([x["entity_id"] for x in result["items"]],["input_number.demo","sensor.energy"])
    def test_energy_projection(self):
        ws=Mock(return_value={"energy_sources":[{"type":"grid","flow_from":[{"stat_energy_from":"sensor.energy","number_energy_price":1.16,"password":"synthetic"}]}],"device_consumption":[{"stat_consumption":"sensor.pdc"}],"token":"synthetic"})
        result=admin_read(SETTINGS,{"dataset":"energy"},ws)
        self.assertEqual(ws.call_args.args,("energy/get_prefs",{}))
        self.assertEqual(result["result"]["energy_sources"][0]["flow_from"][0],{"stat_energy_from":"sensor.energy","number_energy_price":1.16})
        self.assertNotIn("synthetic",json.dumps(result))
    def test_config_uses_registry_id_not_renamed_slug(self):
        for domain,platform in (("automation","automation"),("script","script"),("scene","homeassistant")):
            with self.subTest(domain=domain):
                entity=domain+".renamed"
                ws=Mock(return_value={"entity_id":entity,"unique_id":"original_key","platform":platform})
                data={"alias":"Demo","sequence":[{"action":"input_number.set_value","target":{"entity_id":"input_number.demo"},"data":{"value":50,"password":"synthetic"}}],"description":"Demo description","message":"synthetic","entities":{"light.demo":{"state":"on","brightness":100},"input_text.demo":{"state":"synthetic"}}}
                if domain!="script":data["id"]="original_key"
                read=Mock(return_value=data)
                result=admin_read(SETTINGS,{"dataset":domain+"_config","entity_id":entity},ws,read)
                self.assertEqual(ws.call_args.args,("config/entity_registry/get",{"entity_id":entity}))
                self.assertEqual(read.call_args.args,("config/"+domain+"/config/original_key",))
                self.assertEqual(result["config_id"],"original_key")
                self.assertFalse(result["editable"])
                self.assertNotIn("synthetic",json.dumps(result))
                if domain in ("automation","script"):self.assertEqual(result["result"]["description"],"Demo description")
                self.assertEqual(result["result"]["sequence"][0]["data"],{"value":50})
                self.assertEqual(result["result"]["entities"],{"light.demo":{"state":"on","brightness":100}})
    def test_invalid_ids_commands_and_selected_scope_never_read(self):
        ws=Mock();read=Mock()
        for args in ({"dataset":"helper_configs","helper_type":"../config"},{"dataset":"automation_config","entity_id":"script.demo"},{"dataset":"script_config","entity_id":"script.api_key"},{"dataset":"energy","command":"energy/save_prefs"}):
            with self.assertRaises(BridgeError):admin_read(SETTINGS,args,ws,read)
        with self.assertRaises(BridgeError):admin_read({**SETTINGS,"read_scope":"selected"},{"dataset":"energy"},ws,read)
        ws.assert_not_called();read.assert_not_called()
        for entry,reason in (({"entity_id":"automation.demo","unique_id":"../bad","platform":"automation"},"CONFIG_ID_UNVERIFIED"),({"entity_id":"automation.demo","unique_id":"good","platform":"mqtt"},"CONFIG_PROVIDER_UNSUPPORTED"),(None,"CONFIG_ID_UNVERIFIED")):
            with self.assertRaisesRegex(BridgeError,reason):
                admin_read(SETTINGS,{"dataset":"automation_config","entity_id":"automation.demo"},lambda *_:entry,read)
        read.assert_not_called()
        with self.assertRaises(BridgeError):local_ws("energy/save_prefs",{},token="synthetic",connect=ws)
        with self.assertRaises(BridgeError):local_ws("input_number/list",{"data":{}},token="synthetic",connect=ws)

if __name__=="__main__":unittest.main()
