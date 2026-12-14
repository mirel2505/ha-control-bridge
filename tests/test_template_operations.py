import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import template_operations as t
import group_operations as g

class TemplateTests(unittest.TestCase):
    def test_exact_native_predicate_and_state_readback(self):
        op=t.parse({"action":"template_create","target":"binary_sensor","configuration":'{"name":"Room","source":"switch.one","state":"off"}'})
        rows=[{"entity_id":"switch.one","unique_id":"a","platform":"demo","disabled_by":None}]
        entries=[]
        calls=[]
        def ws(cmd,args):
            if cmd=="config_entries/get":return entries
            if cmd=="config/entity_registry/list":return rows
            raise AssertionError(cmd)
        def send(path,args):
            calls.append((path,args))
            if len(calls)==1:return {"type":"menu","handler":"template","step_id":"user","flow_id":"flow","menu_options":["binary_sensor"]}
            if len(calls)==2:return {"type":"form","handler":"template","step_id":"binary_sensor","flow_id":"flow","errors":{},"data_schema":[{"name":k} for k in ("name","state","device_class","device_id","additional_options")]}
            entries.append({"entry_id":"01ABC","domain":"template","title":"Room","state":"loaded"})
            rows.append({"entity_id":"binary_sensor.room","config_entry_id":"01ABC","platform":"template"})
            return {"type":"create_entry","flow_id":"flow","result":dict(entries[0])}
        def read(path):
            key=path.split("/",1)[1]
            return {"entity_id":key,"state":"off" if key=="switch.one" else "on"}
        prior=t.inspect(op,ws);receipts=[]
        stage,out=t.dispatch(op,prior,ws,send,read,receipts.append,lambda f:f())
        self.assertEqual(stage,"done")
        self.assertTrue(out["predicate_verified"])
        self.assertEqual(calls[-1][1],{"name":"Room","state":"{{ is_state('switch.one', 'off') }}"})
        self.assertEqual(receipts,[{"accepted":True,"entry_id":"01ABC"}])
        with self.assertRaises(BridgeError):t.verify(op,prior,receipts[0],ws,lambda p:{"entity_id":p.split("/",1)[1],"state":"on"})

    def test_no_arbitrary_predicates_or_group_fields(self):
        for raw in ('{"name":"Room","source":"input_text.secret","state":"on"}','{"name":"Room","source":"switch.one","state":"on","template":"{{ malicious }}"}','{"name":"Room","source":"switch.one","state":"unknown"}'):
            with self.assertRaises(BridgeError):t.parse({"action":"template_create","target":"binary_sensor","configuration":raw})
        for kind in ("fan","cover","button"):
            op={"action":"group_create","target":kind,"configuration":'{"name":"Room","entities":["'+kind+'.one","'+kind+'.two"]}'}
            self.assertEqual(g.parse(op),op)
            with self.assertRaises(BridgeError):g.parse({**op,"configuration":op["configuration"][:-1]+',"all":false}'})


    def test_literal_predicates_and_mixed_numeric_template_sources(self):
        import json
        for domain,state in (("fan","on"),("cover","closed"),("valve","opening"),("lock","locked"),("climate","heat"),("media_player","playing")):
            source=domain+".one"
            op=t.parse({"action":"template_create","target":"binary_sensor","configuration":json.dumps({"name":"Room","source":source,"state":state})})
            registry=[{"entity_id":source,"unique_id":"a","platform":"demo","disabled_by":None}]
            entries=[]
            calls=[]
            def ws(cmd,args):
                if cmd=="config_entries/get":return entries
                if cmd=="config/entity_registry/list":return registry
                raise AssertionError(cmd)
            def send(path,args):
                calls.append(args)
                if len(calls)==1:return {"type":"menu","handler":"template","step_id":"user","flow_id":"flow","menu_options":["binary_sensor"]}
                if len(calls)==2:return {"type":"form","handler":"template","step_id":"binary_sensor","flow_id":"flow","errors":{},"data_schema":[{"name":k} for k in ("name","state","device_class","device_id","additional_options")]}
                entries.append({"entry_id":"01ABC","domain":"template","title":"Room","state":"loaded"})
                registry.append({"entity_id":"binary_sensor.room","config_entry_id":"01ABC","platform":"template"})
                return {"type":"create_entry","flow_id":"flow","result":dict(entries[0])}
            def read(path):
                key=path.split("/",1)[1]
                return {"entity_id":key,"state":state if key==source else "on"}
            prior=t.inspect(op,ws,read)
            stage,obs=t.dispatch(op,prior,ws,send,read,lambda r:None,lambda f:f())
            self.assertEqual(stage,"done")
            self.assertTrue(obs["predicate_verified"])
            self.assertEqual(calls[-1]["state"],"{{ is_state('"+source+"', '"+state+"') }}")
            with self.assertRaises(BridgeError):t.parse({**op,"configuration":json.dumps({"name":"Room","source":source,"state":"unknown"})})
        for domain in ("sensor","number","input_number"):
            op={"action":"template_create","target":"sensor","configuration":json.dumps({"name":"Room","source":domain+".one","unit":"°C"})}
            self.assertEqual(t.parse(op),op)
