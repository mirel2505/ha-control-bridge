import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from bridge_actions import Plans, RULES, operation

SETTINGS={"writes_enabled":True,"write_scope":"approved","read_scope":"all"}
CASES=[
 ("automation.turn_on","off",{},"on",None,None),
 ("automation.turn_off","on",{},"off",None,None),
 ("humidifier.turn_on","off",{},"on",None,None),
 ("humidifier.turn_off","on",{},"off",None,None),
 ("humidifier.set_humidity","on",{"humidity":45,"min_humidity":30,"max_humidity":80},55,"humidity","humidity"),
 ("fan.set_percentage","on",{"percentage":25,"percentage_step":25},50,"percentage","percentage"),
 ("cover.set_cover_position","open",{"current_position":20},60,"current_position","position"),
 ("cover.set_cover_tilt_position","open",{"current_tilt_position":25},75,"current_tilt_position","tilt_position"),
 ("climate.set_fan_mode","heat",{"fan_mode":"low","fan_modes":["low","high"]},"high","fan_mode","fan_mode"),
 ("climate.set_swing_mode","heat",{"swing_mode":"off","swing_modes":["off","vertical"]},"vertical","swing_mode","swing_mode"),
 ("climate.set_preset_mode","heat",{"preset_mode":"eco","preset_modes":["eco","comfort"]},"comfort","preset_mode","preset_mode"),
 ("water_heater.set_temperature","electric",{"temperature":45,"min_temp":30,"max_temp":60,"target_temp_step":1},50,"temperature","temperature"),
 ("water_heater.set_operation_mode","electric",{"operation_list":["electric","eco"]},"eco",None,"operation_mode"),
]
class ServiceParity(unittest.TestCase):
    def test_exact_approved_operations_and_readback(self):
        self.assertEqual(len(RULES),27)
        for service,initial,attrs,desired,observed_attr,data_key in CASES:
            with self.subTest(service=service):
                entity=service.split(".")[0]+".demo"
                row={"entity_id":entity,"state":initial,"attributes":dict(attrs)}
                domain,name=service.split(".",1)
                read=Mock(side_effect=lambda path:[{"domain":domain,"services":{name:{}}}] if path=="services" else row)
                args={"entity_id":entity,"service":service}
                if data_key:args["value"]=desired
                plans=Plans();p=plans.prepare(SETTINGS,args,read)
                def apply(op):
                    if data_key:self.assertEqual(op["data"],{"entity_id":entity,data_key:desired})
                    else:self.assertEqual(op["data"],{"entity_id":entity})
                    if observed_attr:row["attributes"][observed_attr]=desired
                    else:row["state"]=desired
                write=Mock(side_effect=apply)
                with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):plans.execute(SETTINGS,p["id"],read,write)
                write.assert_not_called()
                nonce=plans.local_pending()[0]["nonce"]
                plans.local_decision(p["id"],nonce,"approve")
                self.assertEqual(plans.execute(SETTINGS,p["id"],read,write)["observed"],desired)
                plans.execute(SETTINGS,p["id"],read,write)
                write.assert_called_once()
    def test_invalid_values_and_changed_prior(self):
        entity="fan.demo";args={"entity_id":entity,"service":"fan.set_percentage","value":50}
        row={"entity_id":entity,"state":"on","attributes":{"percentage":25,"percentage_step":25}}
        read=lambda path:[{"domain":"fan","services":{"set_percentage":{}}}] if path=="services" else row
        for value in (True,12.5,30,101,-1):
            with self.assertRaisesRegex(BridgeError,"INVALID_VALUE"):operation(SETTINGS,{**args,"value":value},read)
        plans=Plans();p=plans.prepare(SETTINGS,args,read)
        plans.local_decision(p["id"],plans.local_pending()[0]["nonce"],"approve")
        row["attributes"]["percentage"]=75
        write=Mock()
        with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):plans.execute(SETTINGS,p["id"],read,write)
        write.assert_not_called()

if __name__=="__main__":unittest.main()
