# MSPM0 commissioning and recovery

This port preserves the validated dual-bank CSC architecture. Use the
[external XDS110/UniFlash procedure](uniflash-commissioning.md) for fresh-board
commissioning and check the [qualification limits](validation.md).
J-Link commissioning development is stopped; the factory commands below describe
the frozen, incomplete J-Link path and must not be used to commission a board.
Its factory reset guard passed, but capture never ran and no valid J-Link factory
plan exists. The previously validated installed-CSC J-Link recovery procedure is
retained. Do not test on the known-good reference controller.

## Fresh-board commissioning (frozen J-Link path)

Keep stable 12 V board power, SWD, GND, VTref and MCU NRST connected. VTref is
sense, not a target power supply. Use the actual probe serial. Save commissioning
outputs outside the updater submodule; they contain per-board recovery data.
The JSON profile supplies `name`, `device`, `layout`, `node`, `boot_sha256`.
Only `MSPM0G3519` / `g3519-dual-bank-v1` is implemented. The example profile pins
the hardware-validated CSC. A different reviewed board build needs its own hash.

Before requesting physical SWD access, compile the generated scripts with the
actual J-Link interpreter. Connect the probe to USB only; leave the TC2070 off
the PCB. A target voltage of zero is expected for this probe-only check:

```sh
python3 third_party/can-fw-update/tools/commission.py check-scripts \
  --probe 822001368 --boot build/boot.bin --output commissioning/script-check
```

It issues only `ShowHWStatus` and `exit` with AutoConnect disabled. Native C model
tests verify logic but do not substitute for this interpreter check: J-Link V9.32
accepts a restricted language subset. Scripts avoid unsigned division, casts and
unary logical negation that its compiler rejected.

From a consuming firmware project's root, inspect without reset or programming:

```sh
python3 third_party/can-fw-update/tools/commission.py inspect \
  --board board/commission.json --probe 822001368 --output commissioning/snapshot
```

This deliberately **halts** execution and leaves it halted. A host-side J-Link
script uses FlashCTL BLANKVERIFY on every 8-byte MAIN, data and NONMAIN word.
Programmed words are read twice and must agree. No diagnostic runs on the MCU.
Each `.bin` is a canonical reference: hardware-blank words use FF placeholders;
its `.blank` sidecar records 1 for genuinely erased words and 0 for programmed
words. With the qualified J-Link ECC programming settings, programmed all-ones
words failed BLANKVERIFY. This is not a general guarantee: SLAU846F §6.3.6 states
that all-ones programming can also pass; the [native procedure](uniflash-commissioning.md)
requires raw readback for those known programmed words. Raw
bytes from erased words are not a valid preservation reference. Factory identity
is read separately and checked for consistency. Swapped/RX/IP states are rejected.
The blank scan has a 45-second time budget; incomplete scans cannot create a plan.

Host memory caching is disabled. The fixed read-only script has no erase/program
commands and refuses flash downloads. BLANKVERIFY also restores FlashCTL sector
write protection; J-Link's normal flash loader must unprotect its intended sectors.
No SYSCTL security/write exclusions are cleared by the verifier. Factory trace
information binds the plan to the captured device but is not a guaranteed unique
board serial; confirm the physical board and probe too.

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

**Fresh-board checkpoint:** review the plan, original backups, physical board,
probe, stable power and NRST. With the factory configuration still present,
qualify reset/halt without permitting a flash download:

```sh
python3 third_party/can-fw-update/tools/commission.py qualify-factory \
  --probe 822001368 --boot build/boot.bin --output commissioning/reset-check
```

This factory reset/halt check passed on the fresh PCB with J-Link V9.32.
**Commissioning remains blocked at snapshot capture:** the capture session did
not invoke `AfterHalt`, so no hardware blank scan ran and no valid snapshot or
plan was produced. It also interpreted the factory `savebin` length `128` as
hexadecimal (296 bytes); that command needs an explicit `0x80`. No flash was
erased or programmed. Further J-Link-specific work stopped at the user's
checkpoint; qualify a supported capture/programmer path before provisioning.

Factory provisioning and CSC repair use separate strict guards. Factory
CSCEXISTS and bank-swap policy must both remain `AABB` through the final write.
Require SECSTATUS exactly `1`, FWEPROTMAIN/FWPROTMAINDATA zero and a halted CPU.
On the inspected blank G3519, the ROM reset halt is PC `0x01000004`; after the
lower CSC is programmed, require its exact reset entry (`0x170c` for the pinned
binary). Stop on any different state, additional reset or unexpected execution.
The J-Link factory guard never accepts a RAM PC. Installed-CSC repair continues to
require SECSTATUS `4` and the original reset/flash guards unchanged.

The programmer-independent commissioning sequence follows TI's
[SLAAEO5 section 5.3](https://www.ti.com/lit/an/slaaeo5/slaaeo5.pdf),
[SLAAEO4 sections 3.1.4, 3.1.8 and 7](https://www.ti.com/lit/ug/slaaeo4/slaaeo4.pdf)
and [SLAU846F BOOTCFG5 and section 4.2](https://www.ti.com/lit/ug/slau846/slau846.pdf):

1. Capture the device and hardware blank state; reject nonempty MAIN or journal.
   Preserve the complete original NONMAIN, including valid BCR and BSL CRCs.
2. Keep factory CSC/bank swap disabled. Program and verify each CSC and each
   application copy separately, then the 64-byte initial journal record.
3. Before enabling CSC, compare **both entire MAIN banks, all DATA, NONMAIN and
   factory identity** with the exact expected state. This verifies both CSC/app
   copies, journal contents and genuinely blank unused journal words. Any
   mismatch forbids the final NONMAIN operation.
4. Erase/program NONMAIN as one separate, bounded programmer operation, with
   immediate data loading and no intervening reset. Verify the complete patched
   configuration and preserved regions before any hard reset. Its policy takes
   effect at the next BOOTRST, not when the bytes are written.
5. Deliberately reset/run only after verification, then prove application boot
   and CAN communication. Later updates do not write NONMAIN.

TI also describes erasing multiple regions together and immediately restoring
NONMAIN; this utility uses the separate-operation sequence to enable CSC last.
It never erases NONMAIN in advance, retries automatically, restores defaults on
failure, or issues factory reset/mass erase. Keep power and SWD stable during the
NONMAIN operation. This frozen J-Link factory path remains unvalidated; use
the separate TI-native procedure for fresh boards.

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
| 6 | NONMAIN configuration | Preserved 1 KiB at `0x41c00000`, with only the approved patch; second 1 KiB OTP is never written |

Each operation verifies the exact preimage and full expected postimage using
hardware blank state and exact programmed data: both main banks, all data,
NONMAIN and the factory identity block. Entry callbacks require halted PC,
factory SECSTATUS exactly 1, unswapped physical mapping, zero exclusions and one
reset only. Each session permits one download. The first operation requires the
qualified blank-device ROM halt and full blank-main checks; subsequent operations
require the installed lower CSC reset entry while CSC remains disabled in NONMAIN.
This path never provisions or repairs an existing CSC-enabled board.

After journal programming, its first eight words must be occupied and all other
248 words genuinely blank; the second page remains untouched. Never program FF
padding or an entire journal image. The qualified J-Link ECC path detects
programmed all-ones padding; BLANKVERIFY alone cannot prove it was never written.
BCR and BSL signatures/JAMCRCs must both be valid before preparing a plan.
NONMAIN configuration values change only `0x41c00018` (CSC), `0x41c0001a` (swap), both AABB→FFFF,
and the BCR JAMCRC at `0x41c000b4`. All other bytes are preserved, including debug,
BSL, passwords and static/security policy. The programming payload is restricted
to the first **1 KiB configuration sector**. The full 2 KiB remains backed up and
compared, but `0x41c00400–0x41c007ff` is the hardware monotonic-counter OTP sector:
it can never be erased and becomes read-only after INITDONE. It must not appear
in a programming payload. This corrects the earlier 2 KiB programming assumption;
old plans are rejected by tool/hash/scope checks. Native hardware blank maps cover
only the configuration sector; OTP is preserved through stable exact reads,
without claiming it is blank. See [TI SLAAEO4 §2.3](https://www.ti.com/lit/pdf/slaaeo4).
Only the reviewed BCR fields/checksum change in value. No mass/factory erase command exists.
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
It explicitly programs literal FF inside each supplied file, so image words
receive ECC too; no journal padding file is supplied. All words outside the
bounded file/flash-word extent must retain their previous blank state. Probe
identity and VTref are checked in a USB-only session before any download.

For a deliberate normal boot, after successful programming/readback review:

```sh
JLINK_SERIAL=822001368 ./third_party/can-fw-update/tools/mspm0/run_target.sh
```

Once CSC is enabled, the wrapper retains the validated reset sequence and clears transient debug reset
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
