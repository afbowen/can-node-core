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

## Fresh Amiga commissioning qualification

On 2026-11-18, `commission.py` provisioned a factory-fresh Amiga G3519 using
UniFlash 9.7.1.5912 and external XDS110 `MG000001` (firmware 3.0.0.45).
The reference board remained disconnected. All steps below passed; SWD was
disconnected before the first cold boot and remained disconnected for CAN tests.

| Check | Observed result |
| --- | --- |
| Fresh-device inspection | MAIN/journal passed hardware BLANKVERIFY; normal mapping, SECSTATUS 1, zero MAIN/DATA firewalls, inactive watchdog, correct geometry |
| MAIN placement | Both 11120-byte CSC copies and both 10616-byte application copies matched the pinned binaries; complete before/after preservation passed |
| Journal | Exactly 64 bytes programmed without erase; first eight words occupied and the other 248 words hardware-blank; DATA outside the record preserved |
| NONMAIN | Only first 1 KiB configuration sector programmed, last; CSC/swap AABB to FFFF and BCR CRC 1afa7fd0 to 2bd7e75f; BCR/BSL CRCs valid, other policies preserved |
| OTP | Second 1 KiB sector read and compared only; never erased, programmed or blank-commanded |
| First cold boot | Operator confirmed full rail discharge/recovery with SWD disconnected; stable confirmed boot 1 and 20 actual echoes |
| Updates in both directions | A/build 1 boot 1 to B/build 2 boot 2, then A/build 1 boot 3; real pending boots, 10-second observation and explicit confirmation |
| Interrupted transfer | One 224-byte block committed, next block interrupted after 35 bytes without END/ABORT; confirmed boot 3 remained stable with 20 echoes |
| Real timeout rollback | Unconfirmed trial boot 4 returned to confirmed boot 5; END ACK to final report 122.09 seconds with the unchanged 120-second confirmation deadline |
| Final confirmed update | B/build 2 boot 6 confirmed and observed with 20 echoes |
| Persistent selection | Second operator-confirmed fully discharged cold cycle retained confirmed B/build 2, boot 7, with another 20 echoes |

Every stable observation required 12 seconds of confirmed PINGs and 20 changing
payload `0x500` requests with matching MCU `0x501` replies: **140 echoes total**
over seven runs. All CAN tests had zero raw error frames, counter increases or
bus-off. All post-provisioning operations used CAN only, with the TC2070
disconnected. Bank labels follow the
initial journal and unchanged boot policy; application startup checks that the
handoff slot matches the hardware bank. Bank/build IDs are not extra CAN telemetry.

The first CSC write stopped on a host assumption: its all-FF word at `0x29e0`
passed BLANKVERIFY despite successful immediate raw payload readback. SLAU846F
6.3.6 explicitly permits this after all-ones programming. Host correction
`0e03b18` forces raw readback for known programmed FF words and accepts either
blank result only there. Unused-region, PC, security, mapping and write-scope
guards remain strict. The already-correct lower CSC was preserved during resume.
No runtime firmware, protocol, ESP32 source or binary was changed.

At that commissioning checkpoint, offline checks passed **102 MSPM0 tests and 19 ESP32/client tests**, with
pinned runtime source/binary equivalence intact. An offline replay of the actual
native JavaScript capture/comparison functions also accepted both FF blank
results while rejecting corrupt raw FF readback and out-of-scope occupancy.
The standalone UniFlash BlankCheck timeout is not used: the diagnostic uses TI
DriverLib's hardware primitive. See [TI-native qualification](uniflash.md).

J-Link factory commissioning remains frozen and unqualified. The previously
validated J-Link duplicated-CSC restoration is retained; XDS110 installed-CSC
restoration remains unqualified. No mass erase, factory reset, security tightening
or NONMAIN recovery test was performed. Keep the original per-device snapshot,
plan, firmware and complete native/CAN logs private and outside version control.
Never commission a working board or reuse a different device's NONMAIN dump.

An installed-CSC XDS110 reset/halt follow-up stopped before restoration. Initial
connect/halt and NONMAIN/factory reads passed at SECSTATUS `0x1405`; TI's native
Wait-for-Debug operation pulsed NRST, then SEC_AP reconnect failed with SWD-header
error `-615`. GEL timed out at 20 seconds and the host stopped at 30 seconds.
No erase/program operation was issued. The pre-CSC state and complete backup
were not obtained; post-reset state and journal preservation are unverified.
No runtime, flash guard or recovery-permission change was made. The cause has
not been distinguished between physical contact and reset/reconnect behavior.
A second, operator-authorized attempt pinned 500 kHz in the generated TI board
data. Initial connection/readback passed and initial NONMAIN/factory contents
matched, but the same SEC_AP reconnect error followed NRST. The host stopped on
that first error. Lowering the clock did not qualify the required pre-CSC state;
no erase, program or restoration was attempted. nRST/Vref capture or TI review
is the next diagnostic step; no additional hardware operation is scheduled.

This is development-stage evidence on one fresh Amiga PCB. Another board needs
its own GPIO, clock, transceiver and recovery qualification; another MSPM0 part
is not automatically supported. CRC/readback alone is not proof of a working
application. The original reference board's wider reset/watchdog coverage remains
separate from this fresh-board qualification.

## FreeRTOS application qualification

On 2026-11-22, the same Amiga CAN setup ran the GCC/FreeRTOS example behind the
unchanged CSC. CAN-only updates, explicit confirmation, both bank directions,
interrupted transfer, real 120-second rollback, application-stall watchdog
recovery, and FreeRTOS ↔ NoRTOS transitions passed. No debugger operation, CSC or
NONMAIN programming was used. The new service-watchdog test preserves raw-error
rejection and adds four host regressions. Subsequent journal/identity captures
proved durable FreeRTOS confirmation, explained an earlier startup-budget
fallback, and verified three controlled power cycles and two software resets
through healthy boot 41. The operator confirmed a subsequent power interruption;
boot 42 passed the final CAN observation. The full suites now pass 146 tests,
and unchanged FreeRTOS build 1 is ready to freeze as this board's development
reference baseline.
See [the FreeRTOS record](freertos-validation.md) for evidence, failed native
post-reset checks, voltage-measurement limits and the current checkpoint.

## Remaining validation and limits

Formal brownout and timed power-loss testing remains **deferred by user decision**.
Read-only review on the original target found BOR0 selected and active. The
G3519 datasheet's BOR0 falling range (1.55–1.61 V) is below the flash program/erase
minimum (1.62 V; specified range 1.62–3.6 V), so guaranteed falling-voltage margin
has not been established. The BOR configuration was not changed by that review
or commissioning.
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
