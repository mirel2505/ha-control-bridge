import sys
import sqlite3
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from system_journal import journal_consistency

class JournalConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("CREATE TABLE operations(id TEXT PRIMARY KEY,stage TEXT,observed TEXT); CREATE TABLE consumed_ids(id TEXT PRIMARY KEY); CREATE TABLE receipts(id TEXT PRIMARY KEY,evidence TEXT)")
    def test_empty_and_valid_history(self):
        self.assertTrue(journal_consistency(self.db)["consistent"])
        self.db.execute("INSERT INTO operations VALUES ('a','done','{}'),('b','uncertain',NULL)")
        self.db.execute("INSERT INTO receipts VALUES ('b','{}')")
        self.db.execute("INSERT INTO consumed_ids VALUES ('c')")
        before=list(self.db.iterdump())
        self.assertEqual(journal_consistency(self.db),{"consistent":True,"records":2,"unresolved":1,"missing_observation":0,"archived_overlap":False,"orphan_receipt":False})
        self.assertEqual(list(self.db.iterdump()),before)
    def test_structural_inconsistency_is_not_success(self):
        self.db.execute("INSERT INTO operations VALUES ('a','done','null'),('b','running',NULL),('c','uncertain',NULL)")
        self.db.execute("INSERT INTO consumed_ids VALUES ('a')")
        self.db.execute("INSERT INTO receipts VALUES ('orphan','{}')")
        self.assertEqual(journal_consistency(self.db),{"consistent":False,"records":3,"unresolved":2,"missing_observation":1,"archived_overlap":True,"orphan_receipt":True})
