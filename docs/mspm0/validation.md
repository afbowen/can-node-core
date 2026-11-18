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

J-Link commissioning development is **stopped** at the user's checkpoint.
Host correction commit `6ef5ce2` and the capture stop report `9b161cb` preserve
the current implementation. The latest offline checks passed **89 MSPM0 tests
and 19 ESP32/client tests**. All five script variants compiled in J-Link V9.32.
The pinned runtime sources, binaries and original CSC repair guards still match.

Fresh-board hardware qualification established a working SWD connection at
VTref 3.303 V and a successful TI DSSM Wait-for-Debug/NRST handshake. The strict
factory guard passed with PC `0x01000004`, SECSTATUS `1`, FWEPROTMAIN `0` and
FWPROTMAINDATA `0`. TI's factory CSC-disabled policy already sets INITDONE; it
must not be confused with the CSC-enabled repair state, SECSTATUS `4`.

The following capture session did not invoke its `AfterHalt` callback. No full
hardware blank scan ran, the MAIN/DATA/NONMAIN capture files/maps stayed empty,
and no valid snapshot or provisioning plan was produced. J-Link also interpreted
factory-read length `128` as hexadecimal (`0x128`, 296 bytes), rather than the
intended 128 bytes. These limitations remain unfixed in the frozen J-Link path.
No flash was erased or programmed on the fresh PCB. The known-good reference
board was excluded from commissioning.

Erased flash has no fixed read value; raw FF reads are not blank evidence.
The host blank-map verifier passed native C model tests, including changing
erased reads, occupied FF words and data/timeout/error cases. Interpreter
compilation and model tests did not prove live callback dispatch, actual complete
scan performance or native programmer behavior. Those checks remain outstanding.
The failed/raw captures are diagnostic evidence, not usable backup references.
BCR/BSL CRC, image/vector/node, journal, geometry, hash and exact-scope validation
logic remains reusable without changing the embedded firmware.

[XDS110/UniFlash LaunchPad qualification](uniflash.md) now passed native
MAIN-sector erase/program/full verification of the unmodified SDK GPIO example;
the user confirmed RGB blinking. Image readback matched, an old code region outside
the erase scope remained unchanged, and all NONMAIN bytes were preserved. The
unmodified SDK `flashctl_blank_verify` example also passed its hardware erased/
programmed-word checks using DriverLib, with its result variables and data verified.
These tests used UniFlash 9.7.1.5912 / XDS110 firmware 3.0.0.45.

The optional standalone UniFlash `BlankCheck` operation still times out, but does
not block basic programming. Actual DATA/journal loading and padding behavior,
nonzero image placements/literal-FF handling, CSC reset/permissions, NONMAIN-only
scope and XDS110 restoration remain to qualify. No NONMAIN provisioning was
performed; the Amiga PCB remained disconnected. The existing CSC repair procedure
remains the previously validated J-Link path.

The subsequent LaunchPad check programmed only upper CSC at `0x40000`, with
native full verification, exact readback and a genuinely programmed literal-FF
word. A PC guard stopped further programming when TI's program loader returned
to SDK code despite disabled flash-reset settings. NONMAIN remained unchanged;
all 256 journal words remained genuinely blank. No application placement,
64-byte journal programming or NONMAIN activation is claimed from this test.

The corrected native path uses TI DSS `loadBinaryProgram` for flash, disabling
both flash-reset settings and both auto-run-on-restart/reset settings. It uses
`loadRaw(..., 32, false)` only for the RAM diagnostic and preserves the debugger's
read-only flash map. Its complete guarded app1 → app2 → app1 test at `0x44000`
passed, with erase-required transitions, exact bytes and all before/after blank
maps matching. Lower SDK/CSC, DATA/journal and both NONMAIN sectors were preserved.
A complete stage took 9.9 seconds. Before every write the verified diagnostic
completion PC is required; only after the native call is TI's halted lower-SRAM
algorithm accepted. A verified private SRAM loop keeps application code out of
execution across debug disconnect. Security/mapping/firewall and watchdog checks
passed; installed-CSC repair guards and runtime firmware remain unchanged.

The externally connected fresh Amiga still needs complete hardware qualification,
including journal, NONMAIN activation and CAN acceptance. Offline tests pass
**102 MSPM0 tests and 19 ESP32/client tests**, with pinned runtime source/binary
equivalence intact.

The complete read-only scan then exposed an incorrect NONMAIN assumption:
BLANKVERIFY errors began at `0x41c00400`. TI SLAAEO4 §2.3 and SLAU846F §4.4.6
identify the second 1 KiB as the nonerasable hardware monotonic-counter OTP
sector, read-only after INITDONE. The commissioning payload now covers only
`0x41c00000–0x41c003ff`; the second sector is read/compared and never included
in a write or blank command. The full 2 KiB backup is retained. No NONMAIN
programming was attempted during these checks; runtime firmware is unchanged.

Fresh-Amiga inspection passed after external XDS110 isolation. The first lower
CSC write passed exact payload readback and preservation of all complete-state
bytes, but the host stopped on one BLANKVERIFY result at all-FF word `0x29e0`.
SLAU846F §6.3.6 documents that all-ones programming can still pass BLANKVERIFY.
The native host correction requires raw readback at such explicitly programmed
words and accepts either blank result there; unused regions retain strict guards.
Offline regression cases reproduce that result, reject corrupt FF readback and
unexpected occupancy in CSC/journal padding, and cover resuming at upper CSC
without rewriting the correct lower copy. No further hardware write was attempted;
all application slots, DATA/journal and NONMAIN/OTP remain as initially captured.

After reviewed provisioning, the fresh PCB still needs normal boot, genuine CAN
replies, cold-start persistence, updates in both directions and rollback checks.
A successful build, model test or CRC alone is not hardware validation. Another
board needs its own GPIO/clock/transceiver and recovery qualification; another
MSPM0 part is not automatically supported.

References: [TI factory boot/security behavior](https://www.ti.com/lit/ug/slau846/slau846.pdf),
[SEGGER erased value/blank checks](https://kb.segger.com/TI_MSPM0G#Erased_value_and_Blank_Check),
[TI G3519 memory map, including 2 KiB NONMAIN](https://www.ti.com/lit/ds/symlink/mspm0g3519.pdf).
Private per-board logs/backups remain outside version control; never commit
NONMAIN dumps or other potentially sensitive provisioning data.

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
