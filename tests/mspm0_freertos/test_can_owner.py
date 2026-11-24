"""Actual FreeRTOS adapter ordering; fake queues/I/O, no scheduler emulation."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
BUILD = Path(os.environ.get('MSPM0_FREERTOS_BUILD_DIR', ROOT / 'examples/Mspm0FreeRTOS/build'))


class CanOwnerTests(unittest.TestCase):
    def test_reply_application_and_heartbeat_priority_and_queue_bounds(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'can_owner'
            subprocess.run(['gcc', '-std=c99', '-Wall', '-Wextra', '-Werror',
                '-ffunction-sections', '-fdata-sections', '-Wl,--gc-sections',
                '-I' + str(ROOT / 'tests/mspm0_freertos/fakes'),
                '-I' + str(ROOT / 'examples/Mspm0FreeRTOS'),
                '-I' + str(ROOT / 'mspm0'),
                '-I' + str(BUILD),
                str(ROOT / 'tests/mspm0_freertos/can_owner_test.c'),
                '-o', str(binary)], check=True, capture_output=True, text=True)
            for scenario in ('reply', 'application', 'burst', 'busy', 'overflow', 'idle', 'queue'):
                with self.subTest(scenario=scenario):
                    subprocess.run([str(binary), scenario], check=True, capture_output=True)


if __name__ == '__main__':
    unittest.main()
