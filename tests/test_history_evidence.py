import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from system_journal import history_detail

class HistoryEvidenceTests(unittest.TestCase):
    def test_only_matching_update_evidence_is_displayed_as_verified(self):
        for action in ("install_update","install_latest_update"):
            op={"kind":"system","action":action,"target":"update.fixture","version":"2.0"}
            self.assertEqual(history_detail(op,{"installed_version":"2.0"},"done")["verified"],"2.0")
            for evidence,stage in (({"installed_version":"3.0"},"done"),({}, "done"),(None,"done"),({"installed_version":"2.0"},"uncertain")):
                self.assertNotIn("verified",history_detail(op,evidence,stage))
    def test_marker_evidence_matches_action(self):
        for action,wanted,shown in (("skip_update","2.0","2.0"),("clear_skipped_update",None,"Marcaj eliminat")):
            op={"kind":"system","action":action,"target":"update.fixture","version":"2.0"}
            self.assertEqual(history_detail(op,{"skipped_version":wanted},"done")["verified"],shown)
            for evidence,stage in (({"skipped_version":"3.0"},"done"),({}, "done"),({"skipped_version":wanted},"uncertain")):
                self.assertNotIn("verified",history_detail(op,evidence,stage))
            other=None if wanted is not None else "2.0"
            self.assertNotIn("verified",history_detail(op,{"skipped_version":other},"done"))
    def test_large_numbers_do_not_break_local_history(self):
        op={"service":"set_value","entity_id":"number.fixture","prior":10**500,"desired":1}
        self.assertIsNone(history_detail(op,1,"done")["before"])
