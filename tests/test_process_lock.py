import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from process_lock import event_lock


class ProcessLockTests(unittest.TestCase):
    def test_lock_excludes_another_process_and_releases(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test-event.db"

            def try_lock():
                return subprocess.run(
                    [sys.executable, "-c",
                     "from pathlib import Path; from process_lock import event_lock\n"
                     "import sys\n"
                     "with event_lock(Path(sys.argv[1])): print('locked')", str(path)],
                    capture_output=True, text=True, timeout=15,
                )

            with event_lock(path):
                blocked = try_lock()
                self.assertNotEqual(blocked.returncode, 0)
                self.assertIn("already running", blocked.stderr)
            released = try_lock()
            self.assertEqual(released.returncode, 0, released.stderr)
            self.assertEqual(released.stdout.strip(), "locked")
