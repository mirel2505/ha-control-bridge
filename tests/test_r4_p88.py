"""P88 synthetic section moves and conditional presentation edits."""
import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
import dashboard_patch as p
from bridge import BridgeError

def op(raw,edit,result=None,hashed=True):
    data={"edits":[edit]}
    if hashed:data["expected_sha256"]=p.digest(raw)
    if result is not None:data["result_sha256"]=result
    return {"action":"dashboard_patch","target":"dashboard-demo","configuration":json.dumps(data)}

def choice(yes,no):
    return "{{ '"+yes+"' if is_state('binary_sensor.demo', 'on') else '"+no+"' }}"

class Dashboard88(unittest.TestCase):
    def test_move_sections_and_inverse(self):
        item={"type":"grid","column_span":2,"cards":[{"type":"custom:mushroom-template-card","primary":"Demo","opaque":{"fixture":True}}]}
        raw={"views":[{"type":"sections","path":"home","max_columns":3,"sections":[item,{"type":"grid","cards":[]}]},{"type":"sections","path":"other","max_columns":2,"sections":[]}]}
        path=["views",0,"sections"];target=["views",1,"sections"]
        edit={"path":path,"index":0,"move":{"path":target,"index":0}}
        prior,wanted=p.prior_and_desired(op(raw,edit),raw)
        self.assertEqual(wanted["views"][1]["sections"],[item])
        self.assertEqual(wanted["views"][0]["sections"],[raw["views"][0]["sections"][1]])
        self.assertEqual(prior["values"][0]["item_sha256"],p.digest(item))
        observed=p.move_observed(wanted,edit)
        self.assertEqual((observed["source_count"],observed["target_count"]),(1,1))
        self.assertEqual(observed["item_sha256"],p.digest(item))
        inverse={"path":target,"index":0,"move":{"path":path,"index":0}}
        self.assertEqual(p.prior_and_desired(op(wanted,inverse,p.digest(raw)),wanted)[1],raw)
        for key,value in (("path","home"),("path",None),("type","masonry"),("max_columns",1),("max_columns",True)):
            bad=copy.deepcopy(raw);bad["views"][1][key]=value
            with self.assertRaises(BridgeError):p.prior_and_desired(op(bad,edit),bad)
        with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,edit,hashed=False),raw)
    def test_choices(self):
        for kind,field,old,other in (
            ("custom:mushroom-template-card","icon","mdi:home","mdi:home-outline"),
            ("custom:mushroom-template-card","color","red","green"),
            ("custom:mushroom-template-card","badge_icon","mdi:check","mdi:close"),
            ("custom:mushroom-template-card","badge_color","blue","amber"),
            ("custom:mushroom-template-card","badge_text","Pornit","Oprit"),
            ("custom:mushroom-legacy-template-card","icon","mdi:home","mdi:home-outline"),
            ("custom:mushroom-legacy-template-card","icon_color","red","green"),
        ):
            value=choice(old,other);path=["views",0,"cards",0,field]
            card={"type":kind,"primary":"Demo",field:old,"opaque":{"fixture":True}}
            raw={"views":[{"cards":[card]}]};edit={"path":path,"value":value}
            prior,wanted=p.prior_and_desired(op(raw,edit),raw)
            self.assertEqual(p.node(wanted,path)[field],value)
            self.assertEqual(p.node(wanted,path)["opaque"],card["opaque"])
            self.assertEqual(p.prior_and_desired(op(wanted,{"path":path,"value":old},p.digest(raw)),wanted)[1],raw)
            self.assertIn({"path":path,"kind":"typed_field"},p.patch_candidates(wanted)["items"])
            self.assertNotIn(field,p.typed_display_projection(p.node(wanted,path)))
            self.assertTrue(p.card_valid({"type":kind,"primary":"Demo",field:value}))
            for invalid in (value.replace("binary_sensor.demo","input_text.demo"),value.replace("'on'","'secret'"),value.replace("'"+other+"'","'https://example.invalid'"),value+"\n"):
                with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,{"path":path,"value":invalid}),raw)
            wrong=copy.deepcopy(raw);wrong["views"][0]["cards"][0]["type"]="tile"
            with self.assertRaises(BridgeError):p.prior_and_desired(op(wrong,edit),wrong)
            missing=copy.deepcopy(raw);del missing["views"][0]["cards"][0][field]
            with self.assertRaises(BridgeError):p.prior_and_desired(op(missing,edit),missing)
            with self.assertRaises(BridgeError):p.prior_and_desired(op(raw,edit,hashed=False),raw)
