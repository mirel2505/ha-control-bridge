import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import group_operations as g

class GroupTests(unittest.TestCase):
    def test_exact_native_flow_and_member_readback(self):
        op=g.parse({"action":"group_create","target":"light","configuration":'{"name":"Room","entities":["light.one","light.two"],"all":false}'})
        rows=[{"entity_id":"light.one","unique_id":"a","platform":"demo","disabled_by":None},{"entity_id":"light.two","unique_id":"b","platform":"demo","disabled_by":None}]
        entries=[]
        calls=[]
        def ws(cmd,args):
            if cmd=="config_entries/get":return entries
            if cmd=="config/entity_registry/list":return rows
            raise AssertionError(cmd)
        def send(path,args):
            calls.append((path,args))
            if len(calls)==1:return {"type":"menu","handler":"group","step_id":"user","flow_id":"flow","menu_options":["light"]}
            if len(calls)==2:return {"type":"form","handler":"group","step_id":"light","flow_id":"flow","errors":{},"data_schema":[{"name":k} for k in ("name","entities","hide_members","all")]}
            entries.append({"entry_id":"group1","domain":"group","title":"Room","state":"loaded"})
            rows.append({"entity_id":"light.room","config_entry_id":"group1","platform":"group"})
            return {"type":"create_entry","flow_id":"flow","result":dict(entries[0])}
        prior=g.inspect(op,ws);receipts=[]
        result=g.dispatch(op,prior,ws,send,lambda p:{"entity_id":"light.room","attributes":{"entity_id":["light.one","light.two"]}},receipts.append,lambda f:f())
        self.assertEqual(result[0],"done")
        self.assertTrue(result[1]["membership_verified"])
        self.assertEqual(calls[-1][1]["hide_members"],False)
        self.assertEqual(receipts,[{"accepted":True,"entry_id":"group1"}])
        with self.assertRaises(BridgeError):g.verify(op,prior,receipts[0],ws,lambda p:{"entity_id":"light.room","attributes":{"entity_id":["light.one"]}})


    def test_native_additional_basic_group_types(self):
        import json
        for kind in ("calendar","event","lock","media_player","notify","valve"):
            with self.subTest(kind=kind):
                members=[kind+".one",kind+".two"]
                config={"name":"Room","entities":members}
                op=g.parse({"action":"group_create","target":kind,"configuration":json.dumps(config)})
                rows=[{"entity_id":e,"unique_id":e,"platform":"demo","disabled_by":None} for e in members]
                entries=[];calls=[];receipts=[]
                def ws(cmd,args):
                    if cmd=="config_entries/get":return entries
                    if cmd=="config/entity_registry/list":return rows
                    raise AssertionError(cmd)
                def send(path,args):
                    calls.append((path,args))
                    if len(calls)==1:return {"type":"menu","handler":"group","step_id":"user","flow_id":"flow","menu_options":[kind]}
                    if len(calls)==2:return {"type":"form","handler":"group","step_id":kind,"flow_id":"flow","errors":{},"data_schema":[{"name":k} for k in ("name","entities","hide_members")]}
                    entries.append({"entry_id":"group1","domain":"group","title":"Room","state":"loaded"})
                    rows.append({"entity_id":kind+".room","config_entry_id":"group1","platform":"group"})
                    return {"type":"create_entry","flow_id":"flow","result":dict(entries[0])}
                prior=g.inspect(op,ws)
                read=lambda p:{"entity_id":kind+".room","attributes":{"entity_id":members}}
                self.assertEqual(g.dispatch(op,prior,ws,send,read,receipts.append,lambda f:f())[1],{"entry_id":"group1","entity_id":kind+".room","name":"Room","entities":members,"membership_verified":True})
                self.assertEqual(calls[-1][1],{**config,"hide_members":False})
                self.assertEqual(receipts,[{"accepted":True,"entry_id":"group1"}])
                for extra in ({"all":False},{"hide_members":True}):
                    with self.assertRaises(BridgeError):g.parse({**op,"configuration":json.dumps({**config,**extra})})
                with self.assertRaises(BridgeError):g.parse({**op,"configuration":json.dumps({**config,"entities":[members[0],"sensor.other"]})})

    def test_numeric_group_mixed_domains_and_exact_new_measures(self):
        import json
        from numeric_helpers import expected,verify
        members=["sensor.one","number.two","input_number.three"]
        values=[1.0,3.0,5.0]
        for mode,wanted in (("median",3.0),("range",4.0),("stdev",2.0)):
            op=g.parse({"action":"group_create","target":"sensor","configuration":json.dumps({"name":"Room","entities":members,"type":mode})})
            self.assertEqual(g.config(op)["entities"],members)
            self.assertAlmostEqual(expected(mode,values),wanted)
            state={**dict(zip(members,values)),"sensor.room":wanted}
            def read(path):
                entity=path.split("/",1)[1]
                return {"entity_id":entity,"state":str(state[entity]),"attributes":{"unit_of_measurement":"°C"}}
            verify(members,"sensor.room",read,mode,"°C")
            state["sensor.room"]+=1
            with self.assertRaises(BridgeError):verify(members,"sensor.room",read,mode,"°C")
        with self.assertRaises(BridgeError):expected("stdev",[1.0])


    def test_numeric_selection_and_unitless_product(self):
        import json
        from numeric_helpers import prepare,verify
        members=["sensor.one","number.two"]
        rows={
            "sensor.one":{"entity_id":"sensor.one","state":"2","attributes":{},"last_updated":"2026-12-14T12:00:00Z"},
            "number.two":{"entity_id":"number.two","state":"3","attributes":{},"last_updated":"2026-12-14T12:01:00Z"},
            "sensor.room":{"entity_id":"sensor.room","state":"3","attributes":{"last_entity_id":"number.two"}},
        }
        def read(path):return rows[path.split("/",1)[1]]
        for mode in ("last","first_available","product"):
            op=g.parse({"action":"group_create","target":"sensor","configuration":json.dumps({"name":"Room","entities":members,"type":mode})})
            self.assertEqual(g.config(op)["type"],mode)
            self.assertIsNone(prepare(members,read,mode))
        verify(members,"sensor.room",read,"last",None)
        rows["sensor.room"]["attributes"]["last_entity_id"]="sensor.one"
        with self.assertRaises(BridgeError):verify(members,"sensor.room",read,"last",None)
        rows["sensor.room"].update(state="2",attributes={"first_available_entity_id":"sensor.one"})
        verify(members,"sensor.room",read,"first_available",None)
        rows["sensor.room"].update(state="6",attributes={})
        verify(members,"sensor.room",read,"product",None)
        for e in members:rows[e]["attributes"]["unit_of_measurement"]="°C"
        with self.assertRaises(BridgeError):prepare(members,read,"product")
        rows["number.two"]["last_updated"]="bad"
        with self.assertRaises(BridgeError):prepare(members,read,"last")
