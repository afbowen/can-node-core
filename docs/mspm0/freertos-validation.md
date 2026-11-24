# FreeRTOS hardware qualification

The application uses the validated Amiga MSPM0G3519 board configuration:
16 MHz HFXT, 32 MHz CPU, 40 MHz CAN clock, PA12 TX / PA13 RX, Classic CAN at
500 kbit/s, node 1. Lighting enables remain low. `FW_NODE_TYPE` is application
metadata only; it does not change CSC, the image header or the update protocol.
Node ID is compile-time configuration for now; no shared nonvolatile settings
or additional configuration storage are introduced.

**Current finding — 2026-11-24:** the read-only boot-34 snapshot explains the fallback. FreeRTOS
was durably confirmed at boot 22 and remained selected/healthy through boots 25,
26 and 27. Boots 28–30 accumulated three starts without a healthy journal record;
CSC selected the intact NoRTOS previous image at boot 31. Both application hashes
and journal CRCs still match the saved artifacts. No firmware correction is
justified by this evidence. The physical reason for those incomplete starts remains
unknown; the unreliable barrel connector is a possible, unconfirmed explanation.

The controlled repeat restored unchanged FreeRTOS build 1 as confirmed boot 35.
Independent image hashes and sealed journal records prove persistent selection
through three requested power cycles (boots 36–38), overnight reassembly (39),
and two commanded software resets (40/41). Every start has its expected healthy
record; the latest verified record is generation 102, boot 41, confirmed slot 1,
previous slot 0, attempts `[0, 0]`. The final read-only capture resumed the CPU.

**Final result:** ready to freeze this unchanged image as the **development
reference baseline** for the Amiga board configuration. USB-CAN disappeared after
the boot-41 capture; the operator subsequently confirmed an intervening power
interruption, explaining the next observed boot 42. A final CAN-only check at
boot 42 passed 48 PINGs, 20 correct echoes and zero CAN errors/counter increases
or bus-off. Boot 41 remains the last directly fingerprinted executable and raw
journal snapshot; PING alone does not identify boot 42's executable. No further
reset, transfer or debugger attachment is required. This result does not qualify
production brownout behavior or another board. Heartbeat and monitor are next
milestones and have not been implemented. No Git merge or release tag is made by
this validation record.

### Controlled-repeat evidence

| Check | Evidence |
| --- | --- |
| Unchanged artifact | FreeRTOS build 1, 20,280 bytes; SHA256 `b794cbee49cba3bbd120cb3580a113d606b7bdc3be9ba954a974d6ef5104c2eb`; CRC32 `0x9493f4c0` |
| Durable confirmation | Boot 35, generation 90, confirmed slot 1 / previous slot 0, IDLE, no candidate, attempts `[0, 0]` |
| Beyond trial deadline | 130-second observation: 516 PINGs, 20 correct changing-payload echoes, zero CAN errors |
| Requested power cycles | Boots 36/37/38: startup → healthy generations 91/92, 93/94, 95/96; all select FreeRTOS slot 1 |
| Overnight reassembly | Boot 39: generations 97/98; also independently recovered boot-38 records 95/96 |
| Software resets | Exactly two native TI System-Level Warm Resets: 39 → 40 → 41; startup/healthy records 99/100 and 101/102, attempts clear after each |
| Final independent identity | Boot 41: exact vectors/header, complete image SHA256/CRC, VTOR `0x4000`, SECSTATUS `0x1405`, physical application `0x44000`; scalar and block handoff reads agree |
| Preserved fallback | Physical slot 0 NoRTOS build 2, 10,616 bytes; SHA256 `49095e0be78d888614aa6dfd261cb527b0de49cce96226a297ee3c1e97328168`, CRC32 `0x48d6f755` |
| CAN before final capture | Boot 41: 48 PINGs, 20 correct echoes, zero errors/counter increases or bus-off |
| Final CAN after reported power interruption | Confirmed boot 42: 48 PINGs, 20 correct echoes, zero errors/counter increases or bus-off; no new debugger capture |
| Offline regression | 146 tests passed: 111 MSPM0, 16 FreeRTOS/service, 19 host/ESP32; 12 additional native diagnostic guard cases passed offline |

Power-cycle 1 had no voltage measurements. Cycles 2/3 used operator-confirmed
isolation of all known power paths for at least 60 seconds, also without voltage
measurements. These are timed-isolation results, not measured rail-discharge
results. The earlier boot-26 cycle retains its separate measured-discharge proof.
No runtime firmware correction, CSC/NONMAIN programming or direct journal write
was needed; writes were limited to the approved CAN restore and normal CSC
startup, confirmation and healthy records. The following sections retain the
chronological investigation, including failed diagnostic checks and their
subsequent independent verification.

## Persistence investigation — 2026-11-23

**The intended final selection was FreeRTOS build 1.** The deliberate timeout
rollback (17 → 18) and stalled-app watchdog rollback (19 → 20) both preceded
normal confirmed installations: NoRTOS build 2 at boot 21, then FreeRTOS build 1
at boot 22. No later install or deliberate rollback is recorded. The last boot-22
observation was confirmed at uptime 23 seconds. Thus the observed NoRTOS boot 32
is not explained merely by ending the sequence on an intentional rollback test.

The confirmation evidence has three levels:

1. The saved host report records a pending boot 22, successful explicit CONFIRM,
   then `pending=false` PING replies from the same boot. PING/echo cannot identify
   the executable and `test_boot_can.py --image` does not compare target bytes.
2. The production pending-state CONFIRM path calls `fw_platform_confirm()`, which
   writes a BOOT_IDLE record selecting the running slot, clears its attempts,
   retains the previous confirmed slot, and reads back the complete sealed record
   before acknowledging. This is stronger than simply setting a RAM flag.
3. No independent raw journal snapshot was saved at confirmation or after the
   cold cycles. The boot-32 XDS110 read captured identity/mapping/handoff, not
   journal history or the other application. Historical durable state cannot be
   reconstructed conclusively from those captures alone.

The unchanged boot policy allows three confirmed-image startup attempts. Healthy
polling clears the attempt count after ten seconds. From a fresh boot-22
confirmation with zero attempts, rapid starts 23/24/25 consume attempts 1/2/3;
start 26 selects the previous image if none reached the health acknowledgement.
Consequently, power/contact bounce could legitimately cause fallback. The
22 → 25 and later 27 → 32 counter jumps do not establish that this happened,
nor distinguish startup crashes, image validation failure or other reset causes.
There are no saved observations of boots 23/24 or hardware reset-cause records.
The initial 22 → 25 jump alone would not select the previous image from a fresh
confirmation; if boot 25 ran the expected image and durably acknowledged health,
its long observed uptime should have cleared those attempts. Later unobserved
resets, actual image identity and durable health records therefore matter.

An offline replay through the production C journal/backend/image/boot-policy
model reproduced installs, both deliberate rollbacks and the final normal
install. It ends at boot 22 with FreeRTOS confirmed in physical slot 1 and
NoRTOS previous in slot 0. Five resets with ten-second healthy acknowledgement
retain FreeRTOS; four starts without it select NoRTOS on the fourth. The replay
models storage/policy, not FreeRTOS execution or analog power. Its report is
`build/freertos-persistence-20261123/policy-replay.json`.

**Before the journal capture, existing evidence did not conclusively demonstrate FreeRTOS persistence over
a fully discharged cold cycle.** Boot 15 remained confirmed beyond 120 seconds
without a reset, but the cold-cycle boots lacked executable identity. A firmware
defect is not yet established; preserve the current evidence before reinstalling.

### Prepared next capture and persistence test

The next operation is a non-resetting, non-programming XDS110 snapshot, using the
previously qualified 500 kHz connection and reset/halt guards. Read VTOR,
SECSTATUS, handoff and identity, briefly halt with watchdog debug-stop verified,
read the 2 KiB journal and 20,304-byte prefixes of both physical application
slots, then immediately resume. This covers all saved application artifacts.
There are no flash-controller commands, RAM helpers, symbol loads, reset calls,
CSC/NONMAIN reads or target-memory writes. Stop on unexpected identity, mapping,
execution state or tool behavior. The host runner is capped at 20 seconds for
DSS plus a five-second USB enumeration; request contact only after preparation.

[TI SLAU846F §6.5.2](https://www.ti.com/lit/pdf/slau846) states that ECC errors
from debug accesses are not reported. Raw journal bytes are diagnostic evidence;
invalid records and FF bytes do not establish genuine blank state. The offline
[decoder](../../tools/mspm0/decode_journal.py) checks commit, body CRC, metadata
constraints and modular generation order against production `journal.c`:

```sh
python3 tools/mspm0/decode_journal.py \
  build/freertos-persistence-20261123/xds110-baseline/capture-01/journal.bin \
  --output build/freertos-persistence-20261123/journal.json
```

Compare the latest record and surviving history with boot handoff, physical
mapping, complete captured image sizes/CRCs and known artifact hashes before
any update. If a journal image exceeds the captured prefix, do not infer its CRC
validity; prepare another bounded read. Preserve the snapshot and stop if it
shows an unexpected state.

If the snapshot does not resolve persistence, use a separately built temporary
FreeRTOS diagnostic application, leaving existing binaries/example untouched.
It must identify itself from its application task and report freshly loaded
journal state over the existing application CAN path, without changing updater
commands or image format. Review/approve the CAN install before BEGIN; require
identity while pending, then explicit CONFIRM and a fresh BOOT_IDLE journal
selection matching the image CRC. Observe beyond 120 seconds. Request each
fully discharged cold cycle separately, with SWD and powered CAN disconnected;
require identity, durable selection, healthy attempts cleared and 20 echoes after
each boot. After three clean cycles, separately request one software and one
watchdog reset of the already-confirmed healthy image, allowing more than ten
healthy seconds between resets. Stop and preserve evidence on any fallback;
do not automatically reinstall. Requalify the unchanged normal example before
freezing it if a temporary fixture was used.

Offline preparation passed **145 tests**: 111 MSPM0 (including five new decoder
checks against the production C loader), 15 FreeRTOS/service and 19 host/ESP32.
The existing firmware sources/binary baselines remain unchanged. Current host
inspection initially found no `can0` and no XDS110 USB device. The new capture script's
syntax compiled successfully without opening a debug server or probe. The fresh
no-connect DSS option audit stopped at probe initialization and must be completed
after USB reconnection, before requesting TC2070 contact.

The operator subsequently reported at least one controller power cycle in
transit and restored power/CAN. A fresh precheck found confirmed boot 34 with
three stable PINGs, 20 matching echoes, and zero raw errors or counter increases.
The LaunchPad was reconnected with TC2070 off the PCB. XDS110 `MG000001`, firmware
3.0.0.45, enumerated correctly; the fresh native option/syntax audit then passed
with both target sessions disconnected. The snapshot is now prepared against
boot 34. No additional controller power cycle is requested. No target attach,
reset or CAN update was performed during this preparation.

### Read-only capture findings

The boot-34 snapshot succeeded without reset or programming. The native tool
verified the running G3519, watchdog debug-stop, VTOR `0x4000`, SECSTATUS `0x405`
and matching handoff before halting. It resumed after 1174.387 ms, before saving
files. The latest journal record is generation 86 at `0x41d03d40`, confirmed slot
0, BOOT_IDLE, no candidate/previous, valid mask 3 and attempts `[0, 3]`.

All 22 surviving records, generations 65–86, pass the production commit/CRC/
metadata rules. Relevant transitions are:

| Generation | Boot | Durable state |
| --- | --- | --- |
| 66 | 21 | FreeRTOS slot 1 published as verified candidate |
| 67 | 22 | Slot 1 trial; slot 0 still confirmed |
| 68 | 22 | Slot 1 confirmed; previous slot 0; attempts `[0, 0]` |
| 69–71 | 23–25 | Slot 1 retained; attempts rise to 1, 2, 3 |
| 72 | 25 | Slot 1 healthy acknowledgement clears attempts to zero |
| 73–74 | 26 | Slot 1 retained across the controlled AC cycle; healthy acknowledgement clears its attempt |
| 75–76 | 27 | Slot 1 retained and durably acknowledged healthy again |
| 77–79 | 28–30 | Slot 1 retained; attempts rise to 1, 2, 3 with no healthy record |
| 80 | 31 | Existing startup-attempt policy selects previous slot 0; slot 1 stays valid with attempts 3 |
| 81–86 | 32–34 | Slot 0 retained; healthy records clear its own attempts |

Physical slot 0 contains the complete 10,616-byte pinned NoRTOS build 2:
CRC32 `0x48d6f755`, SHA256
`49095e0be78d888614aa6dfd261cb527b0de49cce96226a297ee3c1e97328168`.
Physical slot 1 contains the complete 20,280-byte pinned FreeRTOS build 1:
CRC32 `0x9493f4c0`, SHA256
`b794cbee49cba3bbd120cb3580a113d606b7bdc3be9ba954a974d6ef5104c2eb`.
Both CRCs agree with the journal. Sizes/CRCs remain unchanged through records
66–86. There is no missing confirmation, image invalidation or trial-timeout
transition in the recorded fallback sequence.

This evidence establishes durable FreeRTOS confirmation and persistent slot-1
selection/health across the earlier operator-confirmed cold cycle to boot 26.
The fallback at boot 31 is the expected policy response to the recorded start
budget, rather than the intended end state of the earlier deliberate rollback
tests. It is not evidence that confirmation was lost on power-off.

The journal contains neither reset causes nor timestamps. It does **not** prove
why boots 28–30 lacked a healthy record: early power interruption, startup failure
or failure to persist health cannot be distinguished from these records alone.
The reported lost/unstable power is compatible with the sequence, not a proven
physical cause. No implementation defect has been established.

Capture files are in
`build/freertos-persistence-20261123/xds110-baseline/capture-01/`: raw journal,
decoded records, application prefixes, identity, CRC/hash comparison and native
log. The post-attach report `xds110-baseline/after-attach-boot34.json` passed 48
PINGs, 20 matching echoes, unchanged confirmed boot 34, zero raw errors, unchanged
error counters and no bus-off. No target flash was written during this capture.

A service/model regression now reproduces the observed healthy-reset → exhausted
startup-budget → fallback sequence while checking that both images remain valid
and the FreeRTOS image bytes remain unchanged. **146 offline tests pass**: 111
MSPM0, 16 FreeRTOS/service and 19 host/ESP32. No embedded source/binary, CSC,
NONMAIN, image format, protocol or flasher change was needed.

### Approved controlled repeat — preparation

The operator approved restoring the unchanged 20,280-byte FreeRTOS build 1 with
SHA256 `b794cbee49cba3bbd120cb3580a113d606b7bdc3be9ba954a974d6ef5104c2eb`.
The barrel connector is mechanically unreliable per the operator; resulting
interruptions/brownouts remain a hypothesis, not a confirmed cause. Keep the
barrel stationary and switch the supply at AC for subsequent requested cycles.
Retain the forensic snapshot and failed reports before beginning the repeat.

A fresh pre-restore check still found confirmed boot 34 with stable uptime and
zero CAN errors. All 146 offline tests passed again. The prepared transaction
refuses BEGIN unless the image hash matches and confirmed boot 34 is current.
Its only MAIN erase scope is the 20 inactive physical-slot-1 application sectors
`0x44000–0x48fff`; programming covers `0x44000–0x48f37`. Journal writes are only
the existing updater/CSC workflow within `0x41d03800–0x41d03fff`. Preserve both
CSC copies, NONMAIN and the NoRTOS slot-0 fallback.

The bounded local command is:

```sh
python3 build/freertos-persistence-20261123/restore-and-identify.py
```

It uses the unchanged host's transfer/verification methods, leaves boot 35
pending, and invokes the audited read-only XDS110 capture. Require exact
FreeRTOS vectors/header and both full-image hashes/CRCs, matching slot-1 mapping,
and a committed BOOT_TRIAL record before allowing the separate command:

```sh
python3 build/freertos-persistence-20261123/confirm-can.py
```

CONFIRM is guarded by the saved independent identity/journal proof and a fresh
pending boot-35 PING with adequate remaining deadline. No automatic reinstall,
fallback suppression, debugger reset or debugger programming is included. The
connector is requested only after preparation and explicitly released after the
capture. These local scripts, transaction logs and exact hashes are retained
under the private artifact directory; this section records preparation, not a
completed restore or persistence result at the time of preparation.

#### Controlled restore results

The approved CAN transfer completed without errors, producing pending boot 35.
Before CONFIRM, the non-resetting native capture identified physical slot 1,
SECSTATUS `0x1405`, VTOR `0x4000`, the exact FreeRTOS build-1 vectors/header and
full SHA256. The slot-0 NoRTOS hash/CRC remained unchanged. The pending record is
generation 89 at `0x41d03e00`: BOOT_TRIAL, candidate 1, confirmed 0, valid mask 3,
attempts `[0, 0]`. CPU halt/read/resume took 1182.599 ms. TC2070 was explicitly
released immediately afterward. Evidence: `xds110-trial/capture-01/` and
`trial-install.json` under the controlled-repeat artifact directory.

Only after that independent proof, `confirm-can.py` sent CONFIRM for boot 35.
The fresh before/after PINGs showed the same boot and uptime 26 seconds, changing
from pending to confirmed. There were no raw CAN errors or counter increases.
`confirmation.json` preserves the proof and exchange result. Independent raw
journal readback is a separate next check, not inferred from this ACK alone.

The subsequent unchanged-boot observation ran for 130 seconds, from uptime 86
through 217. It passed 516 PINGs, 20 changing-payload echoes, zero raw CAN errors,
unchanged error counters and no bus-off. Reports are
`confirmed-boot35-observe.json` and `confirmed-boot35-observe.log`. The repeat
has not requested a physical power cycle or performed a debugger reset yet.

The separate read-only confirmation snapshot then succeeded. Generation 90 at
`0x41d03e40` durably selects physical slot 1 as confirmed and slot 0 as previous,
with BOOT_IDLE, no candidate, valid mask 3 and attempts `[0, 0]`. Both full-image
hashes/CRCs match the saved references; SECSTATUS is `0x1405` and VTOR `0x4000`.
Halt/read/resume took 1172.106 ms. Evidence is in
`xds110-confirmed-boot35/capture-01/`. This directly verifies durable selection
after the earlier CAN ACK. A separate post-read check passed another 48 PINGs,
20 real echoes and zero errors with unchanged confirmed boot 35 (final uptime
708 seconds): `confirmed-boot35-after-read.json`.

Cold cycle 1 of 3 is now requested, expecting boot 36 and journal generations
91 (startup) and 92 (healthy acknowledgement). TC2070 must be completely off
the PCB, powered USB-CAN disconnected, the barrel stationary, and AC switched
once after Vref falls below 0.1 V. Record restored Vref and nRST before bringing
CAN back up. Do not infer completion or repeat a missed step without reporting.
No CAN requests run while the operator performs the physical cycle.

The operator replied `Done` for cycle 1. CAN returned exactly the expected
confirmed boot 36: 48 stable PINGs, 20 matching echoes, zero raw errors, unchanged
error counters and no bus-off, with uptime 61–74 seconds. Report:
`cold1-boot36-can.json`. Image identity and the generation-92 healthy journal
record still require the prepared read-only capture. Numerical voltages were not
supplied with the completion reply; explicit confirmation of the discharge/
restored-rail checks was requested before classifying this cycle as fully cold.
No additional cycle or reinstall was requested.

The operator then reported that a DVM is no longer available. Cycle 1 is therefore
an operator-reported power cycle with unmeasured voltages, not a measured
below-0.1-V cold-cycle result. Do not repeat it immediately or invent voltage
readings. Image/journal inspection can proceed unchanged. For further requested
cycles, disconnect TC2070 and powered USB-CAN, leave the barrel stationary, and
remove AC for a conservative 60-second interval. Record the isolation and interval
separately from voltage measurement; timed isolation does not measure rail decay.
The earlier boot-26 cold cycle retains its original measured-discharge evidence.

#### Power-cycle repeat results and overnight checkpoint

| Cycle | Operator report | Boot/CAN | Independent image and journal |
| --- | --- | --- | --- |
| 1 | Power cycle completed; voltage readings unavailable | Expected boot 36; 48 PINGs + 20 echoes before and after inspection; zero errors | Exact FreeRTOS build-1 hash in slot 1; generation 91 startup → 92 healthy; attempts `[0, 0]`; fallback intact |
| 2 | All known power paths isolated, AC off ≥60 seconds; voltages unmeasured | Expected boot 37; 48 PINGs + 20 echoes before and after inspection; zero errors | Exact FreeRTOS build-1 hash in slot 1; generation 93 startup → 94 healthy; attempts `[0, 0]`; fallback intact |
| 3 | All known power paths isolated, AC off ≥60 seconds; voltages unmeasured | Expected confirmed boot 38; 48 PINGs + 20 echoes, zero errors; uptime 23–35 seconds | Initially deferred for overnight teardown; the next day's boot-39 and boot-41 captures independently recovered generation 95 startup → 96 healthy, confirmed slot 1, attempts `[0, 0]` |

Cycle-1/2 read-only captures are `xds110-cold1-boot36/capture-01/` and
`xds110-cold2-boot37/capture-01/`, with halt times 1175.208 and 1176.429 ms.
CAN reports are `cold1-boot36-can.json`, `cold1-boot36-after-read.json`,
`cold2-boot37-can.json`, `cold2-boot37-after-read.json`, and
`cold3-boot38-can.json`. Both full-image hashes and CRCs remained unchanged in
the completed inspections. No unexpected boot count, fallback or CAN error
occurred during the controlled repeat.

**Paused at the operator's request for overnight teardown.** All host CAN checks
finished and stopped. No controlled software reset has been executed and no
further firmware transfer is planned. Teardown instructions were: TC2070 off,
unplug USB-CAN, switch the 12 V supply off at AC, then pack/move the barrel.
Actual shutdown/reassembly is not inferred from the request, and this teardown
is not counted as another validation cycle.

On resumption, establish a fresh CAN boot identity before any debugger operation.
The next power-up may legitimately advance the counter. Preserve the existing
captures and prepare a new guarded read for the actual boot; do not reuse stale
boot-38 bindings or overwrite an old capture. Read the surviving journal history
to verify boot 38's selection/healthy record. Then finish the explicitly requested
controlled software-reset validation using TI's native warm-reset mechanism,
with exact image/journal proof and cleared startup attempts between resets.
Native reset metadata and syntax have been reviewed offline, but the prepared
reset scripts are **not hardware-qualified or executed**. Their current expected
boot bindings must be reviewed again after reassembly. Do not declare the
reference baseline frozen until the remaining checks are complete. Heartbeat
and monitor implementation remain deferred.

#### Resumption — 2026-11-24

The reset commands below are the historical test sequence, not instructions to
repeat it. Both planned reset cases have now been issued once. Their private
scripts are bound to old boot numbers and must not be reused on another state.

The operator reassembled/powered the board with TC2070 off the PCB. Fresh CAN
inspection returned confirmed boot 39, consistent with one power-up after the
boot-38 teardown checkpoint, and passed 20 changing-payload echoes with zero
raw errors/counter increases. XDS110 `MG000001`, firmware 3.0.0.45, enumerated
correctly. No target attach, reset or transfer was performed during preflight.
The new artifact directory is `build/freertos-persistence-20261124/`; previous
captures remain unchanged.

A fresh read is prepared for boot 39, expected generation 98, including exact
FreeRTOS/fallback hashes and generations 95/96 (boot-38 startup/healthy) and
97/98 (overnight boot-39 startup/healthy). It must pass before any reset.
Do not repurpose yesterday's stale boot bindings. All 146 offline tests passed
again, and the native script compiled without opening a debug server or probe.

The unchanged CAN protocol has no reboot command. The requested controlled
software-reset test therefore uses the installed TI DSS `ResetType` named
`System Reset`, described by the installed driver as `This is a System-Level
Warm Reset`. This is an **intentional** reset after guarded non-resetting attach;
no firmware download, mass erase, NRST assertion, factory/security operation or
arbitrary register write is included. TI's shipped reset callback releases its
transient debug reset handshake. The script resumes an expected initial
post-reset halt through the native API, and stops without another resume/reset
if any secondary halt, unexpected boot count, mapping, identity, cause or native
error occurs. `RSTCAUSE.ID` is read-to-clear; raw before/after values and whether
debug reads actually clear it are retained, without inferring historical causes.

To reduce connector holds, the prepared command can combine a verified snapshot
with one explicit native warm reset:

```sh
python3 build/freertos-persistence-20261124/verify-and-software-reset.py 1
```

Case 1 expects verified boot 39 / generation 98 before reset and running boot 40
afterward. Require a clean CAN observation and generation-100 healthy record
before case 2 (boot 40 → 41). A final independent read must verify generation
102, both attempts cleared and the unchanged images. Normal CSC boot/health
journal records are the only flash writes expected during these resets. The
software-reset path remains unexecuted until the explicitly described connector
hold; these are prepared expectations, not results.

#### First software reset: retained diagnostic failure and independent proof

The first combined hold's read-only stage passed. Boot 39 ran the exact FreeRTOS
build 1 in slot 1, with unchanged fallback and generation 98 healthy. Records
95/96 establish boot 38's startup/healthy selection, completing the deferred
third power-cycle journal check; records 97/98 cover the overnight boot 39.
The normal journal rollover retained records 81–98. Evidence:
`build/freertos-persistence-20261124/xds110-resume-boot39/capture-01/`.

The native script then issued exactly one explicit warm reset. Its single
postcondition check after a fixed 1.5-second delay failed with
`Application identity/mapping/handoff differs`. It stopped, released the
connector, and did not retry/reset/reinstall. This report remains **FAIL** in
`software-reset/case1/native.log`. The failed comparison's individual values
were not logged, so its exact cause cannot be established retrospectively.
Do not claim that a timing race or firmware defect was proven.

Three diagnostic PINGs returned confirmed boot 40. A separate observation then
passed 48 PINGs and 20 echoes with zero errors. A new non-resetting read captured
every live guard input before halting: VTOR `0x4000`, SECSTATUS `0x1405`, watchdog
debug control zero, matching boot-40 handoff/inverse, slot 1 and stage 2. The full
images retained both reference hashes/CRCs. Generation 99 records boot-40
startup with attempts `[0, 1]`; generation 100 records healthy confirmed slot 1
with previous slot 0 and attempts `[0, 0]`. Thus **firmware persistence through
the commanded reset is independently verified**, despite the immediate test
check's failure. There is no extra boot, fallback, image change or missing health
acknowledgement in this transition. Evidence:
`xds110-warm-diagnostic-boot40/capture-01/` and
`after-unexpected-warm-boot40-can.json` under the 2026-11-24 artifact directory.

Before reset, the debugger returned RSTCAUSE 12 twice. Although the SDK documents
the CPU field as read-to-clear, these debug reads did not demonstrate clearing;
the value cannot attribute the new reset's origin. Raw values and this limitation
are retained rather than interpreted as a new external-reset event.

Only the private host diagnostic was revised: the remaining planned reset's
script saves all observed post-reset states and allows up to five seconds for
two consecutive samples meeting the **same strict** readiness conditions. It
stops immediately on an unexpected boot/selected slot, secondary halt or native
error. Vectors/header and independent full-image/journal proof remain required.
No firmware, CSC, image format, wire protocol, flasher or flash guard changed.
The original script/manifests/logs remain unchanged. Twelve pure native guard
cases passed without opening a debug server, and all 146 offline regressions
passed again. The remaining command is prepared, not executed:

```sh
python3 build/freertos-persistence-20261124/run-software-reset-v2.py 2
```

It permits only case 2, requires the independently captured boot-40/generation-100
proof, and expects boot 41. Final generation-102 healthy selection, exact image
identity and clean CAN operation still need verification before freezing.

#### Second software reset and final independent capture

The second native System-Level Warm Reset issued once, advancing boot 40 to 41.
The revised immediate diagnostic again stopped, retaining its FAIL result. At
22 and 99 ms, the recorded state was pre-application: SECSTATUS `0x4`, VTOR zero
and empty handoff. At 169 ms, SECSTATUS was `0x1405` and VTOR `0x4000`, but the
five-word block read returned the handoff magic repeatedly in the first four
words, followed by stage 2. This is not a valid handoff: the boot ID/inverse and
slot constraints fail. Increasing a fixed delay was not demonstrated to solve
the problem. The trace is `software-reset-v2/case2/post-reset-states.csv`.

After release, a separate CAN check passed 48 PINGs and 20 real echoes at confirmed
boot 41 with zero errors/counter increases. A fresh non-resetting XDS110 session
then read `[0x414d4831, 41, ~41, 1, 2]` consistently by block, individual words and
block again, before halting. It identified the exact FreeRTOS build 1 and intact
NoRTOS fallback by their full SHA256/CRC, vectors/header and physical bank mapping.
The latest sealed journal record was generation 102 at `0x41d03940`, boot 41,
confirmed 1, previous 0, no candidate, IDLE, valid mask 3, attempts `[0, 0]`.
Surviving records 90–102 independently establish confirmation plus all six
startup/healthy pairs for boots 36–41. Halt/read/resume took 1175.420 ms; the CPU
was resumed before host files were saved. Evidence is
`build/freertos-persistence-20261124/xds110-final-boot41/capture-01/`.

Thus both commanded resets retained FreeRTOS with healthy acknowledgements. The
same-session post-reset diagnostic reads were unreliable; the exact native
driver/debug-access cause is not established. Preserve both failed reports.
For future reset validation, use a fresh, guarded, non-resetting attach for image
and journal verification after the native reset and CAN observation. Do not add
firmware workarounds or interpret the failed bulk read as durable target state.

The first post-capture CAN check could not query `can0` and sent no frames; Linux
also showed no USB-CAN device. After the operator reconnected USB-CAN and reported
CAN ready, a new report stopped at the first PING: confirmed boot 42, uptime 45 s,
instead of 41. No echo, reset or transfer followed. Reports are
`final-boot41-after-read-can.json` and
`final-boot41-after-usb-reconnect-can.json`; the successful pre-capture boot-41
observation is `after-second-warm-boot41-can.json`. Host interface inspection
showed ERROR-ACTIVE at 500 kbit/s with all CAN error counters zero.

The operator then confirmed that controller power had been interrupted between
capture and USB-CAN reconnection. This accounts for the one-boot advance; no
unexplained reset is established by this event. A separately saved check against
boot 42 passed 48 PINGs and 20 echoes, ending confirmed at uptime 158 seconds,
with zero CAN error frames/counter increases and ERROR-ACTIVE throughout:
`final-boot42-can.json`. The earlier FAIL reports remain unchanged. No boot-42
image identity or raw journal readback is inferred from PING alone. TC2070 remains
released and hardware testing is complete.

To repeat the final non-programming observation while that same boot is running:

```sh
python3 tools/mspm0/test_boot_can.py \
  --image build/freertos-hardware-20261122/artifacts/freertos-build1.bin \
  --boot-id 42 --channel can0 --node 1 \
  --report /tmp/freertos-boot42-check.json
```

The expected boot ID must be reviewed after any power/reset event; do not replace
a failed report or accept an unexpected ID automatically. This command sends
PING/echo only. Its `--image` argument supplies the host session artifact and does
not fingerprint target flash. Decode the final preserved raw journal offline:

```sh
python3 tools/mspm0/decode_journal.py \
  build/freertos-persistence-20261124/xds110-final-boot41/capture-01/journal.bin \
  --output /tmp/freertos-boot41-journal.json
```

## Hardware results — 2026-11-22

All programming used the existing CAN updater on the previously commissioned
Amiga PCB. **No J-Link operation, CSC replacement, NONMAIN modification or direct
journal write was performed.** Journal changes came from the normal updater and
boot workflow. Lighting enables stayed configured low.

| Check | Result |
| --- | --- |
| Existing confirmed firmware | Boot 12: 48 PINGs and 20 real changing-payload echoes in a clean observation window |
| First FreeRTOS installation | Pending boot 13 verified for ten seconds and explicitly confirmed; independent boot observation passed 20 echoes. Upload's transport result remained FAIL because of a controller notification described below |
| Both update directions | Build 2 / boot 14 and build 1 / boot 15: pending boot, ten-second verification, explicit confirmation, then 20 echoes each; both entire transactions passed |
| Interrupted transfer | One 224-byte block committed, next block interrupted after 35 bytes without END/ABORT. Boot 15 remained confirmed across the ten-second transfer timeout and passed 20 echoes |
| Restore normal staging image | Build 2 confirmed as boot 16, followed by 20 echoes |
| Real confirmation-timeout rollback | Unconfirmed boot 17 returned to confirmed boot 18; END-to-report 121.886 seconds with the unchanged 120-second deadline, then 20 echoes |
| Application-stall watchdog | Test app suspended after one progress report. Independent service answered pending boot 19 at 1.205 and 1.458 seconds after END. Without confirmation, fallback boot 20 was observed by 9.920 seconds, then passed 20 echoes |
| FreeRTOS → bare-metal | Pinned NoRTOS build 2 confirmed as boot 21, then 20 echoes |
| Bare-metal → FreeRTOS | Normal FreeRTOS build 1 confirmed as boot 22, then 20 echoes; NoRTOS build 2 retained as fallback |
| Post-reboot check | Operator reported reboot and CAN ready. First PING returned confirmed boot 25 / uptime 44 s; one cycle from boot 22 should yield boot 23. Stopped pending clarification of extra power/reset/debug events; cold-boot image selection not yet independently verified |
| Controlled AC retry | Operator reported possible barrel-connector bounce. With barrel stationary, SWD/CAN isolated and discharge/voltages confirmed, one AC cycle advanced stable boot 25 to exactly boot 26. Boot 26 passed 48 PINGs and 20 echoes with zero CAN errors; executable identity was not read at that boot |
| XDS110 image identification | After a later reported power loss/restoration, confirmed boot 32 was read without reset. Vectors/header exactly match NoRTOS build 2; VTOR, SECSTATUS and handoff agree on physical slot 0. CPU resumed after 82.661 ms |
| Post-attach CAN | First observation stopped on one controller-status notification and is retained as FAIL. Separate observation passed 48 PINGs, 20 echoes and a final confirmed boot-32 PING, with zero raw errors or counter increases |

Installation rows identify the submitted artifacts and observed boot states.
They did not independently fingerprint the executing image at those earlier
boots. The boot-32 read alone establishes that boot's image, not when or why
firmware selection changed. The later boot-34 journal capture above separately
establishes boot-26 selection/health and the subsequent fallback sequence.

The ten successful stable-boot observations required **200 matching MCU replies**
in total during CAN update/recovery testing. Boot 25 and the controlled AC-cycle
boot 26 each added 20 replies, for 240 total. Pre/post XDS110 checks added 40,
for **280 total**; PING alone does not report the application revision.
Every successful observation/transaction had zero raw CAN errors, no
error-counter increases and no bus-off. Historical adapter counters from the
initial unpowered attempt were retained; they were not zeroed or ignored.

The FreeRTOS example routes echo frames through separate service/application
tasks and queues. Its intended scheduler checks combine echoes, increasing PING
uptime and service execution after app suspension. Because these CAN messages do
not identify the executable, the earlier observations alone do not independently
prove FreeRTOS scheduling. Stack headroom and loaded latency remain unmeasured.

Bank changes follow the unchanged CSC policy and the application's hardware-bank/
handoff checks. PING does not expose physical bank labels; none were inferred as
directly observed telemetry. CSC/NONMAIN preservation follows the unchanged write
bounds; those regions were not read back through SWD during the CAN update tests.

## Artifacts and offline checks

At the initial 2026-11-22 milestone, **140 offline tests** passed:
15 FreeRTOS/service tests, 106 MSPM0 regressions
(including four new service-watchdog host checks), and 19 ESP32/client tests.
Normal build 2 and the separate stalled-app fixture also pass the 15 artifact/
service cases. The existing pinned NoRTOS sources and three binary hashes match.
The final 2026-11-24 regression run passed 146 tests, as recorded above.

Both normal images are 20,280 bytes, link at logical `0x4000`, use initial SP
`0x2020ff00`, and retain the original 32-byte header at offset `0x100`.
Reset vector is `0x651d`; SVC/PendSV/SysTick are strong FreeRTOS handlers.
ELF checks exclude CSC, journal, NONMAIN and the SRAM handoff from load ranges.

Private artifacts/reports are in `build/freertos-hardware-20261122/`. They include
matched CSC/NoRTOS recovery binaries, normal builds 1/2, fixture build 103, image
hashes/vectors, complete per-stage reports and failed preliminary runs. Generated
binaries and per-board logs are not committed. CRC alone was never used to
confirm a boot; the host required the distinct pending boot and live verification.

## Preliminary transport stops

The first PING got no reply and the adapter became ERROR-PASSIVE. The operator
identified missing board power and restored it. Two subsequent controller frames
were retained as test failures: `0x4#0000000000005f00` during baseline observation
and `0x4#0000000000000000` during the first upload. These decode as CAN_ERR_CRTL,
unspecified controller status, TX counters 95 and 0, RX counter 0.

Linux v6.8's [gs_usb state decoder](https://github.com/torvalds/linux/blob/v6.8/drivers/net/can/usb/gs_usb.c#L459-L480)
treats CRTL notifications without warning/passive bits as ERROR-ACTIVE; the
[CAN error ABI](https://github.com/torvalds/linux/blob/v6.8/include/uapi/linux/can/error.h)
defines the counter bytes. The captures are consistent with recovery of the
adapter's old error state. The zero-counter notification preceded END by 1.246
seconds, before the first FreeRTOS image could execute. No interface error counter
increased during either notification. Exact adapter-firmware behavior was not
independently identified; this interpretation is not a reason to suppress errors.

Strict rejection remained enabled. The initial upload report remains FAIL even
though boot 13 was confirmed. A subsequent clean observation and complete updates
in both directions passed without notifications. Further interruption, rollback,
watchdog and cross-RTOS updates also passed with zero raw error frames.

## Repeat the checks

Require stable board power, direct CAN ground, only the intended node-1 target,
and normal CAN mode. Check that a debugger has not left the CPU halted. Reset
the host interface after correcting connectivity:

```sh
sudo ./tools/mspm0/reset_can.sh
python3 tools/mspm0/test_can.py --channel can0 --count 20
```

Require ERROR-ACTIVE at 500 kbit/s and 20 matching `0x501` replies. Establish
stable confirmed node-1 PING state before any transfer; stop on unexpected state
or errors. The first FreeRTOS installation needs no CSC replacement: the existing
updater writes the inactive application and updates the journal through its
normal guarded workflow. For these images, inactive erase scope is logical
`0x44000–0x48fff`; all CSC/NONMAIN regions are outside the write boundary.

From the repository root, once those checks pass:

```sh
python3 tools/mspm0/test_can_update.py confirm \
  build/freertos-hardware-20261122/artifacts/freertos-build1.bin \
  --channel can0 --node 1 --reboot-silence 1.5 \
  --report build/freertos-hardware-20261122/install-build1.json
```

Require a distinct pending boot, ten seconds of stable verification, an explicit
successful confirmation and no CAN errors. Read the confirmed boot ID from that
report, then observe it independently:

```sh
freertos_boot_id=$(python3 -c 'import json; print(json.load(open("build/freertos-hardware-20261122/install-build1.json"))["confirmed_boot"]["boot_id"])')
python3 tools/mspm0/test_boot_can.py \
  --image build/freertos-hardware-20261122/artifacts/freertos-build1.bin \
  --boot-id "$freertos_boot_id" --channel can0 --node 1 \
  --report build/freertos-hardware-20261122/boot-build1.json
```

Require stable uptime, the same confirmed boot ID, 20 changing-payload echoes
and zero raw CAN errors/counter increases. Echo and updater traffic use separate
application/service tasks and queues, so this exercises both tasks and the tick.
Repeat the confirm/boot commands with `build2` substituted for `build1`.
Two successful installs exercise both inactive-bank directions.

After normal operation passes, use `interrupt` and `rollback` modes with the same
arguments. Reinstall a normal confirmed image between tests to restore the
inactive fallback. The application-stall fixture is built separately:

```sh
make -C examples/Mspm0FreeRTOS \
  BUILD_DIR="$PWD/build/freertos-stalled-app" BUILD_ID=103 \
  APP_SOURCES="$PWD/tests/mspm0_freertos/stalled_app.c"
python3 tools/mspm0/test_can_update.py service-watchdog \
  build/freertos-stalled-app/app.bin --channel can0 --node 1 \
  --report build/freertos-stalled-app/watchdog.json
```

Never confirm the fixture. `service-watchdog` requires two pending replies while
the application is suspended, then waits quietly across watchdog reset and
requires the next confirmed fallback boot. It retains raw-error/counter guards.
Finish with a normal image and another stable boot/echo observation.

## Remaining limits and readiness

The CAN update/recovery transactions passed their documented checks on this board.
The new journal capture establishes durable FreeRTOS confirmation, persistence
across the controlled boot-26 cold cycle, and startup-budget fallback at boot 31.
The controlled repeat subsequently restored unchanged FreeRTOS build 1 and proved
healthy selection across boots 35–41, including the requested power cycles and
two software resets. The operator confirmed a subsequent power interruption;
boot 42 passed the final CAN observation. The unchanged FreeRTOS build 1 is ready
to freeze as the development reference for this board configuration.
The first barrel-cycle boot advance, 22 → 25, is consistent with the operator's
report of possible connector bounce; its exact cause is not established. A
controlled AC cycle produced exactly the expected 25 → 26 advance and clean CAN
operation. The later restore used only the approved, unchanged application image
and normal updater workflow; CSC and NONMAIN remained unchanged.

PING cannot distinguish FreeRTOS from the NoRTOS fallback. J-Link is no longer
available; the native XDS110 inspection below identified the running image without
reset or programming. The controlled restore and subsequent independent captures
are recorded above. No additional reset, power cycle or transfer is requested.

Formal brownout testing, maximum-size flash/CRC timing, loaded scheduling and stack
measurement, and separate updater-task/interrupt stalls remain unqualified.
The application-stall watchdog trial rollback passed; the controlled persistence
repeat used normal software resets, not a separate confirmed-image watchdog
expiry. These development results do not establish a production TCU safety or
real-time baseline. No heartbeat or monitor has been implemented.

### XDS110 image inspection

UniFlash 9.7.1's installed TI DSS (`ccs_base/scripting/bin/dss.sh`) and
`xdsdfu -e` are sufficient; no programmer or firmware changes are needed.
USB enumeration confirmed XDS110 `MG000001`, firmware 3.0.0.45. The operator
confirmed J101 shunts removed, J102 SWDIO pin 2 / SWCLK pin 4 / GND pin 3 wired
to the external target, and supply pin 1 and nRST pin 10 isolated. The connector
was explicitly released after each attempt. Target power was not deliberately
changed for the inspection.

The host-only audit verified CPU reset-on-connect, restart, automatic run-to-main,
Wait-for-Debug, SRAM erase, software breakpoints and legacy access-halting disabled.
DAP reset-on-connect/restart flags are read-only false and are checked rather than
changed. Debug power remains enabled at disconnect. The exact capture script was
compiled without executing it, and both debug sessions remained disconnected
during that audit.
TI's shipped G3519 connect GEL callbacks only set the host memory map when
Wait-for-Debug is disabled; the DAP connect callbacks are empty. Its error-handler
reset routines require an explicit button action, as documented by
[TI GEL_HandleTargetError](https://software-dl.ti.com/ccs/esd/documents/gel/GEL_HandleTargetError.html).

The sequence connects without automatic halt, verifies live device ID,
geometry, watchdog debug-stop behavior, VTOR, SECSTATUS and SRAM handoff, then
briefly halts to read only 64 vector bytes and the 32-byte image header. It resumes
immediately before saving/comparing host files. No symbol/program load, RAM helper,
application/peripheral register write, flash command or reset API is used. Only
the native debug halt/resume controls change execution state. Logical `0x4000`
maps to physical
`0x4000 + slot * 0x40000`, with SECSTATUS bit 12 required to agree with the handoff.

| Known artifact | Reset | SVC | PendSV | SysTick | Header build |
| --- | --- | --- | --- | --- | --- |
| FreeRTOS build 1 | `0x651d` | `0x7e21` | `0x7dd1` | `0x7c1d` | 1 |
| NoRTOS build 2 fallback | `0x561d` | `0x5619` | `0x5619` | `0x5175` | 2 |

Exact vector/header comparisons also distinguish FreeRTOS build 2 and NoRTOS
build 1. PC alone is not an image identifier.

A fresh CAN check during preparation found confirmed boot 27 before any SWD
attach, instead of the previously recorded 26. Three further PINGs confirmed it
stable with no new CAN errors. The extra transition was recorded; the precise
intervening physical power/reset events were not established.

The first connection attempt stopped at TI's initial DAP connection error, before
device identification, explicit CPU halt, vectors or header reads. TC2070 was
released immediately. The follow-up CAN check received no replies and captured
ACK errors; the operator subsequently found missing target power and reconnected
it. This explains the CAN failure and is a possible cause of the DAP failure.
No reset, recovery action or programming command was issued by the debugger.
The failed capture and CAN
report remain in `xds110-identity/capture-01/` and
`xds110-identity/after-failed-attach-boot27.json` under the private artifact root.

After the operator restored power and reset the host CAN interface, a fresh
precheck found confirmed boot 32, stable uptime, 20 matching echoes and zero new
CAN errors. The 27 → 32 advance occurred before the next SWD attempt; the exact
number and cause of intervening resets are not established. This adds 20 valid
echoes to the earlier 240. The second inspection was bound to boot 32.

The second attempt succeeded. Live device ID `0x0bba902f`, geometry `0x40801200`
and CPUID `0x410cc601` matched the expected G3519. The CPU was running before
identification; WWDT debug control was zero, allowing the watchdog to pause during
the brief explicit halt. Captured evidence:

| Observation | Result |
| --- | --- |
| VTOR | `0x4000` |
| SECSTATUS | `0x405`: INITDONE and CSC enabled, bank swap permitted, bank-swap bit 12 clear |
| Handoff, before/after | `0x414d4831`, boot 32, inverse `0xffffffdf`, slot 0, stage 2; identical |
| Physical application | Slot 0 at `0x4000`; agrees with logical VTOR and SECSTATUS |
| Image fingerprint | Exact 64-byte vectors and 32-byte header match the pinned NoRTOS build 2 artifact |
| Halt/read/resume | 82.661 ms; native tool verified CPU running before disconnect |

The NoRTOS artifact SHA256 is
`49095e0be78d888614aa6dfd261cb527b0de49cce96226a297ee3c1e97328168`.
PC was also captured but was not used alone to identify the executable. No
inactive-slot, journal or NONMAIN reads were needed, and no target reset or flash
write was performed. Raw evidence is in `xds110-identity/capture-02/`, including
`native.log`, `identity.json`, vectors, header and before/after handoff files.

The first post-attach CAN observation received seven confirmed boot-32 replies,
then stopped on `0x4#0000000000005f00`. This has the same recovery-notification
form discussed above: TX count 95, no warning/passive flags, unchanged interface
error counters. The report remains FAIL; the notification was not filtered.
A separate observation then passed 48 PINGs, 20 changing-payload echoes and a
final confirmed boot-32 PING. Uptime increased from 3285 to 3298 seconds; there
were no raw error frames, counter increases or bus-off. Reports are
`xds110-identity/after-attach-02-boot32.json` and
`xds110-identity/after-attach-02-boot32-clean.json`.

At the time of that first inspection, **bare-metal build 2 was running**, but
fallback timing and inactive-image/journal validity were unknown. The subsequent
boot-34 capture above resolves those questions without rewriting flash. The
physical reason for missing health acknowledgements at boots 28–30 is still
unknown. Additional controlled persistence qualification remains. Further checks
should measure task stack headroom, loaded scheduling, maximum-size erase/CRC
timing, and separate service/interrupt stalls. Formal brownout and timed power-loss
testing remain deferred. Do not automate power interruption or assume a fully
discharged rail with powered CAN/debug connections.

Heartbeat/monitor are not implemented. This is not production qualification for a
TCU or another board.
