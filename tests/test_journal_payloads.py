import sys
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from system_journal import journal_payload_summary

class JournalPayloadTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("CREATE TABLE operations(operation TEXT,observed TEXT);CREATE TABLE receipts(evidence TEXT)")
    def test_legacy_and_projected_values_are_read_only(self):
        self.db.executemany("INSERT INTO operations VALUES (?,?)",[('{"kind":"yaml"}','{"sha256":"fixture"}'),('{"kind":"system"}',None),('{}','false'),('{}','0'),('{}','"value"')])
        self.db.execute("INSERT INTO receipts VALUES ('{}')")
        before=list(self.db.iterdump())
        self.assertEqual(journal_payload_summary(self.db),{"payloads_valid":True,"payload_scan_complete":True,"invalid_records":0,"invalid_receipts":0})
        self.assertEqual(list(self.db.iterdump()),before)
    def test_malformed_content_is_not_success(self):
        for op,obs in [('[]',None),('{"a":1,"a":2}',None),('{}','NaN'),('{}','1e999'),('{}','{'),('{}',sqlite3.Binary(b'{}')),('x'*65537,None)]:
            self.db.execute("INSERT INTO operations VALUES (?,?)",(op,obs))
        for v in ('[]','{"a":NaN}','x'*1025):
            self.db.execute("INSERT INTO receipts VALUES (?)",(v,))
        self.assertEqual(journal_payload_summary(self.db),{"payloads_valid":False,"payload_scan_complete":True,"invalid_records":7,"invalid_receipts":3})
    def test_scan_is_bounded(self):
        with patch("system_journal.MAX_RECORDS",1):
            self.db.executemany("INSERT INTO operations VALUES (?,?)",[('{}',None)]*3)
            self.assertEqual(journal_payload_summary(self.db),{"payloads_valid":False,"payload_scan_complete":False,"invalid_records":0,"invalid_receipts":0})
