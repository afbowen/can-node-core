# XDS110 / UniFlash qualification

Factory provisioning, first cold boot, CAN updates in both directions,
interrupted transfer and confirmation-timeout rollback passed on a fresh Amiga
MSPM0G3519 PCB on 2026-11-18. A second fully discharged cold cycle preserved
confirmed B/build 2 at boot 7. All 140 changing-payload echoes matched, with no
raw CAN errors, counter increases or bus-off during the acceptance runs.
Use the [commissioning procedure](uniflash-commissioning.md) and
[results/limits](validation.md). Firmware, flash layout, CAN protocol and
previously validated J-Link CSC recovery remain unchanged.

## Qualified setup

- Ubuntu 22.04.5, UniFlash **9.7.1.5912**, emulation **21.1.0.4116**.
- LP-MSPM0G3519 XDS110 `MG000001`, firmware **3.0.0.45**, used externally over SWD.
  J101 isolation shunts removed; J102 pin 1 disconnected; Amiga independently powered.
- MSPM0 SDK **2.11.00.07**, ARM GCC **10.3.1**, SysConfig **1.28.2**.
- UniFlash installed at `/home/adam.bowen/ti/uniflash_9.7.1`;
  `UNIFLASH_DIR` can select another installation.
- Python 3.10+, `python-can`, Java on PATH, TI XDS USB permission rules and
  Ubuntu `libgconf-2-4`. The wrapper selects TI's bundled C++ libraries.
- Official Linux installer SHA256:
  `40bc8f3c06c437d1b313f1f06fe1c6d9eb5366fe61cbed6d54eb0124ccb35a7b`.

The [CCXML](../../tools/mspm0/mspm0g3519-xds110.ccxml) selects G3519 and requires
one XDS110; the utility checks the reviewed serial. It does not embed an erase
policy. Amiga binaries retain their validated 16 MHz clock/pin configuration;
no LaunchPad application port or CAN transceiver was added.

## Passed native operations

| Check | Evidence |
| --- | --- |
| Basic programming on the LaunchPad | Standard SDK GPIO example erased/programmed/fully verified through TI tools; user confirmed RGB toggling; NONMAIN preserved |
| Hardware blank primitive | Standard SDK FlashCTL example passed; SRAM-only DriverLib diagnostic scans MAIN, DATA and NONMAIN configuration |
| Native flash placement | Both CSC copies and both application copies matched their pinned binaries at the reviewed addresses; full preservation checks passed |
| Journal | Exactly 64 bytes loaded with no erase; record read back exactly; remaining 248 words passed hardware BLANKVERIFY |
| NONMAIN | One 1024-byte configuration-only native erase/program operation, last; only reviewed CSC/swap/CRC values changed; OTP preserved |
| Activation and CAN | Fully discharged cold boot, stable confirmed boot, changing-payload echoes, confirmed updates in both directions, interruption and real timeout rollback passed |

The read-only external capture took **6.4 seconds**. Programming takes about
**10 seconds per stage**, including full before/after captures. Use the two short
programming groups in the procedure and explicitly release the legless connector
between holds. No application runs during provisioning; after SWD disconnect,
activate NONMAIN with a deliberate full cold cycle and perform acceptance over CAN.

## Flash behavior and guards

- Hardware BLANKVERIFY is required for unused regions. Raw erased bytes are
  nondeterministic. Conversely, SLAU846F §6.3.6 states that all-ones programming
  can still pass BLANKVERIFY. The host forces raw readback at explicitly programmed
  FF words and accepts either blank result only there. An initial lower-CSC stop
  exposed this assumption; host correction `0e03b18` resumed without rewriting
  the already-correct copy. Unused-region guards remain strict.
- NONMAIN is physically 2 KiB, but only the first 1 KiB configuration sector is
  erased/programmed. The second sector at `0x41c00400` is monotonic-counter OTP;
  it is read/compared only and never included in a flash or blank command.
- Native `memory.loadBinaryProgram` programs flash with full verification.
  `loadRaw(..., 32, false)` loads only the verified SRAM diagnostic. Type 8
  expands bytes into target words; the read-only flash memory map is not bypassed.
- Both flash-reset options, both auto-run-on-restart/reset options and
  restart-on-symbol-load are explicitly disabled. Disabling flash reset alone
  does not suppress TI's run-to-main defaults or GEL restart behavior.
- Before every write, PC must match the verified diagnostic completion loop,
  SECSTATUS must be `1`, mapping normal, firewalls zero and watchdog inactive.
  TI's halted lower-SRAM loader context is accepted only immediately after its
  native flash call. No arbitrary SRAM PC is accepted before programming.
- A verified private SRAM parking loop prevents application execution after
  debugger detach. This is development/provisioning logic, not a runtime firmware
  workaround. No factory reset, mass erase, automatic retry or policy tightening
  is used.

Native CLI memory-export lengths are target words on this setup: range length
`0x200` exports 2048 bytes. Always check lengths if using the CLI outside the utility.

## Remaining limits

Standalone UniFlash `BlankCheck` still times out; its
[TI support reproduction](uniflash-blankcheck.md) is retained. It is not used by
commissioning, which uses the qualified DriverLib hardware primitive. No custom
flash driver or general debugger abstraction was added.

This is factory commissioning only. XDS110 repair/restoration of an installed
CSC-enabled target remains unqualified. A subsequent write-free qualification
halted the running Amiga at SECSTATUS `0x1405`, then invoked TI's shipped
`MSPM0_Mailbox_WaitForDebug_Auto()`. The native NRST BOOTRST pulse completed,
but SEC_AP reconnection failed with error `-615` (incorrectly formatted SWD
header). GEL timed out at 20 seconds; the host stopped the process group at its
30-second cap, without retry. No erase/program operation or restoration was
attempted. The required pre-CSC SECSTATUS `4`/entry halt and full target backup
were not established. Post-reset state and journal preservation remain unverified;
contact loss versus reset/reconnect behavior is unresolved. This attempt is not
a qualified recovery procedure.

An operator-authorized retry used an explicitly pinned **500 kHz** clock,
confirmed in TI's generated board data. Initial core connection and reads
succeeded again; initial NONMAIN/factory contents matched the first attempt.
The same `-615` error recurred at SEC_AP reconnect immediately after NRST.
The host stopped at the first logged native error, without waiting for the GEL
timeout or attempting erase/program. No full backup or restoration was performed.
The lower clock did not resolve the problem. Verify the actual nRST pulse and
Vref during the native reset, or review the minimal native reproduction with TI,
before another attempt. No runtime or factory-commissioning tool changes were made.

Use independent CSC CAN recovery for
application failures and retain the previously validated
[J-Link duplicated-CSC recovery procedure](recovery.md). Initial NONMAIN
provisioning needs stable power. Formal brownout and timed power-loss tests remain
deferred; see the voltage review and other [limits](validation.md).

References: [MSPM0 UniFlash guide](https://software-dl.ti.com/msp430/esd/MSPM0-SDK/2_09_00_01/docs/english/tools/doc_guide/doc_guide-srcs/uniflash_guide.html),
[UniFlash native CLI](https://software-dl.ti.com/ccs/esd/uniflash/docs/v9_7/uniflash_quick_start_guide.html),
[TI NONMAIN guide](https://www.ti.com/lit/pdf/slaaeo4),
[TI G-series TRM](https://www.ti.com/lit/pdf/slau846),
[LP-MSPM0G3519 guide](https://www.ti.com/lit/pdf/slau947).
