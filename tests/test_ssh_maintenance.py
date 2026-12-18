"""P105 synthetic maintenance dispatch; never connects to HA or SSH."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ha_control_bridge"))
from bridge import BridgeError
import system_operations as ops
import ssh_transport as ssh
from operation_registry import OPERATIONS
from bridge_actions import Plans
ID="a"*32
OP={"action":"ssh_maintenance","target":"core_restart"}
PRIOR={"transport":"ssh","connection_revision":"b"*64,"configuration":"valid"}
OBS={"request_accepted":True,"restart_verified":False,"transport":"ssh"}

class SSHMaintenanceTests(unittest.TestCase):
    def test_exact_target_and_full_access(self):
        self.assertEqual(ops.parse(OP),OP)
        self.assertEqual(OPERATIONS[OP["action"]]["required_access"],"full_access")
        for bad in ({"action":"ssh_maintenance"},{**OP,"target":"ha core restart"},{**OP,"configuration":"extra"},{**OP,"target":"core_restart;anything"}):
            with self.assertRaises(BridgeError):ops.parse(bad)
        self.assertFalse(Plans().system_operation_enabled({"writes_enabled":True},"ssh_maintenance"))
    def test_dispatch_prior_and_uncertain_receipt(self):
        send=Mock(return_value={"result":"valid"})
        receipt=Mock()
        with patch.object(ssh,"maintenance_prior",return_value=PRIOR),patch.object(ssh,"run_maintenance",return_value=OBS) as run:
            self.assertEqual(ops.inspect(OP,send=send),PRIOR)
            self.assertEqual(ops.dispatch(OP,ID,send=send,receipt=receipt,prior=PRIOR),("uncertain",OBS))
            run.assert_called_once_with("core_restart",PRIOR)
            receipt.assert_called_once_with({"accepted":True,"transport":"ssh"})
            with self.assertRaisesRegex(BridgeError,"STATE_CHANGED"):
                ops.dispatch(OP,ID,send=send,receipt=receipt,prior={**PRIOR,"connection_revision":"c"*64})
            self.assertEqual(run.call_count,1)
        self.assertEqual({c.args[0] for c in send.call_args_list},{"config/core/check_config"})
        self.assertIsNone(ops.reconcile({"operation":{**OP,"prior":PRIOR},"id":ID},{"accepted":True,"transport":"ssh"}))
    def test_transport_no_retry_or_fallback(self):
        with patch.object(ssh,"maintenance_prior",return_value=PRIOR),patch.object(ssh,"_probe",return_value={"status":"authenticated"}),patch.object(ssh,"_args",return_value=["ssh","root@core-ssh"]),patch.object(ssh.subprocess,"run",return_value=Mock(returncode=255)) as run:
            with self.assertRaisesRegex(BridgeError,"SSH_RESULT_UNCERTAIN"):
                ssh.run_maintenance("core_restart",PRIOR)
            self.assertEqual(run.call_count,1)
            self.assertEqual(run.call_args.args[0],["ssh","root@core-ssh","ha core restart"])
        with patch.object(ssh,"maintenance_prior",return_value=PRIOR),patch.object(ssh,"_probe",return_value={"status":"failed"}),patch.object(ssh.subprocess,"run") as run:
            with self.assertRaisesRegex(BridgeError,"SSH_AUTHENTICATION_REQUIRED"):
                ssh.run_maintenance("core_restart",PRIOR)
            run.assert_not_called()
if __name__=="__main__":unittest.main()
