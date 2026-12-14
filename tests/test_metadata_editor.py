import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import metadata_editor as m
import config_editor as c

SETTINGS={"extended_read":True,"writes_enabled":True,"read_scope":"all","write_scope":"approved","config_writes":True,"system_writes":True}
DASH={"title":"Demo","views":[{"title":"Main","path":"main","cards":[{"type":"entities","entities":["sensor.demo"]}]}]}
CASES=[
 ("dashboard","demo-dashboard",DASH,{**DASH,"title":"Updated"}),
 ("entity_registry","sensor.demo",{"name":None,"icon":None,"area_id":None,"disabled_by":None},{"name":"Demo","icon":"mdi:thermometer","area_id":None,"disabled_by":None}),
 ("device_registry","device_demo",{"name_by_user":None,"area_id":None},{"name_by_user":"Demo","area_id":"room"}),
 ("area_registry","room",{"name":"Room","icon":None},{"name":"Updated","icon":"mdi:home"}),
 ("integration","entry_demo",{"title":"Demo","pref_disable_new_entities":False,"pref_disable_polling":False},{"title":"Updated","pref_disable_new_entities":True,"pref_disable_polling":False}),
 ("floor_registry","floor_demo",{"name":"First","icon":None,"level":1},{"name":"Second","icon":"mdi:home","level":2}),
 ("label_registry","label_demo",{"name":"Demo","icon":None},{"name":"Updated","icon":"mdi:tag"}),
 ("supervisor_app","demo_app",{"auto_update":False,"boot":"manual","ingress_panel":False,"watchdog":False},{"auto_update":False,"boot":"auto","ingress_panel":True,"watchdog":True}),
]
def fixture(domain,id,state):
    live=copy.deepcopy(state)
    calls=[]
    def ws(command,args):
        nonlocal live
        calls.append((command,copy.deepcopy(args)))
        if domain in ("device_registry","entity_registry") and command=="config/area_registry/list":return [{"area_id":"room"}]
        if domain=="dashboard":
            if command=="lovelace/dashboards/list":return [{"url_path":id,"mode":"storage"}]
            if command=="lovelace/config":return copy.deepcopy(live)
            if command=="lovelace/config/save":
                assert args["url_path"]==id
                live=copy.deepcopy(args["config"]);return None
        elif domain=="supervisor_app":
            assert command=="supervisor/api"
            if args["method"]=="get":
                return {"slug":id,"state":"started","system_managed":False,"boot_config":"auto","ingress":True,"options":{"token":"synthetic"} ,**live}
            assert args["endpoint"]=="/addons/"+id+"/options"
            live.update(args["data"]);return None
        else:
            key,read,write,_=m.RULES[domain]
            if command==read:
                row={("id" if domain=="device_registry" else key):id,**live,"data":{"token":"synthetic"}}
                if domain=="integration":return {"config_entry":{**row,"domain":"demo","state":"loaded","supports_unload":True}}
                return [row] if domain in ("device_registry","area_registry","floor_registry","label_registry") else row
            if command==write:
                assert args[key]==id
                live.update({k:v for k,v in args.items() if k!=key})
                if domain=="integration":
                    return {"require_restart":False,"config_entry":{key:id,**live,"domain":"demo","state":"loaded","supports_unload":True}}
                return None
        raise AssertionError((command,args))
    return ws,calls
class MetadataEditorTests(unittest.TestCase):
    def test_exact_updates_and_verified_backup_restores_all_eight(self):
        for i,(domain,id,old,new) in enumerate(CASES):
            with self.subTest(domain=domain),tempfile.TemporaryDirectory() as tmp:
                backup=Path(tmp);backup.chmod(0o700)
                ws,calls=fixture(domain,id,old)
                def io(d,k,method="GET",value=None,prior=None):
                    if method=="GET":return m.read(d,k,ws)
                    if method=="VALIDATE_REFERENCES":return m.validate_references(d,value,ws)
                    self.assertEqual(method,"POST")
                    return m.update(d,k,prior,value,ws)
                args={"domain":domain,"config_id":id,"operation":"update","configuration":json.dumps(new)}
                op=c.operation(SETTINGS,args,io)
                self.assertEqual(op["prior"],old)
                result=c.apply(SETTINGS,op,f"{i+1:032x}",io,backup)
                self.assertEqual(result["configuration"],new)
                reverse=c.restore_operation(SETTINGS,{"backup_id":result["backup_id"]},io,backup)
                self.assertEqual(c.apply(SETTINGS,reverse,f"{i+10:032x}",io,backup)["configuration"],old)
                self.assertNotIn("synthetic",json.dumps(op))
                for operation in ("create","delete"):
                    with self.assertRaisesRegex(BridgeError,"INVALID_CONFIGURATION"):
                        c.operation(SETTINGS,{"domain":domain,"config_id":id,"operation":operation,**({"configuration":json.dumps(new)} if operation=="create" else {})},io)
    def test_supervisor_configuration_requires_full_access(self):
        rw={**SETTINGS,"system_writes":False}
        for domain in ("supervisor_app","supervisor_app_options"):
            io=Mock()
            with self.assertRaisesRegex(BridgeError,"WRITE_DISABLED"):
                c.operation(rw,{"domain":domain,"config_id":"demo_app","operation":"update","configuration":"{}"},io)
            io.assert_not_called()
        domain,id,old,new=CASES[0]
        op=c.operation(rw,{"domain":domain,"config_id":id,"operation":"update","configuration":json.dumps(new)},lambda *a:old)
        self.assertEqual(op["desired"],new)
    def test_unsafe_dashboard_and_stale_metadata_fail_before_mutation(self):
        with self.assertRaises(BridgeError):
            m.normalize("dashboard","demo-dashboard",{"views":[{"title":"Main","cards":[{"type":"custom:evil"}]}]})
        for d,k,old,new in CASES:
            with self.subTest(domain=d):
                with self.assertRaises(BridgeError):m.normalize(d,k,{**old,"extra":"synthetic"})
                ws,calls=fixture(d,k,new)
                with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):m.update(d,k,old,new,ws)
                self.assertFalse(any("update" in cmd or cmd.endswith("/save") or a.get("method")=="post" for cmd,a in calls))
    def test_supervisor_policy_and_yaml_dashboard_refuse(self):
        ws=Mock(return_value=[{"url_path":"demo-dashboard","mode":"yaml"}])
        with self.assertRaises(BridgeError):m.update("dashboard","demo-dashboard",DASH,{**DASH,"title":"New"},ws)
        self.assertEqual(ws.call_count,1)
        old=CASES[-1][2];new=CASES[-1][3]
        for extra in ({"system_managed":True},{"boot_config":"manual_only"},{"ingress":False}):
            ws=Mock(return_value={"slug":"demo_app","state":"started","system_managed":False,"boot_config":"auto","ingress":True,**old,**extra})
            with self.assertRaises(BridgeError):m.update("supervisor_app","demo_app",old,new,ws)
            self.assertEqual(ws.call_count,1)
        with self.assertRaises(BridgeError):m.target("supervisor_app","self")
if __name__=="__main__":unittest.main()

class AppOptionTests(unittest.TestCase):
    def test_single_safe_option_and_exact_restore(self):
        from unittest.mock import patch
        settings={**SETTINGS,"app_option_slugs":frozenset({"demo_app"})}
        state={"log_level":"info"}
        calls=[]
        def ws(cmd,args):
            calls.append((cmd,copy.deepcopy(args)))
            if args["method"]=="get":
                return {"slug":"demo_app","state":"started","protected":True,"system_managed":False,"version":"1.0","options":copy.deepcopy(state),"schema":[{"name":"log_level","type":"select","options":["debug","info","warning","error"],"required":True}]}
            self.assertEqual(args["data"],{"options":{"log_level":args["data"]["options"]["log_level"]}})
            state.update(args["data"]["options"])
            return {"result":"ok"}
        # The I/O seam calls the real metadata adapter with the fake local WS.
        def io(domain,id,method="GET",value=None,prior=None):
            return m.read(domain,id,ws) if method=="GET" else m.update(domain,id,prior,value,ws)
        with tempfile.TemporaryDirectory() as d:
            backups=Path(d)
            args={"domain":"supervisor_app_options","config_id":"demo_app"}
            with self.assertRaisesRegex(BridgeError,"OPERATION_NOT_ALLOWED"):c.read_config(SETTINGS,args,io)
            self.assertEqual(calls,[])
            old=c.read_config(settings,args,io)["configuration"]
            self.assertEqual(old,{"log_level":"info","version":"1.0","allowed_levels":["error","info","warning"]})
            desired={**old,"log_level":"warning"}
            with self.assertRaisesRegex(BridgeError,"INVALID_CONFIGURATION"):
                c.operation(settings,{**args,"operation":"update","configuration":json.dumps({**desired,"version":"2.0"})},io)
            op=c.operation(settings,{**args,"operation":"update","configuration":json.dumps(desired)},io)
            self.assertEqual(c.apply(settings,op,"a"*32,io,backups)["configuration"],desired)
            restore=c.restore_operation(settings,{"backup_id":"a"*32},io,backups)
            self.assertEqual(c.apply(settings,restore,"b"*32,io,backups)["configuration"],old)
            self.assertEqual(state,{"log_level":"info"})
    def test_reject_other_options_and_unsafe_levels(self):
        row={"slug":"demo_app","state":"started","protected":True,"system_managed":False,"version":"1.0","options":{"log_level":"info"},"schema":[{"name":"log_level","type":"select","options":["debug","info","error"]}]}
        for change in ({"options":{"log_level":"info","password":"synthetic"}},{"options":{}},{"protected":False},{"system_managed":True},{"options":{"log_level":"debug"}},{"schema":[{"name":"log_level","type":"string"}]}):
            with self.subTest(change=change),self.assertRaisesRegex(BridgeError,"APP_OPTIONS_UNSUPPORTED"):
                m.inspect_app_options("demo_app",lambda *a:{**row,**change})
        for v in (["self"],["demo_ha_control_bridge"],["*"],["demo","demo"],[None]):
            with self.assertRaises(BridgeError):m.app_option_scope(v)

    def test_two_safe_select_options_restore_without_opaque_siblings(self):
        settings={**SETTINGS,"app_option_slugs":frozenset({"demo_app"})}
        state={"log_level":"info","log_format":"plain"}
        schema=[{"name":"log_level","type":"select","options":["info","warning","debug"]},{"name":"log_format","type":"select","options":["plain","json"]}]
        def ws(cmd,args):
            if args["method"]=="get":
                return {"slug":"demo_app","state":"started","protected":True,"system_managed":False,"version":"1.0","options":copy.deepcopy(state),"schema":schema}
            self.assertEqual(set(args["data"]["options"]),{"log_level","log_format"})
            state.update(args["data"]["options"]);return {"result":"ok"}
        def io(domain,id,method="GET",value=None,prior=None):
            return m.read(domain,id,ws) if method=="GET" else m.update(domain,id,prior,value,ws)
        with tempfile.TemporaryDirectory() as d:
            backups=Path(d)
            args={"domain":"supervisor_app_options","config_id":"demo_app"}
            old=c.read_config(settings,args,io)["configuration"]
            desired={**old,"log_format":"json"}
            op=c.operation(settings,{**args,"operation":"update","configuration":json.dumps(desired)},io)
            self.assertEqual(c.apply(settings,op,"c"*32,io,backups)["configuration"],desired)
            reverse=c.restore_operation(settings,{"backup_id":"c"*32},io,backups)
            self.assertEqual(c.apply(settings,reverse,"d"*32,io,backups)["configuration"],old)
            self.assertEqual(state,{"log_level":"info","log_format":"plain"})
            for bad in ({**desired,"allowed_formats":["json"]},{**desired,"log_format":"xml"},{**desired,"password":"synthetic"}):
                with self.assertRaises(BridgeError):c.operation(settings,{**args,"operation":"update","configuration":json.dumps(bad)},io)

class RegistryReferences(unittest.TestCase):
    def test_missing_and_duplicate_areas_rejected(self):
        for rows in ([],[{"area_id":"room"},{"area_id":"room"}],[{"area_id":"other"}]):
            with self.assertRaisesRegex(BridgeError,"REGISTRY_ID_UNVERIFIED"):
                m.validate_references("device_registry",{"area_id":"room"},lambda *_:rows)
        m.validate_references("device_registry",{"area_id":"room"},lambda *_:[{"area_id":"room"}])
