# Native UniFlash BlankCheck reproduction for TI support

Prepared locally; not submitted to TI. No custom MCU flash driver or J-Link code
is involved. The fresh custom PCB is not connected or modified.

**Follow-up:** ordinary native erase/program/full verification now passes with the
standard SDK GPIO example, and its RGB blink was confirmed. TI's unmodified
`flashctl_blank_verify` example also passes the hardware blank/nonblank checks.
NONMAIN stayed unchanged. The standalone operation's timeout is therefore a
separate diagnostic issue, not a blocker for basic programming qualification.

## Environment and observed result

- Ubuntu 22.04.5 x86_64; UniFlash 9.7.1.5912, emulation package 21.1.0.4116.
- LP-MSPM0G3519, powered from its USB connection, onboard target over SWD.
- XDS110 Embed with CMSIS-DAP, serial MG000001, firmware 3.0.0.45 after TI's
  automatic upgrade from 3.0.0.31. USB permissions and GUI dependency installed.
- TI's shipped XDS110/MSPM0G3507 CCXML example, with device references changed
  to MSPM0G3519; unmodified TI G3519 device support, GEL and flash library.
- Connected/halted MCU reports factory SECSTATUS `1`, geometry `0x40801200`.
  BCR/BSL configuration CRCs validate. Existing stock application is present.

Native connection, memory export, system reset and full data verification work.
Verification accepts the saved vector data and rejects an intentional one-byte
mismatch at `0x20`. `--list-ops` reports `BlankCheck | MassErase`; **MassErase
was never requested**. The standalone reproduction supplied no image and requested
no flash erase or NONMAIN write; the later SDK programming tests are separate.

## Minimal default-settings reproduction

With the native path variables from [uniflash.md](uniflash.md) and the supplied
[CCXML](../../tools/mspm0/mspm0g3519-xds110.ccxml):

```sh
"$UNIFLASH_DSLITE" flash --config="$UNIFLASH_CONFIG" \
  --before=BlankCheck --timeout=25
```

No file is supplied. The observed response after about 22 seconds is:

```text
CORTEX_M0P: GEL Output: Memory Map Initialization Complete
Failed: Flash Programmer: Timeout Blank Check failed!
```

Exit status is 1, a native flash-library timeout rather than a useful blank or
nonblank result. A selected last-MAIN-sector range gave the same error, but that
range's applicability to BlankCheck is not established. A bounded retry after
native System Reset and selecting `EraseECCSRAM=true` / hard reset settings also
failed. These options are not recommended as a fix; no fix was established.
Final native reset/readback confirmed the original vectors, BCR/BSL and factory
security state. Logs and raw exports are retained privately outside version control.

## Questions for TI

1. What supported native reset/loader preparation is required for G3519
   `BlankCheck`, and is this a known 9.7.1/device-library issue?
2. Does this operation use the FlashCTL hardware blank test, including ECC
   occupancy, rather than comparing raw erased bytes with FF?
3. Which documented native operation/settings select a range, including DATA
   flash and 8-byte granularity? We need to distinguish an occupied 64-byte
   journal record from its genuinely erased tail without erasing that journal.

This reproduction is diagnostic only. It does not authorize fresh-board
commissioning, a mass erase/factory reset or a custom register-level helper.
Continue ordinary native programming qualification independently; use TI DriverLib's
supported hardware primitive for the focused journal checks that need it.
