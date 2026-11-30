"""Compile and exercise the real ESP32 adapter with fake hardware."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Esp32HeartbeatTests(unittest.TestCase):
    def test_adapter_scheduling_flags_and_update_priority(self):
        with tempfile.TemporaryDirectory() as directory:
            portable = str(Path(directory) / 'heartbeat.o')
            executable = str(Path(directory) / 'heartbeat-test')
            subprocess.run(['gcc', '-std=c99', '-Wall', '-Wextra', '-Werror',
                            '-c', str(ROOT / 'src/CanFwHeartbeat.c'), '-o', portable], check=True)
            subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                            '-I' + str(ROOT / 'tests/fakes'), '-I' + str(ROOT / 'src'),
                            str(ROOT / 'src/esp32/arduino/CanFwUpdate.cpp'),
                            str(ROOT / 'tests/test_esp32_heartbeat.cpp'), portable,
                            '-o', executable], check=True)
            subprocess.run([executable], check=True)


if __name__ == '__main__':
    unittest.main()
