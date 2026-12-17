"""P92 exact existing display fields, availability choices and view options."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

def op(raw,path,value,result=None,hashed=True):
    data={"edits":[{"path":path,"value":value}]}
    if hashed:data["expected_sha256"]=p.digest(raw)
    if result is not None:data["result_sha256"]=result
    return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}

class Display92(unittest.TestCase):
    def assert_roundtrip(self,raw,path,value):
        old=p.node(raw,path)[path[-1]]
        prior,wanted=p.prior_and_desired(op(raw,path,value),raw)
        self.assertEqual(prior["values"][0]["value"],old)
        self.assertEqual(p.node(wanted,path)[path[-1]],value)
        self.assertEqual(p.prior_and_desired(op(wanted,path,old,p.digest(raw)),wanted)[1],raw)
        with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,path,value,hashed=False),raw)
        return wanted

    def test_existing_mushroom_display(self):
        for kind in ("entity","light","climate","number","fan","cover","select"):
            for field,old,new in (("primary_info","name","last-updated"),("secondary_info","state","none"),("icon_type","icon","entity-picture")):
                path=["views",0,"cards",0,field]
                raw={"views":[{"cards":[{"type":"custom:mushroom-"+kind+"-card","entity":"sensor.demo",field:old,"opaque":{"fixture":True}}]}]}
                wanted=self.assert_roundtrip(raw,path,new)
                self.assertEqual(p.node(wanted,path)["opaque"],{"fixture":True})
                self.assertIn({"path":path,"kind":"typed_field"},p.patch_candidates(wanted)["items"])
                bad=copy.deepcopy(raw);bad["views"][0]["cards"][0]["type"]="custom:unknown"
                with self.assertRaises(BridgeError):p.prior_and_desired(op(bad,path,new),bad)
                bad=copy.deepcopy(raw);del bad["views"][0]["cards"][0][field]
                with self.assertRaises(BridgeError):p.prior_and_desired(op(bad,path,new),bad)

    def test_section_density(self):
        raw={"views":[{"type":"sections","path":"home","dense_section_placement":False,"sections":[{"type":"grid","cards":[]}]}]}
        path=["views",0,"dense_section_placement"]
        self.assert_roundtrip(raw,path,True)
        self.assertIn({"path":path,"kind":"section_layout"},p.patch_candidates(raw)["items"])
        bad={"views":[{"type":"masonry","path":"home","dense_section_placement":False,"cards":[]}]}
        with self.assertRaises(BridgeError):p.prior_and_desired(op(bad,path,True),bad)

    def test_view_options(self):
        for field in ("subview","show_icon_and_title"):
            raw={"views":[{"type":"masonry","path":"home",field:False,"cards":[]},{"type":"masonry","path":"other","cards":[]}]}
            path=["views",0,field]
            self.assert_roundtrip(raw,path,True)
            self.assertIn({"path":path,"kind":"typed_field"},p.patch_candidates(raw)["items"])
            bad=copy.deepcopy(raw);bad["views"][1]["path"]="home"
            with self.assertRaises(BridgeError):p.prior_and_desired(op(bad,path,True),bad)
        for views in (
            [{"type":"masonry","path":"home","subview":False,"cards":[]}],
            [{"type":"masonry","path":"home","subview":False,"cards":[]},{"type":"masonry","path":"other","subview":True,"cards":[]}],
            [{"type":"masonry","path":"home","subview":False,"cards":[]},{"type":"masonry","path":"other","visible":[],"cards":[]}],
        ):
            raw={"views":views}
            with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,["views",0,"subview"],True),raw)
        raw={"views":[{"type":"masonry","path":"home","subview":False,"icon":"mdi:home","cards":[]}]}
        with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,["views",0,"subview"],True),raw)

    def test_availability(self):
        raw={"views":[{"cards":[{"type":"custom:mushroom-template-card","primary":"Demo","opaque":"preserved"}]}]}
        path=["views",0,"cards",0,"primary"]
        for predicate in ("has_value('sensor.demo')","not has_value('sensor.demo')","not is_state('sensor.demo', 'on')"):
            value="{{ 'Online' if "+predicate+" else 'Offline' }}"
            wanted=self.assert_roundtrip(raw,path,value)
            self.assertNotIn("primary",p.typed_display_projection(p.node(wanted,path)))
        for predicate in ("has_value('sensor.demo','on')","is_state('sensor.demo')","has_value('input_text.demo')","has_value('sensor.demo') or true"):
            value="{{ 'Online' if "+predicate+" else 'Offline' }}"
            with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,path,value),raw)

    def test_p93_duplicate_fallback_and_url_choice(self):
        raw={"views":[{"type":"masonry","path":"home","subview":False,"cards":[]},{"path":"other","cards":[]},{"path":"other","cards":[]}]}
        with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,["views",0,"subview"],True),raw)
        self.assertFalse(p.choice_template("primary","{{ 'https://example.invalid' if has_value('sensor.demo') else 'Offline' }}"))
        self.assertTrue(p.choice_template("primary","{{ 'Online' if has_value('sensor.demo') else 'Offline' }}"))
