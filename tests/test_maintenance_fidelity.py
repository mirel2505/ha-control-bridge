import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from maintenance_reads import update_details,updates,apps

class MaintenanceFidelityTests(unittest.TestCase):
    def test_progress_and_markers(self):
        a={"installed_version":"1","latest_version":"2","skipped_version":"2","auto_update":False,"in_progress":True,"update_percentage":0}
        self.assertEqual(update_details("off",a),("active","manual","skipped"))
        self.assertEqual(update_details("on",{**a,"in_progress":0}),("active","manual","unverified"))
        self.assertEqual(update_details("off",{**a,"in_progress":False}),("unverified","manual","skipped"))
        self.assertEqual(update_details("unknown",a),("unverified","unverified","unverified"))
        self.assertEqual(update_details("off",{**a,"skipped_version":"1"}),("active","manual","unverified"))
    def test_app_catalog(self):
        out=apps({"addons":[{"slug":"demo","available":False,"detached":True},{"slug":"other","available":True,"detached":False},{"slug":"third","available":1}]})
        self.assertEqual(out["catalog"],{"available":1,"unavailable":1,"unverified":1})
        self.assertEqual(out["attachment"],{"attached":1,"detached":1,"unverified":1})
