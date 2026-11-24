# Application heartbeat qualification

The four approved CAN transfers passed on 2026-11-24. The board now runs
**confirmed heartbeat B, boot 47, revision `1e838f91`, clean**, with the verified
unchanged NoRTOS build 2 retained as fallback by the normal updater workflow.
The actual Python monitor captured dirty A → offline during NoRTOS → clean B,
including the pending-to-confirmed transition. No CSC, NONMAIN, protocol or
runtime firmware correction was needed during qualification. TC2070 remained
disconnected throughout.

## Preserved baseline

Before heartbeat changes, commit `e207a57c595f7a98fc97cfa3363ce2a97e4d4ca1`
and annotated tag `mspm0-freertos-validated-2026-11-24` captured the validated
FreeRTOS service, example, tests and [hardware record](freertos-validation.md).
The baseline's 146 offline tests passed again before committing. Existing private
validation artifacts and the unrelated untracked `codex.md` were left untouched.

Unchanged FreeRTOS baseline image: 20,280 bytes, SHA256
`b794cbee49cba3bbd120cb3580a113d606b7bdc3be9ba954a974d6ef5104c2eb`.
Last direct image/journal capture: confirmed boot 41, generation 102, physical
slot 1, previous NoRTOS slot 0, attempts clear. Boot 42 then passed CAN checks
after an operator-confirmed power interruption. CAN PING cannot fingerprint
the executable or independently expose current journal/bank state.

## Implementation and offline checks

- Portable C encode/timing: `common/heartbeat.[ch]`.
- Automatic normal-application transmission: `mspm0/service.c` and the existing
  FreeRTOS CAN owner. No new task, watchdog feed or automatic confirmation.
- Consumer Git metadata: `tools/git_metadata.py`, invoked by `mspm0/freertos.mk`.
  Generated header/manifest stay in the ignored build directory.
- Passive CLI: `host/heartbeat.py`; GUI-reusable decoder/state in
  `host/heartbeat_protocol.py`.
- [CAN registry](../can-id-allocation.md) verified against the existing protocol.

Build into a new directory so the validated binary artifacts remain unchanged:

```sh
make -C examples/Mspm0FreeRTOS BUILD_DIR="$PWD/build/heartbeat-20261124/reference" test
make -C examples/Mspm0CanEcho test
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```

Tests cover C/Python byte-order agreement, reserved bits and malformed frames,
counter wrap, millisecond wrap, missed/busy periods, pending/confirmed flags,
watchdog gating, real service/backend update/rollback compatibility, and actual
CAN-owner task ordering with bounded fake queues. Real temporary Git repositories
exercise clean/staged/tracked changes, submodule dirty/commit state, consuming
Makefile provenance, SHA/dirty overrides, deterministic output and metadata refresh.
Monitor tests cover multiple nodes, timeouts, unknown types and receive-only CLI
behavior. The existing image validator and ELF/vector/memory-boundary checks
remain required. These tests do not emulate analog hardware or the scheduler.

Offline result: **173 passed**, compared with the baseline's 146: 111 existing
MSPM0, 25 FreeRTOS/service (including one CAN-owner test with seven scenarios),
and 37 host/ESP32/heartbeat/metadata tests. A separate clean firmware repository
with the updater as a real Git submodule built node 7 / type `0x1234` using a
three-line Makefile and the pinned SDK. Its manifest used the consuming commit,
not the dependency commit, reported clean, and an unchanged second make left
the binary untouched. Report: `build/heartbeat-20261124/consumer-qualification.json`.

The first candidate is 20,584 bytes (+304 versus baseline), links at logical
`0x4000`, has ELF entry/vector reset `0x660d`, and keeps its 32-byte header at
`0x4100`. SVC, PendSV and SysTick resolve to strong FreeRTOS handlers. BSS ends
at `0x202034d0`, below the protected handoff at `0x2020ff00`. Existing ELF/image
checks pass, and the CSC, backend/journal/image/layout/linker, DriverLib adapter,
host flasher, ESP32 and NoRTOS example sources have no changes from the baseline.

Candidate A was built from the baseline commit plus these tracked working-tree
changes: revision `e207a57c`, dirty true, SHA256
`b27107215ca2e56598080cf5de58f3585118692c5e1aa2ee1ba5ef752203f2ab`.
An implementation checkpoint and clean candidate B provide the second real Git
identity without manufacturing a revision override. Both candidates' full
manifests and exact image hashes are retained in the ignored artifact directory.

Implementation checkpoint: `1e838f91e51ba2f57c5f3f7282207f09b01f3611`.
Candidate B is also 20,584 bytes, revision `1e838f91`, dirty false, SHA256
`961dc199cdc942da2df9a6566c4f37ad6b68011e4094437a4142a9287643d6f1`.
All 25 FreeRTOS/service/artifact tests passed again against this clean build.
Neither artifact uses a revision/dirty override. Saved images are
`build/heartbeat-20261124/artifacts/heartbeat-{A,B}.bin`, with corresponding
`heartbeat-{A,B}-manifest.json`, ELF/map and generated metadata headers.

The first preliminary CAN check found confirmed boot 43, uptime 738 seconds,
rather than the prior session's boot 42. It stopped without any transfer/reset;
no CAN error frame was seen. The operator confirmed one intervening power/reset
event, accounting for the advance. A fresh observation then passed 48 PINGs and
20 correct echoes at the same confirmed boot 43 (uptime 930 seconds), with zero
raw errors/counter increases and no bus-off. The original failed report is preserved:
`build/heartbeat-20261124/pre-install-boot42-can.json`.
The successful observation is `pre-install-boot43-can.json` in that directory.

## Approved hardware write scope

The operator explicitly approved all four transfers, including the temporary
erase/reprogram of the inactive bare-metal copy. TC2070 stayed disconnected.
CSC, NONMAIN, image header, journal format, wire protocol and host flasher remain
unchanged. No SWD operation, direct journal write or physical reset/power cycle
was performed during these transfers.

A direct update from the last verified FreeRTOS slot 1 would erase the inactive
slot 0 containing the validated bare-metal fallback. With two slots, two
consecutive heartbeat updates cannot both retain that fallback without selecting
the bare-metal image between installs. The approved sequence was:

1. Verify a stable, confirmed CAN boot and hashes of all host artifacts. Stop on
   unexpected boot state or errors; do not infer live bank identity from PING.
2. Through the normal updater, install/confirm the **unchanged NoRTOS build 2**
   (10,616 bytes, SHA256
   `49095e0be78d888614aa6dfd261cb527b0de49cce96226a297ee3c1e97328168`).
   Given the last verified mapping, this reprograms slot 0 with identical image
   bytes and selects it; the confirmed FreeRTOS slot remains available as recovery.
3. Install heartbeat image A into the inactive slot 1. Before CONFIRM, require
   pending heartbeat identity matching its manifest, stable PING/echo and clean
   CAN counters. Explicitly confirm, then require pending to clear and observe
   1 Hz identity/counter progression. Slot 0 remains the unchanged fallback.
4. Reinstall/confirm the same NoRTOS build 2 into slot 0 before installing
   heartbeat image B into slot 1. A/B's Git metadata must be distinguishable and
   checked against their saved full manifests. This repeats real CAN updates
   while ending with bare-metal fallback intact. It does temporarily erase and
   reprogram that inactive fallback during the NoRTOS staging transactions;
   approval must explicitly cover this, rather than claiming it is never written.
5. A controlled reset/power cycle is optional and requires operator assistance.
   Compare heartbeat identity, confirmed PING and echo afterward. No debugger
   attachment or physical operation is assumed.

Each CAN transaction may write only the currently inactive application sectors
and normal updater/CSC journal records. At the last verified mapping, NoRTOS
staging touches physical `0x4000` upward; heartbeat installation touches physical
`0x44000` upward. The exact binary lengths/rounded sector spans must be included
in the approval plan. The application sector size is 1 KiB. No boot sectors,
NONMAIN/security/recovery configuration or direct journal manipulation is allowed.
If the board state cannot be established sufficiently for that plan, stop and
review rather than send BEGIN. The original bare-metal artifact remains saved
throughout; unexpected behavior stops the sequence without automatic reinstall.

For the current sizes, the NoRTOS staging erase covers 11 sectors
(`0x4000–0x6BFF` at the last verified mapping); heartbeat covers 21 sectors
(`0x44000–0x493FF`). Programming is limited to the actual images (NoRTOS through
`0x6977`, candidate A through `0x49067`). Physical labels are conditional on the
last observed mapping; the unchanged backend/driver always computes and guards
the inactive bank from live hardware/journal state. Recheck all sizes/hashes and
the confirmed boot immediately before any approved BEGIN.

`build/heartbeat-20261124/installation-plan.json` fixes all four image hashes,
lengths, erase spans and expected boots 43 → 44 → 45 → 46 → 47. The prepared
`run-step.py` uses the unchanged host session, verifies each starting boot before
BEGIN, requires the exact next pending boot, observes ten seconds, checks echo,
and explicitly confirms. Heartbeat steps additionally require six matching 1 Hz
frames both before and after confirmation, correct pending/dirty bits, and
counter increments. A separate passive CLI records its actual table. All steps
retain raw errors/counters and stop on failures without an automatic reinstall.
Each step is individually invoked, never an automatic four-step loop. Preparation
syntax/dry-run checks read artifacts only; `--execute` requires operator approval.

## Hardware results — 2026-11-24

Each saved `stepN-guard.json` verifies the exact artifact SHA256, image/node
validation, byte length, sector rounding and approved inactive-bank boundaries
before its transfer. The runner also checks the live confirmed boot before
BEGIN and exact next pending boot after END. It runs one step at a time and
refuses to overwrite a prior transaction report. No retry or corrective flash
operation was needed.

| Step | Image | Boot | Before CONFIRM | After CONFIRM |
| --- | --- | --- | --- | --- |
| 1 | Unchanged NoRTOS build 2 | 43 → 44 | Pending, 10-second verification, 20 correct echoes | Explicitly confirmed, 20 correct echoes |
| 2 | Heartbeat A, dirty `e207a57c` | 44 → 45 | Pending, 10-second verification, six matching heartbeats, 20 correct echoes | Explicitly confirmed, six matching heartbeats with pending clear, 20 correct echoes |
| 3 | Unchanged NoRTOS build 2 | 45 → 46 | Pending, 10-second verification, 20 correct echoes | Explicitly confirmed, 20 correct echoes |
| 4 | Heartbeat B, clean `1e838f91` | 46 → 47 | Pending, 10-second verification, six matching heartbeats, 20 correct echoes | Explicitly confirmed, six matching heartbeats with pending clear, 20 correct echoes |

All four reports are PASS, with zero raw CAN errors, counter increases or bus-off:
`build/heartbeat-20261124/step{1,2,3,4}.json`. The installations required **160
matching MCU echo replies**, including functional tests before each CONFIRM.
Quiet-bus inter-frame intervals were 0.992683–0.993313 s for A and
0.992841–0.993436 s for B (nominal 1 Hz). Both reported node 1, type 1. Flags
changed `0x05 → 0x01` for A and `0x04 → 0x00` for B. Recovery/reserved bits
remained clear; counters incremented by one in every measured interval.

Expected journal selection after each successful confirmation is IDLE, no
candidate, valid mask 3, attempts clear, with these confirmed/previous images:

| Boot | Confirmed | Previous |
| --- | --- | --- |
| 44 | NoRTOS build 2 | Original FreeRTOS build 1 |
| 45 | Heartbeat A | NoRTOS build 2 |
| 46 | NoRTOS build 2 | Heartbeat A |
| 47 | Heartbeat B | NoRTOS build 2 |

The unchanged `fw_platform_confirm()` acknowledges only after `journal_store()`
has programmed the CRC/commit seal and compared all 64 readback bytes. A fresh
PING then showed the same boot with pending clear after each ACK. These are
protocol/firmware-path confirmation results, **not independent raw journal
snapshots or live bank telemetry**; no new generation number is claimed. NoRTOS
identity is supported by the exact transferred artifact, complete backend
write/readback and image validation, distinct pending boot and working echo.
Heartbeat identity additionally comes directly from the executing application's
compiled metadata. The final NoRTOS image was functionally validated at boot 46;
the subsequent B transfer was restricted to the other application slot.

The final 85-second observation passed **337 stable PINGs and 20 further
matching echoes**, remaining confirmed at boot 47 from uptime 70 through 156
seconds, beyond the original 120-second trial deadline. There were zero raw
CAN errors/counter increases or bus-off. This brings the four-transfer/final
check total to **180 matching MCU echo replies**. The continuous monitor still
showed clean B with pending clear afterward and was stopped normally with
Ctrl-C; no host validation process is left running. No unexpected boot, fallback,
transport notification, flash behavior or firmware correction occurred.

Final report: `build/heartbeat-20261124/final-confirmed-boot47-can.json`.
The consolidated `hardware-results.json` retains all four outcomes, the final
boot, test counts, evidence limits and selected monitor rows. Installation-plan
and failed preliminary boot-42 reports are preserved rather than overwritten.
No new raw journal snapshot, CSC/NONMAIN readback or physical power-cycle result
is claimed. The unchanged firmware's bounded write/readback paths provide the
preservation and confirmation guarantees used for this CAN-only qualification.

The non-programming check can be repeated while that same boot remains running:

```sh
python3 host/heartbeat.py --channel can0
python3 tools/mspm0/test_boot_can.py \
  --image build/heartbeat-20261124/artifacts/heartbeat-B.bin \
  --boot-id 47 --seconds 85 --channel can0 --node 1 \
  --report /tmp/heartbeat-B-boot47-check.json
```

Review the expected boot after any power/reset event. `--image` supplies the
host session artifact; this observation command does not transfer it or identify
target bytes. The separate heartbeat identifies the executing firmware.

### Actual Python monitor output

One continuously running `python3 -u host/heartbeat.py --channel can0` recorded
the transition below. These are selected real rows from
`build/heartbeat-20261124/dirty-to-clean-monitor.log`, not synthetic examples:

```text
NODE  TYPE   REVISION  BUILD  RECOVERY PENDING COUNT  AGE(s)  STATUS
   1      1  e207a57c  dirty  no       no         18     0.0  online
   1      1  e207a57c  dirty  no       no         60     3.0  offline
   1      1  1e838f91  clean  no       yes         0     0.8  online
   1      1  1e838f91  clean  no       no         16     0.4  online
```

The offline interval is expected while the intermediate NoRTOS image runs
without heartbeat. The same node row updates to B's new revision, clean bit,
restarted counter and pending state; confirmation clears pending. Separate
`step2-monitor.log` and `step4-monitor.log` also captured each image from its
pending boot through confirmation and exited normally on SIGINT. No monitor
process transmits CAN frames.

## Limits

Recovery/CSC heartbeat and legacy ESP32/NoRTOS application integration are
deferred; those validated implementations remain unchanged. This milestone
automatically enables heartbeat for applications using the new MSPM0 service;
the portable codec/timer can be reused by other adapters. Offline status is a
diagnostic timeout, not a safety indication. Busy CAN/active transfers can suppress
heartbeats. Hardware qualification used one node; multiple-node discovery/timeouts
are covered offline, not yet on a loaded multi-node network. Formal brownout,
loaded scheduling/stack and other baseline limits in
the FreeRTOS record still apply. No additional cold power cycle or intentionally
triggered rollback/watchdog fault was performed for this heartbeat-only change;
those mechanisms retain their separate validated baseline coverage. The reference
is ready as a development starting point for `usmt-firmware/tcu/`; adapt and
qualify its board configuration and product scheduling before treating a TCU as
hardware-validated. New firmware must use its own consuming repository's identity.
