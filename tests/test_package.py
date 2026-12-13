import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from package_mod import members


class PackageBoundary(unittest.TestCase):
    def test_no_engine_or_repository_data(self):
        paths = members()
        self.assertTrue(any(p.name == 'mod-info.txt' for p in paths))
        self.assertTrue(any(p.name == 'test_mod.py' for p in paths))
        self.assertFalse(any(set(p.parts) & {'references', 'photos', '.git', '.git-local', '__pycache__'} for p in paths))
