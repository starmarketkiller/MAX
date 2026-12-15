import os as _os
import sys as _sys
_SERVER = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _p in (_SERVER, _os.path.join(_SERVER, 'tests')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
_os.environ['PYTHONPATH'] = _os.pathsep.join([_SERVER, _os.path.join(_SERVER, 'tests')] + [x for x in _os.environ.get('PYTHONPATH', '').split(_os.pathsep) if x])
import subprocess,sys,tempfile,unittest,time
from pathlib import Path
from unittest.mock import Mock
from test_cache_pilot_cache_multiprocess_03 import cache
from jarvis_v1.cache_pilot.single_flight import SingleFlight

CHILD=r"""
import sys,time
from pathlib import Path
from test_cache_pilot_cache_multiprocess_03 import cache
from jarvis_v1.cache_pilot.single_flight import SingleFlight
root=Path(sys.argv[1])
c=cache(root,context_digest="c"*64)
flight=SingleFlight(c,grant_scope="c"*64,timeout=10)
print("READY",flush=True)
sys.stdin.readline()
def produce():
    with (root/"calls.log").open("a") as f:f.write("call\n")
    time.sleep(.25)
    return "{}"
status,raw=flight.execute("same",admit=lambda:True,validate=lambda x:x=="{}",produce=produce)
assert raw=="{}"
print(status,flush=True)
"""
HOLDER="""
import sys,time
from test_cache_pilot_cache_multiprocess_03 import cache
from jarvis_v1.cache_pilot.single_flight import SingleFlight
f=SingleFlight(cache(sys.argv[1]),grant_scope="c"*64)
with f.hold("same"):
    print("LOCKED",flush=True)
    time.sleep(60)
"""
class Tests(unittest.TestCase):
    def test_two_processes_one_producer(self):
        with tempfile.TemporaryDirectory() as root:
            ps=[subprocess.Popen([sys.executable,"-c",CHILD,root],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for _ in range(2)]
            try:
                for p in ps:self.assertEqual(p.stdout.readline().strip(),"READY")
                for p in ps:p.stdin.write("\n");p.stdin.flush()
                states=[]
                for p in ps:
                    out,err=p.communicate(timeout=20)
                    self.assertEqual(p.returncode,0,err)
                    states.append(out.strip())
                self.assertCountEqual(states,["PRODUCED","REUSED"])
                self.assertEqual((Path(root)/"calls.log").read_text().splitlines(),["call"])
            finally:
                for p in ps:
                    if p.poll() is None:p.kill();p.communicate(timeout=10)
    def test_dead_producer_recovery(self):
        with tempfile.TemporaryDirectory() as root:
            p=subprocess.Popen([sys.executable,"-c",HOLDER,root],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                self.assertEqual(p.stdout.readline().strip(),"LOCKED")
            finally:
                p.kill();p.communicate(timeout=10)
            f=SingleFlight(cache(root),grant_scope="c"*64)
            self.assertEqual(f.execute("same",admit=lambda:True,validate=lambda _:True,produce=lambda:"{}"),("PRODUCED","{}"))
    def test_grant_scope_and_consumer_denial(self):
        with tempfile.TemporaryDirectory() as root:
            c=cache(root)
            with self.assertRaises(ValueError):SingleFlight(c,grant_scope="d"*64)
            f=SingleFlight(c,grant_scope="c"*64)
            f.execute("same",admit=lambda:True,validate=lambda _:True,produce=lambda:"{}")
            producer=Mock()
            self.assertEqual(f.execute("same",admit=lambda:False,validate=lambda _:True,produce=producer),("BLOCKED",None))
            producer.assert_not_called()
            other=SingleFlight(cache(root,context_digest="d"*64),grant_scope="d"*64)
            self.assertEqual(other.execute("same",admit=lambda:True,validate=lambda _:True,produce=lambda:"[]"),("PRODUCED","[]"))
