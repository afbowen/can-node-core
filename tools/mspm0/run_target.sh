#!/usr/bin/env bash
# Normal boot only. No flash downloads or NONMAIN changes.
set -euo pipefail
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
target_log_root=${RUN_LOG_DIR:-$PWD/logs}
: "${JLINK_SERIAL:?Set JLINK_SERIAL to the connected probe serial}"
case "$JLINK_SERIAL" in *[!0-9]*|'') echo 'JLINK_SERIAL must be numeric' >&2; exit 1;; esac
mkdir -p "$target_log_root"
target_run_dir=$(mktemp -d "$target_log_root/run-XXXXXX")
cp "$script_dir/reset_halt.JLinkScript" "$target_run_dir/run.JLinkScript"
cat >> "$target_run_dir/run.JLinkScript" <<'SCRIPT'

int BeforeGo(void) {
    U32 control;
    JLINK_MEM_WriteU32(0xE000EDFC, JLINK_MEM_ReadU32(0xE000EDFC) & 0xFFFFFFFE);
    JLINK_CORESIGHT_WriteDP(2, 0x04000000);
    control = JLINK_CORESIGHT_ReadAP(0);
    JLINK_CORESIGHT_WriteAP(0, (control & 0xFFFE3FFF) | 0x00020000);
    JLINK_CORESIGHT_WriteDP(2, 0);
    return 0;
}
SCRIPT
cat > "$target_run_dir/run.jlink" <<'COMMANDS'
exec SetRestartOnClose = 1
exec SetSkipDebugDeInit = 0
exec InhibitConnectRetries = 1
exec DisableFlashBPs
exec DisableFlashDL
connect
h
r
g
exit
COMMANDS
"${JLINK_EXE:-JLinkExe}" -USB "$JLINK_SERIAL" -device MSPM0G3519 -if SWD -speed 1000 \
    -AutoConnect 0 -NoGui 1 -ExitOnError 1 \
    -JLinkScriptFile "$target_run_dir/run.JLinkScript" \
    -CommandFile "$target_run_dir/run.jlink" > "$target_run_dir/run.log" 2>&1
cat "$target_run_dir/run.log"
python3 - "$target_run_dir/run.log" <<'PY'
from pathlib import Path
import sys
log = Path(sys.argv[1]).read_text()
if ('Error:' in log or 'Final SECSTATUS: 0x00000004' not in log
        or 'BeforeGo() start' not in log):
    raise SystemExit('Reset/run was not verified; inspect the J-Link log')
PY
