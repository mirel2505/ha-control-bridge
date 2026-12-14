import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import group_operations as g
import template_operations as t
import numeric_helpers as n

class NumericTests(unittest.TestCase):
    def test_numeric_observation_and_unit_guards(self):
        rows={"sensor.a":("21","°C"),"sensor.b":("23","°C"),"sensor.mean":("22","°C")}
        def read(path):
            e=path.split("/",1)[1]
            v,u=rows[e]
            return {"entity_id":e,"state":v,"attributes":{"unit_of_measurement":u}}
        n.verify(["sensor.a","sensor.b"],"sensor.mean",read,"mean","°C")
        rows["sensor.mean"]=("23","°C")
        with self.assertRaises(BridgeError):n.verify(["sensor.a","sensor.b"],"sensor.mean",read,"mean","°C")
        rows["sensor.b"]=("23","°F")
        with self.assertRaisesRegex(BridgeError,"NUMERIC_UNIT_MISMATCH"):n.snapshot(["sensor.a","sensor.b"],read)
        rows["sensor.b"]=("unknown","°C")
        with self.assertRaises(BridgeError):n.snapshot(["sensor.a","sensor.b"],read)
    def test_sensor_configurations(self):
        op={"action":"group_create","target":"sensor","configuration":'{"name":"Room","entities":["sensor.a","sensor.b"],"type":"mean"}'}
        self.assertEqual(g.parse(op),op)
        with self.assertRaises(BridgeError):g.parse({**op,"configuration":op["configuration"].replace("mean","arbitrary")})
        template={"action":"template_create","target":"sensor","configuration":'{"name":"Room","source":"sensor.a","unit":"°C"}'}
        self.assertEqual(t.parse(template),template)
        with self.assertRaises(BridgeError):t.parse({**template,"configuration":template["configuration"].replace("°C","token")})
