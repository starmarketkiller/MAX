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
from test_cache_pilot_cache_multiprocess_03 import cache

CHILD = """
import sys
from unittest.mock import patch
from test_cache_pilot_cache_multiprocess_03 import cache
def pause(*args):
    print("READY",flush=True)
    sys.stdin.readline()
    raise RuntimeError("test must terminate child")
with patch("jarvis_v1.cache_pilot.persistent_candidate_cache.os.replace",side_effect=pause):
    cache(sys.argv[1]).put("existing","[]")
"""

class Tests(unittest.TestCase):
    def test_dead_writer_recovery(self):
        with tempfile.TemporaryDirectory() as root:
            c=cache(root)
            self.assertTrue(c.put("existing","{}"))
            child=subprocess.Popen([sys.executable,"-c",CHILD,root],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                self.assertEqual(child.stdout.readline().strip(),"READY")
                self.assertTrue((Path(root)/"cache.lock").exists())
                self.assertEqual(len(list(Path(root).glob("*.tmp"))),1)
                # A living writer must not be displaced.
                self.assertIsNone(c.get("existing"))
                child.kill()
                child.communicate(timeout=10)
                self.assertEqual(c.get("existing"),"{}")
                self.assertTrue(c.put("next","[]"))
                self.assertEqual(c.get("next"),"[]")
                self.assertEqual(list(Path(root).glob("*.tmp")),[])
            finally:
                if child.poll() is None:child.kill();child.communicate(timeout=10)
