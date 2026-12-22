import subprocess
import sys
from unittest import TestCase
from unittest.mock import patch

from inv.privileges import check_identity


class Privileges(TestCase):
    def test_refuse_elevated_identity(self):
        status = "CapInh:0\nCapPrm:0\nCapEff:0\nCapAmb:0"
        with (
            patch("os.getresuid", return_value=(1000,) * 3),
            patch("os.getresgid", return_value=(1000,) * 3),
            patch("os.getgroups", return_value=[1000]),
        ):
            check_identity(status)
            for fn, ids in [
                ("getresuid", (0, 0, 0)),
                ("getresuid", (1000, 1000, 0)),
                ("getresgid", (1000, 1001, 1001)),
                ("getgroups", [0]),
            ]:
                with patch("os." + fn, return_value=ids), self.assertRaises(SystemExit):
                    check_identity(status)
            for field in ("CapInh", "CapPrm", "CapEff", "CapAmb"):
                with self.assertRaises(SystemExit):
                    check_identity(status.replace(field + ":0", field + ":1"))

    def test_child_inherits_restrictions(self):
        script = """
from inv.privileges import harden
import subprocess,sys
harden()
subprocess.run([sys.executable, '-c', '''
import os
from pathlib import Path
assert os.umask(0) == 0o077
assert 'NoNewPrivs:1' in ''.join(Path('/proc/self/status').read_text().split())
'''],check=True)
"""
        subprocess.run([sys.executable, "-c", script], check=True)
