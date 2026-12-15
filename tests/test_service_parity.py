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
 ("fan.set_preset_mode","on",{"preset_mode":"low","preset_modes":["low","high"]},"high","preset_mode","preset_mode"),
 ("humidifier.set_mode","on",{"mode":"normal","available_modes":["normal","eco"]},"eco","mode","mode"),
 ("climate.set_swing_horizontal_mode","cool",{"swing_horizontal_mode":"off","swing_horizontal_modes":["off","on"]},"on","swing_horizontal_mode","swing_horizontal_mode"),
 ("climate.set_humidity","dry",{"humidity":45,"min_humidity":30,"max_humidity":80,"target_humidity_step":5},55,"humidity","humidity"),
]
class ServiceParity(unittest.TestCase):
    def test_exact_approved_operations_and_readback(self):
        self.assertEqual(len(RULES),37)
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

    def test_active_modes_fail_closed_and_recheck_prior(self):
        for service,kind,list_key in (("fan.set_preset_mode","preset_mode","preset_modes"),("humidifier.set_mode","mode","available_modes")):
            with self.subTest(service=service):
                domain,name=service.split(".")
                entity=domain+".demo"
                row={"entity_id":entity,"state":"on","attributes":{kind:"normal",list_key:["normal","eco"]}}
                read=lambda path:[{"domain":domain,"services":{name:{}}}] if path=="services" else row
                args={"entity_id":entity,"service":service,"value":"eco"}
                for bad in (None,True,"unlisted","{{ value }}",""):
                    with self.assertRaisesRegex(BridgeError,"INVALID_VALUE"):operation(SETTINGS,{**args,"value":bad},read)
                for bad_prior in (None,"unlisted",""):
                    row["attributes"][kind]=bad_prior
                    with self.assertRaisesRegex(BridgeError,"INVALID_VALUE"):operation(SETTINGS,args,read)
                row["attributes"][kind]="normal"
                row["state"]="off"
                with self.assertRaisesRegex(BridgeError,"INVALID_VALUE"):operation(SETTINGS,args,read)
                row["state"]="on"
                plans=Plans();p=plans.prepare(SETTINGS,args,read)
                plans.local_decision(p["id"],plans.local_pending()[0]["nonce"],"approve")
                row["attributes"][list_key]=["eco"]
                write=Mock()
                with self.assertRaisesRegex(BridgeError,"INVALID_VALUE"):plans.execute(SETTINGS,p["id"],read,write)
                write.assert_not_called()
                row["attributes"][list_key]=["normal","eco"]
                plans=Plans();p=plans.prepare(SETTINGS,args,read)
                plans.local_decision(p["id"],plans.local_pending()[0]["nonce"],"approve")
                def apply(op):
                    row["attributes"][kind]="eco"
                    row["state"]="off"
                write=Mock(side_effect=apply)
                with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):plans.execute(SETTINGS,p["id"],read,write)
                self.assertEqual(plans.status(p["id"])["stage"],"uncertain")
                write.assert_called_once()

    def test_climate_adapters_recheck_state_limits_and_readback(self):
        for service,kind,desired,attributes in (
            ("climate.set_swing_horizontal_mode","swing_horizontal_mode","on",{"swing_horizontal_mode":"off","swing_horizontal_modes":["off","on"]}),
            ("climate.set_humidity","humidity",55,{"humidity":45,"min_humidity":30,"max_humidity":80,"target_humidity_step":5}),
        ):
            with self.subTest(service=service):
                row={"entity_id":"climate.demo","state":"cool","attributes":dict(attributes)}
                read=lambda path:[{"domain":"climate","services":{service.split(".")[1]:{}}}] if path=="services" else row
                args={"entity_id":"climate.demo","service":service,"value":desired}
                for state in ("off","idle","unavailable","unknown"):
                    row["state"]=state
                    with self.assertRaises(BridgeError):operation(SETTINGS,args,read)
                row["state"]="cool"
                for bad in (True,None,"not_listed",56 if kind=="humidity" else 1):
                    with self.assertRaises(BridgeError):operation(SETTINGS,{**args,"value":bad},read)
                plans=Plans();p=plans.prepare(SETTINGS,args,read)
                plans.local_decision(p["id"],plans.local_pending()[0]["nonce"],"approve")
                row["state"]="off"
                write=Mock()
                with self.assertRaises(BridgeError):plans.execute(SETTINGS,p["id"],read,write)
                write.assert_not_called()
                row["state"]="cool"
                plans=Plans();p=plans.prepare(SETTINGS,args,read)
                plans.local_decision(p["id"],plans.local_pending()[0]["nonce"],"approve")
                def apply(op):
                    row["attributes"][kind]=desired
                    row["state"]="off"
                write=Mock(side_effect=apply)
                with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):plans.execute(SETTINGS,p["id"],read,write)
                self.assertEqual(plans.status(p["id"])["stage"],"uncertain")
                write.assert_called_once()

    def test_media_adapters_catalog_feature_value_and_readback(self):
        cases=[
            ("volume_set","volume_level",4,0.2,0.35,{"number":{"min":0,"max":1,"step":0.01}},[True,-1,1.1,0.123],{}),
            ("volume_mute","is_volume_muted",8,True,False,{"boolean":None},[0,1,"false"],{}),
            ("shuffle_set","shuffle",32768,False,True,{"boolean":None},[0,1,"true"],{}),
            ("repeat_set","repeat",262144,"off","all",{"select":{"options":["off","all","one"]}},["invalid",True],{}),
            ("select_source","source",2048,"HDMI 1","HDMI 2",{"state":{"attribute":"source"}},["unknown",True],{"source_list":["HDMI 1","HDMI 2"]}),
            ("select_sound_mode","sound_mode",65536,"Music","Movie",{"state":{"attribute":"sound_mode"}},["unknown",True],{"sound_mode_list":["Music","Movie"]}),
        ]
        for name,kind,feature,prior,desired,selector,bad,extra in cases:
            with self.subTest(service=name):
                service="media_player."+name;entity="media_player.demo"
                attrs={"supported_features":feature,kind:prior,**extra}
                row={"entity_id":entity,"state":"playing","attributes":attrs}
                catalog={"fields":{kind:{"required":True,"selector":selector}}}
                read=lambda path:[{"domain":"media_player","services":{name:catalog}}] if path=="services" else row
                args={"entity_id":entity,"service":service,"value":desired}
                op=operation(SETTINGS,args,read)
                self.assertEqual(op["prior"],prior)
                self.assertEqual(op["data"],{"entity_id":entity,kind:desired})
                for value in [None,*bad]:
                    with self.assertRaises(BridgeError):operation(SETTINGS,{**args,"value":value},read)
                for state in ("off","unavailable","unknown"):
                    row["state"]=state
                    with self.assertRaises(BridgeError):operation(SETTINGS,args,read)
                row["state"]="playing"
                for invalid in (0,True,None):
                    attrs["supported_features"]=invalid
                    with self.assertRaises(BridgeError):operation(SETTINGS,args,read)
                attrs["supported_features"]=feature
                with self.assertRaises(BridgeError):operation({**SETTINGS,"writes_enabled":False},args,read)
                old=catalog.pop("fields")
                with self.assertRaises(BridgeError):operation(SETTINGS,args,read)
                catalog["fields"]=old
                plans=Plans();p=plans.prepare(SETTINGS,args,read)
                write=Mock()
                with self.assertRaisesRegex(BridgeError,"CONFIRMATION_REQUIRED"):plans.execute(SETTINGS,p["id"],read,write)
                write.assert_not_called()
                plans.local_decision(p["id"],plans.local_pending()[0]["nonce"],"approve")
                attrs["supported_features"]=0
                with self.assertRaises(BridgeError):plans.execute(SETTINGS,p["id"],read,write)
                write.assert_not_called()
                attrs["supported_features"]=feature
                plans=Plans();p=plans.prepare(SETTINGS,args,read)
                plans.local_decision(p["id"],plans.local_pending()[0]["nonce"],"approve")
                def apply(op):attrs[kind]=desired
                write=Mock(side_effect=apply)
                self.assertEqual(plans.execute(SETTINGS,p["id"],read,write)["observed"],desired)
                plans.execute(SETTINGS,p["id"],read,write)
                write.assert_called_once()
                if type(desired) is bool:
                    attrs[kind]=prior
                    plans=Plans();p=plans.prepare(SETTINGS,args,read)
                    plans.local_decision(p["id"],plans.local_pending()[0]["nonce"],"approve")
                    def apply_wrong(op):attrs[kind]=int(desired)
                    with self.assertRaisesRegex(BridgeError,"WRITE_UNVERIFIED"):plans.execute(SETTINGS,p["id"],read,Mock(side_effect=apply_wrong))

if __name__=="__main__":unittest.main()
