"""P86 Browser Mod popup pagination tests; synthetic dashboard data."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from admin_reads import dashboard_popup_layouts,dashboard_popup_layouts_page
from bridge import BridgeError

def popup(content):
    return {"type":"custom:mushroom-template-card","primary":"Demo","tap_action":{"action":"fire-dom-event","browser_mod":{"service":"browser_mod.popup","data":{"title":"Demo","content":content}}}}

class PopupPage86(unittest.TestCase):
    def test_legacy_and_paginated(self):
        nested=popup({"type":"entity","entity":"sensor.demo"})
        raw={"views":[{"cards":[popup({"type":"vertical-stack","cards":[nested]})]+[popup({"type":"entity","entity":"sensor.demo"}) for _ in range(19)]}]}
        first=dashboard_popup_layouts_page(raw,0,16)
        second=dashboard_popup_layouts_page(raw,16,16)
        paths=[x["path"] for x in first["items"]+second["items"]]
        self.assertEqual(len(paths),21)
        self.assertEqual(len({tuple(x) for x in paths}),21)
        self.assertEqual(paths[0],["views",0,"cards",0,"popup"])
        self.assertEqual(paths[1],["views",0,"cards",0,"popup","cards",0,"popup"])
        self.assertEqual(first["page"],{"offset":0,"limit":16,"next_offset":16,"scan_limited":False})
        self.assertEqual(second["page"],{"offset":16,"limit":16,"next_offset":None,"scan_limited":False})
        self.assertTrue(first["truncated"])
        self.assertFalse(second["truncated"])
        self.assertEqual(dashboard_popup_layouts(raw),{k:v for k,v in first.items() if k!="page"})
        self.assertEqual(dashboard_popup_layouts_page(raw,21,16)["items"],[])
        for offset,limit in ((-1,16),(4001,16),(0,0),(0,17),(True,16)):
            with self.assertRaises(BridgeError):dashboard_popup_layouts_page(raw,offset,limit)
    def test_budget_and_retry(self):
        # A first small popup plus one large but individually bounded popup.
        large={"type":"entities","entities":["sensor.demo"]*1490}
        # Real projection limits cap an individual list at 1000, so make
        # the second item explicitly unprojectable; never skip past it.
        raw={"views":[{"cards":[popup({"type":"entity","entity":"sensor.demo"}),popup(large),popup({"type":"entity","entity":"sensor.demo"})]}]}
        first=dashboard_popup_layouts_page(raw)
        self.assertEqual(len(first["items"]),1)
        self.assertEqual(first["page"]["next_offset"],1)
        blocked=dashboard_popup_layouts_page(raw,1)
        self.assertEqual(blocked["items"],[])
        self.assertTrue(blocked["page"]["scan_limited"])
        self.assertIsNone(blocked["page"]["next_offset"])
        self.assertTrue(blocked["truncated"])
