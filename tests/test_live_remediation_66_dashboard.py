"""R4 literal display projection, synthetic only; no HA connection."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from dashboard_patch import typed_display_projection, patch_candidates
from admin_reads import dashboard_projection

class DashboardTypedProjectionTests(unittest.TestCase):
    def test_existing_mushroom_literals(self):
        for kind in ("custom:mushroom-template-card","custom:mushroom-legacy-template-card"):
            card={"type":kind,"primary":"Camera 1","secondary":"21 °C","icon_color":"blue","fill_container":False,"multiline_secondary":True}
            expected={k:v for k,v in card.items() if k!="type"}
            self.assertEqual(typed_display_projection(card),expected)
            self.assertEqual(dashboard_projection(card),card)
            candidates=patch_candidates({"views":[{"cards":[card]}]})
            self.assertEqual({i["path"][-1] for i in candidates["items"]},set(expected))
    def test_opaque_fields_stay_filtered(self):
        card={"type":"custom:mushroom-template-card","primary":"{{ states('sensor.demo') }}","secondary":"https://example.invalid/path","icon_color":"{{ states('sensor.demo') }}","fill_container":"true","multiline_secondary":1,"tap_action":{"action":"fire-dom-event","browser_mod":{"service":"browser_mod.popup","data":{"content":{"type":"tile"}}}}}
        self.assertEqual(typed_display_projection(card),{})
        self.assertEqual(typed_display_projection({"type":card["type"],"icon_color":"a"*40}),{})
        result=dashboard_projection(card)
        self.assertEqual(result,{"type":card["type"]})
    def test_native_and_unknown_types(self):
        self.assertEqual(dashboard_projection({"type":"heading","heading":"Temperatura"}),{"type":"heading","heading":"Temperatura"})
        for kind in ("custom:unknown-card","tile","custom:mushroom-title-card"):
            card={"type":kind,"primary":"Camera","secondary":"21 °C","heading":"Test","fill_container":True,"icon_color":"blue"}
            self.assertEqual(typed_display_projection(card),{})
    def test_mushroom_other_fields(self):
        card={"type":"custom:mushroom-light-card","primary":"Camera","icon_color":"red","fill_container":True,"multiline_secondary":False}
        self.assertEqual(typed_display_projection(card),{"icon_color":"red","fill_container":True,"multiline_secondary":False})

if __name__=="__main__":unittest.main()
