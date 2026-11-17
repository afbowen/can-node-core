# MSPM0 validation and remaining limits

This package extracts the validated MSPM0G3519 Amiga implementation without
runtime source changes. The MCU protocol, flash layout, journal, selection,
watchdog and recovery behavior are unchanged. There are no product commands or
DBC. The echo example leaves PA24 and PB2–PB5 active-high enables latched low
before output configuration.

## Reproducibility and regression coverage

`examples/Mspm0CanEcho/validated.json` records reference source/guard hashes,
compiler/SDK/SysConfig versions and binary hashes. With those versions, packaging
reproduces these binaries byte for byte:

| Image | Bytes | SHA256 |
| --- | ---: | --- |
| CSC | 11120 | `e14f77d8f86bdb61b8aff61d256942028f9f59756420b550b83ea47d97eca3f8` |
| Echo build 1 | 10616 | `ab7a1d729c4187b7e1993fe88d758c9529e85dfc9bd52d4ff25f62ad8b5ed414` |
| Echo build 2 | 10616 | `49095e0be78d888614aa6dfd261cb527b0de49cce96226a297ee3c1e97328168` |

Run the commands in [README.md](README.md). Native regressions exercise the real C
protocol/backend/journal/policy against flash and transport models: partial tails,
CRC/vector/header/ECC rejection, ACK loss, deadlines, confirmation, generation wrap,
both physical mappings, startup failures, and cuts during erase/program/commit/
rollover. The host tests reject raw CAN error notifications even if counters stay
unchanged. Commissioning tests cover exact write scope, preserved regions, true
blank journal tails, board/artifact binding, approval/probe gates and stopping on
unexpected writes/state. These models do not emulate analog flash behavior.

The portable suite uses the same shared Python host. Existing ESP32/client tests
remain separate and must pass too. A separate clean consumer with both SDK and
updater as actual Git submodules verifies that build inputs are project-local or
pinned dependencies, rather than historical sibling checkout paths. Packaging
checks do not program the development board.

Packaging verification passed 65 MSPM0 regressions, 19 existing ESP32/client
regressions, and all 15 protocol-only cases with SDK/ARM paths disabled. A separate
consumer with a five-line Makefile and two actual Git submodules built matching
CSC/application binaries and its BCR schema; both submodules remained clean.
The commissioning CLI generated a plan from synthetic blank-board inputs without
hardware access. These checks are reproducible offline, not fresh-board results.

The packaging consumer test used a local snapshot commit of the assembled tree,
including the pre-existing ESP32 changes. The validated implementation is now
recorded as a development checkpoint on `feat/mspm0-can-update` before fresh-board
commissioning. That checkpoint preserves the existing host/protocol baseline;
fresh-device commissioning is still a separate hardware validation step.

## Previously validated hardware behavior

On the original Amiga PCB, before packaging:

- Both corrected CSC copies were repaired/verified independently, upper first,
  preserving applications, journal and NONMAIN with J-Link recovery retained.
- Confirmed application updates in both bank directions, interrupted transfers,
  reset before confirmation, real confirmation-timeout rollback and startup-hang
  watchdog recovery passed. Twenty changing-payload echo replies were required.
- Journal continuity and rollover passed with genuine hardware BLANKVERIFY;
  programmed FF padding was the previous defect and is not considered erased.
- Five isolated cold cycles passed, with four consecutive after a separately
  recorded mixed-power event. Ten consecutive cycles are not claimed.
- Final archived state was confirmed B/build 2, boot 43, generation 88. This is
  historical evidence, not a claim about a currently attached target.
- Enhanced final observation passed 48 PINGs, 20 actual echoes, no raw errors,
  counter increases or bus-off. Earlier lossy CAN notifications remain unclassified.

The source project's detailed logs/backups remain archived there; they are not
part of this reusable package. Per-board commissioning must retain fresh matched
images, metadata, identity/mapping and checksums locally.

## Outstanding qualification

Fresh-board inspection identified a host verification defect: erased MAIN flash
returned differing bytes between uncached reads, including at 500 kHz SWD.
[SEGGER documents that erased MSPM0 flash has no fixed read value](https://kb.segger.com/TI_MSPM0G#Erased_value_and_Blank_Check)
and requires the controller's blank check. Therefore the current utility's
whole-flash byte comparisons and all-FF fresh-main predicate are unsuitable for
erased regions. This observation does not establish a cable or silicon fault.

The host correction uses controller blank maps for all erased words and exact
readback for programmed words, including programmed all-ones words. The actual
J-Link verifier is exercised as C against a model with changing erased reads,
occupied FF words, changed data, incomplete references and timeout/error states.
It uses host-side J-Link APIs only. BCR and BSL CRCs are checked; older raw-byte
snapshots/plans are rejected. Existing installed-CSC reset, PC, halt, bank-mapping
and permission guards are retained. The MCU binaries remain unchanged.

Factory SECSTATUS=1 is accepted as inspection input (INITDONE, CSC absent), not
as programming authorization. Fresh ROM reset/entry qualification and on-target
performance of the complete blank scan are still pending. Programming cannot
proceed unless the exact held state required by its guard is established. All
previous inspection attempts requested no reset, erase or programming; their
raw erased-byte captures are diagnostic evidence, not provisioning references.

References: [SEGGER erased value/blank checks](https://kb.segger.com/TI_MSPM0G#Erased_value_and_Blank_Check),
[TI G3519 memory map, including 2 KiB NONMAIN](https://www.ti.com/lit/ds/symlink/mspm0g3519.pdf),
SDK `DL_FlashCTL_blankVerify()` and `hw_flashctl.h` (one-word command, automatic
address translation, DONE/PASS/VERIFYFAIL and protection behavior). The generic
SEGGER table's older NONMAIN size is not used to override the device datasheet.

Fresh-device commissioning using the new utility is a checkpoint, not a passed
hardware test. Its initial blank-vector reset/entry state must be checked before
any write. After reviewed provisioning, validate normal boot, genuine replies,
selection across resets, both-direction updates, interruption and rollback on the
fresh PCB. A successful build/model test/CRC alone is not hardware validation.
A different board needs its own GPIO/clock/transceiver and recovery qualification;
a different MSPM0 part is not automatically supported.

Formal brownout and timed power-loss testing remains **deferred by user decision**.
Read-only review on the original target found BOR0 selected and active. The
G3519 datasheet's BOR0 falling range (1.55–1.61 V) is below the flash program/erase
minimum (1.62 V; specified range 1.62–3.6 V), so guaranteed falling-voltage margin
has not been established. No BOR/NONMAIN or firmware setting was changed.
Higher BOR levels are not a simple replacement reset trip: their interrupt/
automatic-threshold behavior needs separate review. See the device datasheet
[SLASFA2](https://www.ti.com/lit/ds/symlink/mspm0g3519.pdf).

Future hardware qualification should cover supply fall/rise, interruption during
transfer, inactive erase/program, journal commit/rollover and trial boot, plus
voltage/temperature extremes. No automated power interruption is supplied.
An earlier loose 12 V connector caused power loss. Secure input power, use direct
CAN ground, and account for CAN/debug backfeeding before calling a cycle cold.
On this board, connected powered CAN left roughly 0.68 V on the MCU rail when
12 V was removed. Isolate CAN USB and the J-Link target cable when validating a
fully discharged cold start; measure named nets rather than assuming power-off.

Other retained limits:

- Image header word 3 identifies the node, not a unique board/MCU model. Same-node
  incompatible images can pass that check. Keep project artifacts separate.
- CRC provides corruption detection, not authentication. This package adds no
  signing/security protocol.
- PING uptime derives from the 32-bit millisecond clock and can restart after
  about 49.7 days; durable boot ID remains the boot identity.
- Host confirmation proves observed CAN responsiveness, not every product feature.
  Product health checks need application-specific acceptance before confirmation.
- A full application/journal/NONMAIN J-Link restoration was not hardware tested;
  the tested restoration scope was duplicated CSC with other regions preserved.

Keep the runtime foundation small and stable. Add product behavior in the
consuming application; change the updater only for a demonstrated defect or a
separately reviewed device port.
