"""P97 bounded generated numeric formulas, dimension and drift checks."""
import json,sys,unittest,math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from template_operations import parse,config,formula_expression,formula_expected,formula_verify

class Formula97(unittest.TestCase):
    def op(self,mode,**extra):
        c={"name":"Demo","sources":["sensor.a","sensor.b"],"formula":mode,"unit":"kWh",**extra}
        return {"action":"template_create","target":"sensor","configuration":json.dumps(c)}
    def test_formula_and_readback(self):
        for mode,extra,expected in [
            ("min",{},2),("max",{},8),("range",{},6),("median",{},5),
            ("product",{"unit":None},16),("ratio",{"source_unit":"kWh","unit":None},4),
            ("percent",{"source_unit":"kWh","unit":"%"},400),
            ("weighted_sum",{"weights":[0.5,-1]},2),("weighted_mean",{"weights":[1,3]},3.5),
        ]:
            with self.subTest(mode=mode):
                op=self.op(mode,**extra)
                self.assertEqual(parse(op),op)
                desired=config(op)
                self.assertEqual(formula_expected(desired,[8,2]),expected)
                source_unit=desired.get("source_unit",desired["unit"])
                values={"sensor.a":("8",source_unit),"sensor.b":("2",source_unit),"sensor.result":(str(expected),desired["unit"])}
                def read(path):
                    e=path.removeprefix("states/")
                    v,u=values[e]
                    return {"entity_id":e,"state":v,"attributes":{"unit_of_measurement":u}}
                formula_verify(desired,"sensor.result",read)
                expression=formula_expression(desired)
                self.assertIn("is_number(v0)",expression)
                self.assertIn("else none",expression)
                if mode in ("ratio","percent"):self.assertIn("v1 != 0",expression)
                values["sensor.result"]=(str(expected+1),desired["unit"])
                with self.assertRaises(BridgeError):formula_verify(desired,"sensor.result",read)
                values["sensor.result"]=(str(expected),"Wh")
                with self.assertRaises(BridgeError):formula_verify(desired,"sensor.result",read)
                values["sensor.b"]=("unavailable",source_unit)
                with self.assertRaises(BridgeError):formula_verify(desired,"sensor.result",read)
    def test_invalid(self):
        for mode,extra in [("product",{}),("ratio",{"unit":None}),("ratio",{"source_unit":"kWh","unit":"%"}),
                           ("weighted_mean",{"weights":[-1,2]}),("weighted_sum",{"weights":[0,1]}),
                           ("weighted_sum",{"weights":[0.123456,1]}),("weighted_mean",{"weights":[True,2]})]:
            with self.assertRaises(BridgeError):parse(self.op(mode,**extra))
        with self.assertRaises(BridgeError):formula_expected(config(self.op("ratio",source_unit="kWh",unit=None)),[1,0])
    def test_generated_jinja_synthetic(self):
        # This is a local grammar fixture, not a native HA render.
        try:
            from jinja2 import Environment
        except ImportError:
            self.skipTest("Jinja2 not available")
        for mode,extra in [("min",{}),("max",{}),("median",{}),("range",{}),("ratio",{"source_unit":"kWh","unit":None}),
                           ("percent",{"source_unit":"kWh","unit":"%"}),("product",{"unit":None}),("weighted_mean",{"weights":[0.5,2]}),
                           ("weighted_sum",{"weights":[0.5,-2]})]:
            desired=config(self.op(mode,**extra))
            values={"sensor.a":"8","sensor.b":"2"}
            def is_number(x):
                try:return math.isfinite(float(x))
                except (TypeError,ValueError,OverflowError):return False
            env=Environment()
            env.globals.update(states=lambda e:values[e],state_attr=lambda e,k:desired.get("source_unit",desired["unit"]),is_number=is_number)
            template=env.from_string(formula_expression(desired))
            self.assertAlmostEqual(float(template.render()),formula_expected(desired,[8,2]))
            values["sensor.b"]="unavailable"
            self.assertEqual(template.render(),"None")
            if mode in ("ratio","percent"):
                values["sensor.b"]="0"
                self.assertEqual(template.render(),"None")
