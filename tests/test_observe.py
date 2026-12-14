"""No public traffic. Socket peers used by unit tests are fabricated."""
import json
import socket
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch

import psutil
from claude_net import observe as obs

PORT=33101


def conn(ip=None,port=None,*,udp=False,v6=False,status=psutil.CONN_ESTABLISHED):
    return SimpleNamespace(family=socket.AF_INET6 if v6 else socket.AF_INET,
                           type=socket.SOCK_DGRAM if udp else socket.SOCK_STREAM,
                           raddr=(ip,port) if ip is not None else (),status=status)


def proc(*connections):
    obj=Mock()
    obj.net_connections.return_value=list(connections)
    obj.is_running.return_value=True
    return obj


class ObservationTests(unittest.TestCase):
    def sample(self,connections):
        with patch.object(obs.psutil,"Process",return_value=proc(*connections)):
            return obs.sample(lambda:{1234},PORT)

    def test_proxy_only_and_pending(self):
        r=self.sample([conn("127.0.0.1",PORT),conn("127.0.0.1",PORT)])
        self.assertEqual(r,{"status":"proxy_observed","rows":[{"category":"proxy","ip_version":4,
                                                               "port":PORT,"count":2}]})
        r=self.sample([conn("127.0.0.1",PORT,status=psutil.CONN_SYN_SENT)])
        self.assertEqual(r["status"],"unverified")
        self.assertEqual(r["rows"][0]["category"],"proxy_pending")

    def test_public_private_udp_and_privacy(self):
        r=self.sample([conn("127.0.0.1",PORT),conn("127.0.0.1",9999),conn("192.168.1.3",445),
                       conn("8.8.8.8",8443),conn("2606:4700:4700::1111",443,udp=True,v6=True),
                       conn(udp=True),conn("::ffff:9.9.9.9",53,udp=True,v6=True)])
        self.assertEqual(r["status"],"public_peer")
        self.assertEqual({row["category"] for row in r["rows"]},
                         {"proxy","local_other","public_tcp","public_udp","udp_unverified"})
        self.assertTrue(all(set(row)=={"category","count","ip_version","port"} for row in r["rows"]))
        for value in ("192.168","127.0.0","8.8.8","2606:","9.9.9","1234"):
            self.assertNotIn(value,json.dumps(r))

    def test_udp_unestablished_no_peer(self):
        r=self.sample([conn(udp=True,v6=True),conn("127.0.0.1",PORT)])
        self.assertEqual(r["status"],"unverified")
        self.assertIn({"category":"udp_unverified","ip_version":6,"port":None,"count":1},r["rows"])

    def test_empty_denied_incomplete(self):
        for f in (lambda:[],lambda:[1]):
            with patch.object(obs.psutil,"Process",return_value=proc(conn())):
                self.assertEqual(obs.sample(f,PORT)["rows"][0]["category"],"no_samples")
        with patch.object(obs.psutil,"Process",side_effect=[psutil.AccessDenied(),proc(conn("127.0.0.1",PORT))]):
            r=obs.sample(lambda:{2,3},PORT)
        self.assertEqual(r["status"],"unverified")
        self.assertIn("access_denied",{x["category"] for x in r["rows"]})
        with patch.object(obs.psutil,"Process",side_effect=[psutil.AccessDenied(),proc(conn("9.9.9.9",443))]):
            self.assertEqual(obs.sample(lambda:{2,3},PORT)["status"],"public_peer")
        with self.assertRaises(ValueError):obs.sample([1234],PORT)

    def test_recheck_membership_and_pid_reuse(self):
        with patch.object(obs.psutil,"Process",return_value=proc(conn("8.8.8.8",443))):
            r=obs.sample(Mock(side_effect=[{11},{12}]),PORT)
        self.assertEqual(r,{"status":"unverified","rows":[{"category":"changed","ip_version":None,
                                                            "port":None,"count":2}]})
        dead=proc(conn("8.8.8.8",443))
        dead.is_running.return_value=False
        with patch.object(obs.psutil,"Process",return_value=dead):
            self.assertEqual(obs.sample(lambda:{44},PORT)["rows"][0]["category"],"changed")
        with patch.object(obs.psutil,"Process",return_value=proc(conn("8.8.8.8",443))):
            r=obs.sample(Mock(side_effect=[{11},OSError("PRIVATE DETAILS")]),PORT)
        self.assertEqual(r["rows"][0]["category"],"job_unavailable")
        self.assertNotIn("PRIVATE",str(r))


@unittest.skipUnless(sys.platform=="win32","requires a Windows Job object")
class RealJobTest(unittest.TestCase):
    def test_owned_process_connected_to_dedicated_loopback(self):
        try:
            import win32api,win32con,win32job,win32process
        except ImportError:
            self.skipTest("requires pywin32")
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as server:
            server.bind(("127.0.0.1",0));server.listen();server.settimeout(8)
            port=server.getsockname()[1]
            script=("import socket,sys; s=socket.socket();s.connect(('127.0.0.1',int(sys.argv[1])));"
                    "s.settimeout(8);s.recv(1);s.close()")
            job=win32job.CreateJobObject(None,"");hprocess=hthread=None
            try:
                info=win32job.QueryInformationJobObject(job,win32job.JobObjectExtendedLimitInformation)
                info["BasicLimitInformation"]["LimitFlags"]|=win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                win32job.SetInformationJobObject(job,win32job.JobObjectExtendedLimitInformation,info)
                hprocess,hthread,_,_=win32process.CreateProcess(sys.executable,
                    subprocess.list2cmdline([sys.executable,"-B","-c",script,str(port)]),None,None,False,
                    win32con.CREATE_SUSPENDED|subprocess.CREATE_NO_WINDOW,None,None,win32process.STARTUPINFO())
                win32job.AssignProcessToJobObject(job,hprocess)
                win32process.ResumeThread(hthread)
                def owners(): return set(win32job.QueryInformationJobObject(job,win32job.JobObjectBasicProcessIdList))
                with server.accept()[0] as peer:
                    r=obs.sample(owners,port)
                    self.assertIn({"category":"proxy","ip_version":4,"port":port,"count":1},r["rows"])
                    peer.sendall(b"q")
            finally:
                if hprocess:
                    try: win32api.TerminateProcess(hprocess,0)
                    except Exception: pass
                for handle in (hthread,hprocess,job):
                    if handle:handle.Close()


if __name__=="__main__": unittest.main()
