"""Explicit package/build paths for native MSPM0 regression fixtures."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = Path(os.environ.get('MSPM0_BUILD_DIR', ROOT / 'examples/Mspm0CanEcho/build'))
SUPPORT = ROOT / 'tools/mspm0'
EXAMPLE = ROOT / 'examples/Mspm0CanEcho'
