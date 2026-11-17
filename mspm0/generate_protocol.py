#!/usr/bin/env python3
"""Generate C constants from the existing shared protocol.json without editing it."""
import json
from pathlib import Path
import sys

source = json.loads(Path(sys.argv[1]).read_text())
lines = ["/* Generated from can-fw-update/protocol.json. Do not edit. */",
         "#ifndef AMIGA_PROTOCOL_CONSTANTS_H", "#define AMIGA_PROTOCOL_CONSTANTS_H"]
for group, prefix in (("can_ids", "FW_"), ("commands", "FW_CMD_"),
                      ("result_codes", "FW_RESULT_")):
    for name, value in source[group].items():
        number = int(value, 0) if isinstance(value, str) else value
        lines.append(f"#define {prefix}{name} {number}U")
lines += [f'#define FW_BLOCK_SIZE {source["block_size"]}U',
          f'#define FW_CONFIRMATION_TIMEOUT_MS {source["confirmation_timeout_ms"]}U',
          "#endif", ""]
Path(sys.argv[2]).write_text("\n".join(lines))
