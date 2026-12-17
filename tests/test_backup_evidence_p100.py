"""P100 metadata-only backup proof and managed-file stable read checks."""
import os,sys,tempfile,unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
from system_operations import named_backup,dispatch
from managed_files import stat_revision,snapshot

class Backup100(unittest.TestCase):
    def test_inventory_evidence(self):
        id="a"*32
        now=datetime(2026,12,17,tzinfo=timezone.utc)
        row={"name":"HA Control "+id,"backup_id":"backup_demo","date":now.isoformat(),
             "agents":{"local":{"size":100}},"failed_agent_ids":[],"size_bytes":100}
        def verify(r):
            return named_backup(id,Mock(return_value={"backups":[r]}),now-timedelta(seconds=60),now+timedelta(seconds=60),"backup_demo")
        result=verify(row)
        self.assertIs(result["archive_verified"],False)
        self.assertIs(result["restore_verified"],False)
        for value in (True,0,101,2**53):
            with self.assertRaises(BridgeError):verify({**row,"size_bytes":value})
        with self.assertRaises(BridgeError):verify({**row,"size_bytes":2**53,"agents":{"local":{"size":2**53}}})
    def test_backup_drift_refused_before_service(self):
        send=Mock(return_value={"result":"invalid"})
        with self.assertRaises(BridgeError):dispatch({"action":"backup_full"},"a"*32,ws=Mock(),send=send,prior="valid")
        self.assertEqual(send.call_count,1)
        send.assert_called_once_with("config/core/check_config",{})
    def test_stat_revision_changes_on_content_change(self):
        with tempfile.TemporaryDirectory() as work:
            path=Path(work)/"demo.yaml"
            path.write_text("demo: 1\n")
            before=stat_revision(path.stat())
            path.write_text("demo: 123\n")
            self.assertNotEqual(before,stat_revision(path.stat()))
