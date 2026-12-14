import sys
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import render_local_history
from bridge_actions import PLANS

class HistoryLabelTests(unittest.TestCase):
    def test_persisted_history_does_not_claim_fresh_success(self):
        journal=Mock()
        journal.consistency_summary.return_value={"consistent":True}
        journal.local_history.return_value=[{"id":"a"*32,"kind":"system","stage":"done","expires":123,"detail":{}},{"id":"b"*32,"kind":"system","stage":"uncertain","expires":124,"detail":{}},{"id":"c"*32,"kind":"system","stage":"acknowledged_uncertain","expires":125,"detail":{}}]
        with patch.object(PLANS,"system_journal",journal):
            rendered=render_local_history()
        self.assertIn("Finalizată în jurnal",rendered)
        self.assertIn("Rezultat incert",rendered)
        self.assertIn("Incert · verificat manual",rendered)
        self.assertIn("nu reprezintă o verificare nouă",rendered)
        self.assertNotIn("Reușită",rendered)
        self.assertIn("fără neconcordanțe detectate",rendered)
        journal.local_history.assert_called_once_with(detail=True)
