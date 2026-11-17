# MSPM0 commissioning and recovery

This port preserves the validated dual-bank CSC architecture. Fresh-board
commissioning with the packaged utility is **not yet hardware validated**.
Stop at inspection/plan review until the fresh-device reset behavior and exact
per-board write scope have been checked. Do not test on the working controller.

## Fresh-board commissioning

Keep stable 12 V board power, SWD, GND, VTref and MCU NRST connected. VTref is
sense, not a target power supply. Use the actual probe serial. Save commissioning
outputs outside the updater submodule; they contain per-board recovery data.
The JSON profile supplies `name`, `device`, `layout`, `node`, `boot_sha256`.
Only `MSPM0G3519` / `g3519-dual-bank-v1` is implemented. The example profile pins
the hardware-validated CSC. A different reviewed board build needs its own hash.

From a consuming firmware project's root, inspect without reset or programming:

```sh
python3 third_party/can-fw-update/tools/commission.py inspect \
  --board board/commission.json --probe 822001368 --output commissioning/snapshot
```

This deliberately **halts** execution and leaves it halted. It reads full main
flash, data flash through the debug alias, NONMAIN, factory data and security
state. Host memory caching is disabled so readback comes from the target. It
retains raw logical and normalized physical main images, compares before/after
reads, and BLANKVERIFYs every 8-byte journal word. CLEARSTATUS and
BLANKVERIFY do not erase or program. Raw all-ones bytes are not evidence of blank
ECC. Factory trace data is a binding reference, not a guaranteed unique board
serial; label the board and confirm the physical setup as well as the probe.

Build the firmware and BCR schema, then prepare an offline plan:

```sh
make
make "$PWD/build/nonmain-baseline/bcr.bin"
python3 third_party/can-fw-update/tools/commission.py plan \
  --board board/commission.json --snapshot commissioning/snapshot \
  --boot build/boot.bin --app build/app.bin \
  --schema build/nonmain-baseline/bcr.bin --output commissioning/plan
```

`plan.json` records artifact/backup/tool hashes, exact addresses, affected erase
sectors and the actual NONMAIN before/after values. `original/` retains the full
captured regions; the plan retains the matched known CSC/app/journal images.
Reject unknown BCR formats/policies, altered snapshots, incompatible geometry,
nonempty main or occupied journal words. Preserve these files with the board.
Plans are invalid after modifying their artifacts or tool/guard sources.

**Fresh-board checkpoint:** review the plan, the original backups, the correct
physical board/probe, power and NRST. First exercise the existing read-only ROM
reset procedure below against the blank device and compare flash with the saved
snapshot. The bootstrap guard expects PC `0xfffffffe` from erased vectors; that
behavior is unvalidated. Stop if ROM instead halts elsewhere. Do not accept an
arbitrary ROM/RAM PC, guess a replacement PC, change NONMAIN or relax guards to
get past a mismatch. This is the outstanding initial-device qualification.

Only after that review and explicit provisioning authorization, programming is:

```sh
python3 third_party/can-fw-update/tools/commission.py program \
  --plan commissioning/plan --probe 822001368 \
  --approve-plan FULL_REVIEWED_PLAN_SHA256 --allow-nonmain
```

The required hash is the SHA256 of the reviewed `plan.json`. No automatic retry
or normal boot follows. One bounded `loadfile ... noreset` per BOOTRST session:

| Order | Write | Scope |
| --- | --- | --- |
| 1 | Lower CSC | Empty-board bootstrap only, actual binary length at `0` |
| 2 | Upper CSC | Same binary at `0x40000` |
| 3 | Application B | Actual binary length at `0x44000` |
| 4 | Application A | Same application at `0x4000` |
| 5 | Initial journal | **64 bytes** at `0x41d03800`, generation 1/boot 0, confirmed A |
| 6 | NONMAIN | Preserved 2 KiB image at `0x41c00000`, with only the approved patch |

Each operation verifies the exact preimage and full expected postimage: both
main banks, all data, NONMAIN and factory data. Entry callbacks require halted PC,
SECSTATUS exactly 4, unswapped physical mapping, expected permissions and one reset
only. All installed-CSC operations retain the original flash guard. The first
empty-board operation permits erased vectors only after full blank-main checks;
it is not an exception for repairing an existing board.

After journal programming, its first eight words must be occupied and all other
248 words genuinely blank; the second page remains untouched. Never program FF
padding or an entire journal image. An occupied all-ones word fails the check.
NONMAIN changes only `0x41c00018` (CSC), `0x41c0001a` (swap), both AABB→FFFF,
and the BCR JAMCRC at `0x41c000b4`. All other bytes are preserved, including debug,
BSL, passwords and static/security policy. No mass/factory erase command exists.
Initial NONMAIN provisioning is not power-failure qualified; dual-bank app
recovery does not make a torn NONMAIN erase safe.

`--stage` can execute one named stage against its exact known preimage. It is
not automatic resume: interrupted/torn or externally changed states fail. Stop
and prepare a reviewed recovery operation rather than erase/retry. Never use
commissioning to repair a working board or clear an existing journal.

## ROM BOOTRST, reset/halt and normal startup

With the correct J-Link serial and NRST wired, from the consuming project:

```sh
JLinkExe -USB 822001368 -device MSPM0G3519 -if SWD -speed 1000 \
  -AutoConnect 0 -NoGui 1 -ExitOnError 1 \
  -JLinkScriptFile third_party/can-fw-update/tools/mspm0/reset_halt.JLinkScript \
  -CommandFile third_party/can-fw-update/tools/mspm0/reset_halt.jlink
```

This diagnostic rejects flash programming. It halts, stages TI DSSM Wait for Debug
`0x0206`, pulses NRST for 20 ms (BOOTRST), requires RXCTL 6 / reply `0x10003`,
establishes Cortex halt/vector catch and releases ROM reset-wait. Require
SECSTATUS 4, FWEPROTMAIN/FWPROTMAINDATA zero, normal mapping and the correct
entry PC. For the validated installed CSC: SP `0x2020ff00`, reset vector `0x170d`,
PC `0x170c`. A generic J-Link SYSRST retained INITDONE/swap permissions on this
board; use the verified ROM procedure. A >1-second NRST POR discards the mailbox
request and is not interchangeable with the checked pulse.

Inspect the log: J-Link can return zero after script compilation failure.
J-Link's RAM flash loader changes CPU register context. A subsequent write needs
a fresh verified ROM reset; never widen the entry guard to arbitrary RAM PCs.
Programming uses `noreset`, a reset-count guard, and full preservation references.

For a deliberate normal boot, after successful programming/readback review:

```sh
JLINK_SERIAL=822001368 ./third_party/can-fw-update/tools/mspm0/run_target.sh
```

The wrapper retains the validated reset sequence and clears transient debug reset
catches before go; logs go to the caller's `logs/` or `RUN_LOG_DIR`. It advances
boot state and rolls back an unconfirmed trial. It never downloads flash.
After a first commissioned boot, require confirmed PING/echo results, a healthy
journal record, persistence over reset, updates both directions and rollback.
CRC/readback alone does not establish a working boot. Normal boot intentionally
appends journal state; the commissioning preimage is no longer reusable afterward.

## Application recovery

A transfer modifies only the inactive application, after invalidating its old
descriptor durably. Disconnect/timeout leaves the confirmed image selected;
restart the transfer from byte zero. An unconfirmed trial rolls back at its next
reset or 120-second deadline. CSC starts WWDT0 before blocking initialization;
a hung application resets nominally in five seconds. Confirmed images have three
startup attempts, cleared after ten seconds of healthy foreground polling.
Rapid manual resets can consume attempts.

Journal records are 64 bytes, CRC-protected, with the final 8-byte seal written
once. Rollover erases the other older page while retaining the latest committed
page until a new record is durable. Torn/ECC-invalid records are rejected.
With no bootable application, CSC stays in CAN recovery using the same protocol,
independent of application code. CSC, applications and journal must remain a
matched set when preparing restoration references.

## J-Link CSC restoration

The known-good reference CSC is reproduced by the pinned echo example. SHA256:
`e14f77d8f86bdb61b8aff61d256942028f9f59756420b550b83ea47d97eca3f8`
(11,120 bytes). Keep its verified binary with each commissioning backup. Existing
hardware testing restored both CSC copies upper first, preserving apps, journal
and NONMAIN. Full NONMAIN restoration was not required or tested.

For a future damaged-CSC repair, first capture fresh preservation references and
establish the physical/logical mapping. Prepare a separately reviewed command
file using the ROM reset body, original flash guard and entry-PC/reset-count
checks (the installed-image guard template in `commission.py`). Never invoke the
fresh-board programming path on this state. The reviewed repair operation must:

1. Verify PC, SECSTATUS 4, halt, mapping and permissions immediately before each
   programming operation. Verify the full current preservation reference first.
2. Repair the upper CSC first with one bounded `loadfile ... noreset`; verify that
   copy and all apps/data/journal/NONMAIN before touching the lower copy.
3. Fresh ROM reset/halt, then repair/verify lower CSC; verify both copies and all
   preserved regions, retaining logs and the original guard.
4. Deliberately reset/run only after those comparisons pass, then check CAN and
   normal boot. Stop on any unexpected execution, journal or security change.

Do not reuse historical preservation files against a changed target, restore a
whole main image under swapped mapping, change NONMAIN for a repair, or erase a
journal to make a guard pass. A bad NONMAIN/security configuration is outside
this tested CSC restoration scope and needs separate review.

References: [TI SDAA211 bank swap](https://www.ti.com/lit/an/sdaa211/sdaa211.pdf),
[TI SLAAEO5 debug/reset](https://www.ti.com/lit/an/slaaeo5/slaaeo5.pdf),
[SEGGER LoadFile/noreset](https://kb.segger.com/J-Link_Commander#LoadFile).
