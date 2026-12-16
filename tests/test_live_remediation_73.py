"""P73 synthetic bounded numerical Template formulas; no native HA."""
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from template_operations import parse,config,formula_expression,source_ids,inspect,verify
import numeric_helpers as numeric

class Remediation73Tests(unittest.TestCase):
    def op(self, **kw):
        return {"action":"template_create","target":"sensor","configuration":json.dumps({"name":"Demo","sources":["sensor.demo_a","sensor.demo_b"],"formula":"difference","unit":"kWh",**kw})}
    def test_formula_contract_and_generated_source(self):
        for mode in ("difference","sum","mean"):
            op=self.op(formula=mode)
            self.assertEqual(parse(op),op)
            desired=config(op)
            self.assertEqual(source_ids(desired),["sensor.demo_a","sensor.demo_b"])
            expression=formula_expression(desired)
            self.assertIn("states('sensor.demo_a')",expression)
            self.assertIn("states('sensor.demo_b')",expression)
            self.assertIn("is_number(v0)",expression)
            self.assertIn("state_attr('sensor.demo_a', 'unit_of_measurement') == 'kWh'",expression)
            self.assertIn("state_attr('sensor.demo_b', 'unit_of_measurement') == 'kWh'",expression)
            self.assertIn("else none",expression)
            self.assertIn({"difference":"v0 - v1","sum":"v0 + v1","mean":"(v0 + v1) / 2"}[mode],expression)
        for kw in ({"formula":"{{ arbitrary }}"},{"formula":"product"},{"sources":["sensor.demo_a"]},{"sources":["sensor.demo_a","sensor.demo_a"]},{"sources":["sensor.demo_a","switch.demo"]},{"sources":["sensor.demo_a","sensor.token"]},{"sources":["sensor.demo_a","sensor.demo_b","sensor.demo_c"]},{"sources":["sensor.demo_a","sensor.bad')"]},{"unit":"secret"},{"expression":"{{ arbitrary }}"}):
            with self.assertRaises(BridgeError):parse(self.op(**kw))
        self.assertIn("state_attr('sensor.demo_a', 'unit_of_measurement') == none",formula_expression(config(self.op(unit=None))))
        legacy={"action":"template_create","target":"sensor","configuration":'{"name":"Demo","source":"sensor.demo_a","unit":"kWh"}'}
        self.assertEqual(parse(legacy),legacy)
    def test_native_numeric_verification_is_ordered_and_unit_bound(self):
        ids=["sensor.demo_a","sensor.demo_b"]
        data={"sensor.demo_a":("12.5","kWh"),"sensor.demo_b":("2.5","kWh"),"sensor.demo_result":("10","kWh")}
        def read(path):
            e=path.removeprefix("states/")
            v,u=data[e]
            return {"entity_id":e,"state":v,"attributes":{"unit_of_measurement":u}}
        numeric.verify(ids,"sensor.demo_result",read,"difference","kWh")
        self.assertEqual(numeric.expected("difference",[12.5,2.5]),10)
        self.assertEqual(numeric.expected("difference",[2.5,12.5]),-10)
        with self.assertRaises(BridgeError):numeric.verify(ids[::-1],"sensor.demo_result",read,"difference","kWh")
        for value in ("unknown","unavailable","nan","inf","0"):
            data["sensor.demo_b"]=(value,"kWh")
            with self.assertRaises(BridgeError):numeric.verify(ids,"sensor.demo_result",read,"difference","kWh")
        data["sensor.demo_b"]=("2.5","Wh")
        with self.assertRaises(BridgeError):numeric.verify(ids,"sensor.demo_result",read,"difference","kWh")
if __name__=="__main__":unittest.main()
