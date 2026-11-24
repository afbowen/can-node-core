# Application heartbeat qualification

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

The first preliminary CAN check found confirmed boot 43, uptime 738 seconds,
rather than the prior session's boot 42. It stopped without any transfer/reset;
no CAN error frame was seen. Operator clarification of an intervening power/reset
event is requested before proceeding. The original failed report is preserved:
`build/heartbeat-20261124/pre-install-boot42-can.json`.

## Hardware checkpoint and proposed write scope

**No heartbeat image has been installed yet. Approval is required first.**
TC2070 stays disconnected. CSC, NONMAIN, image header, journal format, wire
protocol and host flasher are unchanged. No SWD programming is planned.

A direct update from the last verified FreeRTOS slot 1 would erase the inactive
slot 0 containing the validated bare-metal fallback. With two slots, two
consecutive heartbeat updates cannot both retain that fallback without selecting
the bare-metal image between installs. Proposed reviewed sequence:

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

## Limits

Recovery/CSC heartbeat and legacy ESP32/NoRTOS application integration are
deferred; those validated implementations remain unchanged. This milestone
automatically enables heartbeat for applications using the new MSPM0 service;
the portable codec/timer can be reused by other adapters. Offline status is a
diagnostic timeout, not a safety indication. Busy CAN/active transfers can suppress
heartbeats. Formal brownout, loaded scheduling/stack and other baseline limits in
the FreeRTOS record still apply. Hardware results and readiness for
`usmt-firmware/tcu/` remain pending the approved CAN installation tests.
