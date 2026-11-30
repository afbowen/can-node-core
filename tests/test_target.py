"""Compile the real C++ handler against fake ESP32 APIs and test its behavior."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TargetTests(unittest.TestCase):
    def test_target_scenarios(self):
        with tempfile.TemporaryDirectory(prefix='can-fw-target-test-') as directory:
            binary = str(Path(directory) / 'test_target')
            portable = str(Path(directory) / 'heartbeat.o')
            subprocess.run(['gcc', '-std=c99', '-Wall', '-Wextra', '-Werror',
                            '-c', str(ROOT / 'src/CanFwHeartbeat.c'), '-o', portable], check=True)
            subprocess.run([
                'g++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                '-I', str(ROOT / 'tests/fakes'), '-I', str(ROOT / 'src'),
                str(ROOT / 'src/esp32/arduino/CanFwUpdate.cpp'), str(ROOT / 'tests/test_target.cpp'),
                portable, '-o', binary,
            ], check=True, capture_output=True, text=True)
            for scenario in ('confirm', 'deadline', 'late_confirm', 'rollback_error',
                             'pending', 'watchdog', 'transfer', 'lost_ack', 'interrupted', 'sequence', 'crc',
                             'lifecycle', 'lifecycle_timeout', 'lifecycle_abort', 'begin_failure',
                             'write_failure', 'end_failure', 'busy_replies'):
                with self.subTest(scenario=scenario):
                    subprocess.run([binary, scenario], check=True, capture_output=True, text=True)


if __name__ == '__main__':
    unittest.main()
