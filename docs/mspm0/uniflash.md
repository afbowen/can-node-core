# Proposed XDS110 / UniFlash commissioning workflow

Proposal only. No UniFlash implementation, installation or hardware operations
have been performed. J-Link commissioning development is stopped. The validated
runtime, CAN protocol, flash layout and existing CSC recovery remain unchanged.

## Use TI's device support directly

Use desktop UniFlash for Linux with the **MSPM0G3519 on-chip device** and XDS110
SWD connection. TI lists UniFlash 9.7.1 as current at this review; pin the installed
version and device-support package after qualification. UniFlash was not found
on PATH or in the checked standard TI installation directories on this host.

Start with UniFlash's GUI to inspect the G3519-specific settings and available
operations, then export its **Standalone Command Line** package. Retain the
resulting `.ccxml`, `.ufsettings`, exact image placements and TI-generated CLI
commands. Use that package for repeatable commissioning. Do not translate
J-Link callbacks, register writes or ROM mailbox code into a second implementation.
TI's own device support should perform connection, reset, flash programming and
verification. An extra programmer abstraction is unnecessary.

Use the LP-MSPM0G3519 to qualify TI connection/reset and programming capabilities
before requesting another pogo-connector hold. Its onboard target has different
clock/pin wiring; running the Amiga image there would not validate Amiga boot.
Any LaunchPad test writes need their own bounded, reviewed scope.

For external programming, isolate the LaunchPad target from XDS110 using J101
and route the debugger-side SWDIO, SWCLK, NRST and GND to the custom PCB. Confirm
the actual board revision and cable mapping first. J101's 3V3/5V pins are supply
rails, not assumed to be VTref inputs. Keep the custom PCB externally powered;
do not parallel its rail with a LaunchPad supply. Confirm any target-voltage
sensing requirement from the actual probe circuit. Disconnect J-Link from the
target so only one probe drives SWD/reset. Keep the known-good PCB disconnected.
This is a proposed connection arrangement, not a wiring instruction to act on now.

## Reuse the existing artifacts and checks

Keep the pinned `boot.bin`, `app.bin` and `app2.bin`; no rebuild is needed to change
programmer. Reuse the board JSON, BCR schema, journal constructor and preserved
NONMAIN patch logic. Obtain a fresh NONMAIN export from the actual board before
constructing its patch; retain all existing per-board recovery artifacts.
Existing partial/raw J-Link captures are diagnostic evidence, not a valid
provisioning snapshot or plan.

Reuse the Python checks for image vectors/header/node, sizes, hashes, geometry,
CRC, journal generation, permitted NONMAIN changes and exact write scope. A future
small extension to `commission.py` should consume TI exports and native blank
check results, prepare/review artifacts and invoke TI's generated commands. It
must not turn a successful raw FF read into blank evidence or invent word maps.
Old J-Link-bound plan approvals are not authorization for a TI programming run;
bind a new plan to the actual backups, artifacts and TI configuration instead.
No new plugin/backend framework or embedded code is proposed.

| Phase | Artifact | Physical address | Exact bytes |
| --- | --- | --- | ---: |
| MAIN | `boot.bin` | `0x00000000` and `0x00040000` | 11120 each |
| MAIN | `app.bin` | `0x00004000` and `0x00044000` | 10616 each |
| DATA | Initial journal record | `0x41d03800` | 64 |
| NONMAIN, last | Preserved patched NONMAIN | `0x41c00000` | 2048 |

These are the same bounded file extents as the existing plan, not padded bank or
journal images. Future artifacts use their validated lengths. The only NONMAIN
configuration changes remain CSC at `0x41c00018`, bank-swap policy at
`0x41c0001a` (both AABB to FFFF), and the BCR JAMCRC at `0x41c000b4`. Preserve
BSL, debug access, reset/recovery permissions and unrelated configuration.

## Proposed commissioning sequence

1. **Prepare without the custom PCB attached.** Install/pin UniFlash and drivers;
   save the exact G3519/XDS110 configuration. Inspect native operation/settings
   lists and qualify the checks below on the LaunchPad. Generate the CLI package
   and complete all artifact validation before requesting physical access.
2. **Read-only PCB inspection.** Use TI's supported connect/reset/halt procedure.
   Check device geometry, factory CSC-disabled policy, bank mapping and write
   exclusions. Export NONMAIN/configuration and factory identity. Require native
   hardware blank evidence for MAIN and journal; preserve other DATA. Leave the
   CPU halted. Release the connector while preparing/reviewing the per-board plan.
3. **Program/verify MAIN and DATA with CSC disabled.** In one held session where
   feasible, load both CSC copies and both app copies at the addresses above.
   Use TI's necessary-sector policy restricted to those files, never a whole-bank
   erase. Program the 64-byte journal separately with **Do not erase flash memory**
   after its blank check, preserving other DATA. Disable automatic run and any
   unqualified reset after loading. Use native verification plus exact readback
   of each programmed file, including application CRC/header/vector checks.
4. **Gate CSC enablement on complete verification.** Compare both MAIN banks,
   DATA/journal and original NONMAIN with the expected state. Verify the journal's
   eight occupied words and all remaining 248 words genuinely blank. Native
   blank checks and programmed-data comparisons must preserve the existing
   safeguards, including areas outside the written files. Stop on any mismatch.
5. **Provision NONMAIN separately, last.** Supply only the complete patched
   NONMAIN artifact. TI documents **Erase MAIN and NONMAIN necessary sectors**
   for a NONMAIN-only file: only its NONMAIN sectors are affected. Erase and
   immediately program through one native load operation; do not issue a separate
   erase, reset while NONMAIN is empty, or run between erase and programming.
   Verify all NONMAIN bytes/BCR+BSL CRCs and preserved MAIN/DATA before reset.
6. **Boot and release SWD.** After verification, deliberately perform TI's supported
   hard reset/run. Release/disconnect the connector and do all acceptance testing
   over CAN: 20 changing-payload replies without errors, updates in both bank
   directions, trial confirmation/rollback and a fully discharged cold boot.
   Disconnect powered CAN/debug paths during power-off to prevent backfeeding.
   CRC/program verification alone does not prove application boot.

Aim for one short read-only hold and one prepared programming hold; establish the
actual duration during qualification. If checks cannot fit a safe held session,
stop and agree on stable physical access rather than dropping checks.

## Native capabilities still to qualify

General UniFlash documentation establishes binary placement, native programming,
verification, memory export, reset selection and CLI-package generation. It does
**not** establish all of these G3519-specific requirements:

- A hardware blank-check operation covering arbitrary ranges at the necessary
  granularity, including the unused journal tail. Inspect the actual device's
  `--list-ops`/settings and TI support; do not assume a generic CLI switch exists.
- Native reset/connect keeps the CPU halted before CSC/application writes, both
  on a factory device and after CSC is installed; no unrequested execution or
  changes to journal/permissions. The J-Link ROM PC is evidence for that probe,
  not a universal UniFlash PC requirement. Any different TI halt point must be
  understood and qualified rather than accepted as an arbitrary ROM/RAM address.
- DATA programming does not erase unrelated sectors or program FF journal padding.
  Necessary-sector labels for MAIN/NONMAIN do not prove DATA behavior.
- Literal FF bytes inside actual images receive correct flash/ECC treatment. The
  pinned CSC contains an all-FF word at file offset `0x29e0`, and each app at
  `0x27e8`; skipped erased words must not destabilize readback/application CRC.
- Native NONMAIN programming preserves valid BCR/BSL, the exact approved scope
  and recovery access, with no reset before its complete verification.

The full UniFlash workflow is therefore **not yet hardware qualified**. If native
support cannot meet a required check, stop and seek a documented TI-supported
operation. Do not recreate a register-level programmer to force it through.

## Recovery

Use the existing independent CSC CAN recovery first for an incomplete or failed
application update. Retain the matched binaries, journal/metadata and per-board
NONMAIN backup. For damaged CSC, qualify TI's supported hard reset/connect/halt
and bounded upper-copy-first repair, preserving apps, journal and NONMAIN. This
XDS110 restoration is proposed, not tested; the existing J-Link CSC repair remains
the previously validated recovery procedure and is retained unchanged.

TI exposes debug authentication, mass erase and factory reset where permitted by
the device policy. Authentication is only relevant if the existing policy needs
it. Mass erase/factory reset are destructive recovery options, never automatic
commissioning steps; they still require separate approval. Do not modify NONMAIN
to test recovery or claim a malformed NONMAIN is always recoverable.

## References

- [TI UniFlash download/version](https://www.ti.com/tool/UNIFLASH)
- [TI MSPM0 UniFlash guide](https://software-dl.ti.com/msp430/esd/MSPM0-SDK/latest/docs/english/tools/doc_guide/doc_guide-srcs/uniflash_guide.html)
- [UniFlash CLI package, settings/operations, memory export and reset guide](https://software-dl.ti.com/ccs/esd/uniflash/docs/v9_7/uniflash_quick_start_guide.html)
- [LP-MSPM0G3519 guide, J101 isolation and power](https://www.ti.com/lit/pdf/slau947), sections 2.2/2.3 and schematic
- [TI NONMAIN guide](https://www.ti.com/lit/pdf/slaaeo4), sections 3.1.4, 3.1.8 and 7.1
- [TI programmer guide](https://www.ti.com/lit/pdf/slaaeo5), sections 4 and 5.3
