import os as _os
import sys as _sys
_SERVER = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _p in (_SERVER, _os.path.join(_SERVER, 'tests')):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
_os.environ['PYTHONPATH'] = _os.pathsep.join([_SERVER, _os.path.join(_SERVER, 'tests')] + [x for x in _os.environ.get('PYTHONPATH', '').split(_os.pathsep) if x])
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from jarvis_v1.cache_pilot.persistent_candidate_cache import PersistentCandidateCache

def cache(root, **kw):
    opts=dict(scope="synthetic",model_digest="a"*64,verifier_digest="b"*64,context_digest="c"*64,max_entries=64)
    opts.update(kw)
    return PersistentCandidateCache(root,**opts)

CHILD = """
import sys
from test_cache_pilot_cache_multiprocess_03 import cache
c=cache(sys.argv[1])
print('READY',flush=True)
sys.stdin.readline()
for i in range(8):
    assert c.put(sys.argv[2]+str(i),'{}')
"""

class Tests(unittest.TestCase):
    def test_two_processes_no_lost_entries(self):
        with tempfile.TemporaryDirectory() as root:
            children=[subprocess.Popen([sys.executable,"-c",CHILD,root,p],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for p in ("a","b")]
            try:
                for c in children:
                    self.assertEqual(c.stdout.readline().strip(),"READY")
                for c in children:
                    c.stdin.write("\n");c.stdin.flush()
                for c in children:
                    out,err=c.communicate(timeout=30)
                    self.assertEqual(c.returncode,0,err)
                self.assertEqual(len(list(Path(root).glob("*.json"))),16)
                for p in ("a","b"):
                    for i in range(8):self.assertEqual(cache(root).get(p+str(i)),"{}")
            finally:
                for c in children:
                    if c.poll() is None:c.kill();c.communicate(timeout=10)
    def test_failed_replace_preserves_previous_entry(self):
        with tempfile.TemporaryDirectory() as root:
            c=cache(root)
            self.assertTrue(c.put("same","{}"))
            with patch("jarvis_v1.cache_pilot.persistent_candidate_cache.os.replace",side_effect=OSError("synthetic failure")):
                self.assertFalse(c.put("same","[]"))
            self.assertEqual(c.get("same"),"{}")
            self.assertEqual(list(Path(root).glob("*.tmp")),[])
    def test_capacity_reduced_when_overwriting_existing_key(self):
        with tempfile.TemporaryDirectory() as root:
            c=cache(root)
            for i in range(5): self.assertTrue(c.put(str(i),"{}"))
            c=cache(root,max_entries=2)
            self.assertTrue(c.put("4","[]"))
            self.assertEqual(len(list(Path(root).glob("*.json"))),2)
            self.assertEqual(c.get("4"),"[]")
