# XDS110 / UniFlash commissioning qualification

**Basic native erase/program/verify is qualified on the LP-MSPM0G3519.**
The standalone UniFlash `BlankCheck` timeout does not block this workflow.
Full commissioning is **not yet qualified**. Qualification uses the fresh Amiga
PCB with the LaunchPad's XDS110 externally and the unchanged Amiga binaries.
The lower CSC copy has been written and read back exactly. Programming stopped
on an all-FF BLANKVERIFY expectation; no subsequent stage or NONMAIN write ran.
No LaunchPad clock port or CAN hardware is needed.

The validated updater sources, binaries, flash layout, CAN protocol and recovery
guards are unchanged. J-Link commissioning development remains frozen.

## Tools and hardware

- Ubuntu 22.04.5, UniFlash **9.7.1.5912**, emulation package **21.1.0.4116**.
- XDS110 `MG000001`, firmware **3.0.0.45**, onboard LaunchPad MCU over SWD.
  TI automatically upgraded the probe from 3.0.0.31; this was not an MSPM0 image update.
- MSPM0 SDK **2.11.00.07**, ARM GCC **10.3.1**, SysConfig **1.28.2**.
- Install location: `/home/adam.bowen/ti/uniflash_9.7.1`.
- Official Linux installer SHA256:
  `40bc8f3c06c437d1b313f1f06fe1c6d9eb5366fe61cbed6d54eb0124ccb35a7b`.

The user installed `libgconf-2-4` and TI's supplied XDS USB permission rules.
The [CCXML](../../tools/mspm0/mspm0g3519-xds110.ccxml) is based on TI's shipped
example, selecting G3519. It requires one XDS110; confirm the probe serial.
It does not embed an erase policy. Always supply that policy explicitly.

## Passed LaunchPad tests

| Test | Evidence |
| --- | --- |
| Native connection/halt, export and System Reset | Successful exits; powered/halted MCU reported |
| Full verification | Accepts saved vectors; rejects changed byte at `0x20` |
| Standard `gpio_toggle_output` | Unmodified SDK source built with GCC/SysConfig; 984-byte MAIN image |
| Native erase/program/full-verify | Passed using only MAIN sector `0x00000000–0x000003ff` |
| Readback and scope | Image matches; old code at `0x2190` preserved; all 2048 NONMAIN bytes unchanged |
| GPIO application boot | Native reset/run succeeded; user confirmed RGB LED toggling |
| Standard `flashctl_blank_verify` | Native program/verify passed; unmodified TI example ran successfully |
| DriverLib hardware blank check | Erased word accepted; programmed word rejected; `gErrorType=0`, final `gCmdStatus=1` (expected failed blank check after programming) |
| SDK flash test data | `0xABCDEF00, 0x12345678` read back at `0x1000`; NONMAIN unchanged |

The second SDK example loaded MAIN `0x0–0x90f` and its RAM sections; native erase
was limited to MAIN `0x0–0xbff`. Its own test erases sector `0x1000–0x13ff` and
programs one 8-byte word there. Its red LED1 success loop completed before the
subsequent placement check below. These are
disposable LaunchPad test regions.

Both examples are copied into an ignored build directory before building;
SDK sources are not modified. NONMAIN stayed byte-for-byte identical, SHA256
`1f1be57b81746ca3ce1f5126a1c202432c7e7c060def0665a7c1e79d821ecbf2`.
Private logs, ELF files and exports remain outside version control. Raw erased
bytes are not genuine blank evidence and must not be blindly restored.

## Reproduce the basic native workflow

From this repository, build a copy of the standard GPIO example:

```sh
SDK_DIR=/path/to/mspm0-sdk
mkdir -p build/uniflash-sdk
cp -a "$SDK_DIR/examples/nortos/LP_MSPM0G3519/driverlib/gpio_toggle_output/." build/uniflash-sdk/
make -C build/uniflash-sdk/gcc MSPM0_SDK_INSTALL_DIR="$SDK_DIR" \
  GCC_ARMCOMPILER=/usr \
  SYSCONFIG_TOOL="$HOME/ti/sysconfig_1.28.2/sysconfig_cli.sh"
arm-none-eabi-readelf -lW build/uniflash-sdk/gcc/gpio_toggle_output.out
```

With the pinned tools, its only file-backed flash segment is 984 bytes at zero,
with no DATA/NONMAIN payload. The erase range below applies to that exact example;
review it if a different build exceeds the first 1 KiB sector.

These commands call TI's native executable, preserving quoted setting values:

```sh
UNIFLASH_CCS_BASE="$HOME/ti/uniflash_9.7.1/deskdb/content/TICloudAgent/linux/ccs_base"
UNIFLASH_DSLITE="$UNIFLASH_CCS_BASE/DebugServer/bin/DSLite"
UNIFLASH_CONFIG="$PWD/tools/mspm0/mspm0g3519-xds110.ccxml"
export PATH="$UNIFLASH_CCS_BASE/common/bin:$PATH"
"$UNIFLASH_CCS_BASE/common/uscif/xds110/xdsdfu" -e

"$UNIFLASH_DSLITE" memory --config="$UNIFLASH_CONFIG" \
  --range=0x41c00000,0x200 --size=8 --output=nonmain-before.bin --timeout=20
"$UNIFLASH_DSLITE" flash --config="$UNIFLASH_CONFIG" \
  --setting=FlashResetBeforeLoadSetting=true \
  --setting=FlashResetAfterLoadSetting=true --setting='FlashResetType=Hard reset' \
  --setting='FlashEraseSelection=Erase MAIN memory sectors by range (specify below)' \
  --setting=FlashEraseSectorsStartAddress=0x0 --setting=FlashEraseSectorsEndAddress=0x3ff \
  --setting='VerifyAfterProgramLoad=Full verification' --setting=FlashVerification=false \
  --flash --verify "$PWD/build/uniflash-sdk/gcc/gpio_toggle_output.out" --timeout=45
"$UNIFLASH_DSLITE" memory --config="$UNIFLASH_CONFIG" \
  --range=0x41c00000,0x200 --size=8 --output=nonmain-after.bin --timeout=20
cmp nonmain-before.bin nonmain-after.bin
"$UNIFLASH_DSLITE" flash --config="$UNIFLASH_CONFIG" \
  --setting=FlashResetBeforeLoadSetting=0 --setting=FlashResetAfterLoadSetting=0 \
  --setting='FlashEraseSelection=Do not erase Flash memory' \
  --reset=1 --run --timeout=20
```

`FlashVerification=false` selects the tested path without the optional CRC-based
verification; native **Full verification** and explicit `--verify` remain enabled.
Check command exit status; stop on any program/verify failure. This recipe is
LaunchPad-only and does not provision CSC, a journal or NONMAIN.

Native memory-export length is in target words on this configuration:
`0x200` exports 2048 bytes, and `0x20` exports 128. Check output lengths. A
run-only CLI invocation with no other action is rejected; the supported
reset-and-run command above was tested. Bare `--help` hung in this installation,
but configured read/reset/program/verify commands exited normally.

## Minimum additional CSC/journal qualification

The initial LaunchPad placement check programmed **upper CSC**, at
`0x40000–0x42b6f`, erasing only MAIN `0x40000–0x42bff`. TI full verification and
exact readback passed with the pinned CSC SHA256. Hardware BLANKVERIFY confirmed
its literal all-FF word at `0x429e0` failed the blank check on that LaunchPad.
This result is not guaranteed for all-FF programming (see below). NONMAIN remained unchanged;
all 256 journal words remained genuinely blank.

The PC guard stopped the next operation: PC changed from SRAM to `0x762` in the
SDK example despite disabled flash-reset settings. TI's bundled DSS API documents
that `loadProgram`/`loadBinaryProgram` automatically Restart; the installed G3519
GEL `OnRestart` explicitly invokes System Reset. This is a documented reset
hazard consistent with the observation; the CLI's internal call sequence was not
traced. Do not infer absence of resets from the two flash-reset settings alone.

The qualified host path uses TI **`memory.loadBinaryProgram` for flash**, with
both flash-reset settings and both auto-run-on-restart/reset settings disabled.
`loadRaw(..., 32, false)` is used only for the SRAM diagnostic: the debugger's
read-only flash map rejects it for flash. Type 8 expands bytes into target words
and must not be used for the RAM image.

The complete guarded native operation passed an **app1 → app2 → app1** sequence
at `0x44000`, erasing only `0x44000–0x46bff`. Build-ID transitions required erase
in both directions. Exact payload readback and complete before/after MAIN, DATA,
NONMAIN/OTP and blank maps matched; literal FF words were programmed and unused
space stayed blank. A complete stage took **9.9 seconds**, including both captures.

Before every write the exact, verified diagnostic completion PC is required. TI
leaves its own flash algorithm halted in lower SRAM after loading; that context
is accepted only immediately after the native call. Halt, SECSTATUS `1`, normal
mapping, zero MAIN/DATA firewalls and an inactive watchdog were verified. The
private SRAM parking loop remained safe across disconnect; no runtime firmware
workaround was introduced. The original lower SDK image remains intact, upper
CSC/app1 are staged but not booted, and CSC remains disabled in NONMAIN.

The 64-byte DATA/journal write, NONMAIN activation, application boot and CAN
acceptance remain unqualified with UniFlash. They will be tested on the Amiga,
using its hardware-validated firmware and clock/pin configuration.

On the fresh Amiga, the complete read-only factory inspection passed. The first
lower-CSC operation passed native verification, immediate raw payload readback,
and exact complete-state bytes. The only mismatch was BLANKVERIFY passing at
the image's all-FF word `0x29e0`, where the old host expectation required failure.
[SLAU846F §6.3.6](https://www.ti.com/lit/pdf/slau846) explicitly allows this after
all-ones programming; a passing result alone cannot establish that the loader
skipped the word. The host correction forces raw readback for known programmed
FF words and accepts either blank result only there. It retains strict unused
region checks. Saved captures verify all other MAIN, DATA/journal, NONMAIN/OTP
and identity contents were preserved. The MCU was parked in private SRAM.
No runtime firmware change or retry was made.

The new native path below is prepared and tested through MAIN programming; complete factory
programming and recovery remain **pending hardware qualification on the Amiga**.
Use the [external-XDS110 commissioning procedure](uniflash-commissioning.md) for
the reviewed wiring, offline build, per-device plan and short connector holds.

Keep the existing guards and reusable `commission.py` validation logic. There is
no need for another generic programmer layer or a custom flash driver.

1. **Image placement and validation.** Reuse board/node, vector/header, size,
   CRC/hash and exact-scope checks. Qualify native binary loading at the actual
   nonzero addresses, including the existing images' literal all-FF word. Verify
   both CSC copies and both application copies with TI's full verification before
   activation. Factory CSC must stay disabled during these writes. Do not copy
   the GPIO demo's automatic post-load reset settings into CSC provisioning
   without confirming that no CSC/journal execution occurs prematurely.
2. **Only the 64-byte journal record.** Reuse `initial_journal(app)[:64]`; never
   supply FF padding or a whole journal-page image. Qualify native DATA programming
   with no erase after the intended pages are known erased, preserving other DATA.
   Check the first record's contents/seal, genuinely erased unused words, and
   continuity when the real CSC appends its next record. TI's standard
   `flashctl_blank_verify` example and our existing `hw_word_blank()` both use
   `DL_FlashCTL_blankVerifyFromRAM`; that hardware primitive now passes on this LP.
   The **actual native DATA load/padding behavior remains to test**. A raw FF read
   or a successful payload CRC does not establish an unwritten journal tail.
   UniFlash's documented DATA erase option is bank-wide; do not silently expand
   the reviewed journal-page erase scope to the whole DATA bank.
3. **NONMAIN activation last.** Reuse the original per-board NONMAIN and BCR schema,
   existing BCR/BSL CRC validation and `patch_nonmain()`. The permitted value changes
   remain CSC `0x41c00018`, bank-swap policy `0x41c0001a` (AABB→FFFF) and BCR CRC
   `0x41c000b4`. All other policies, debug/recovery access and BSL remain preserved.
   Back up both NONMAIN sectors, but program only the first 1 KiB configuration
   sector. The second sector is OTP: it can never be erased and becomes read-only
   after INITDONE (TI SLAAEO4 §2.3 / SLAU846F §4.4.6). A read-only qualification
   confirmed BLANKVERIFY errors beginning at `0x41c00400`; the old 2 KiB payload
   assumption was corrected before any NONMAIN programming. OTP is preserved
   through stable exact reads, without claiming it is blank.
   Program the 1 KiB configuration-only artifact through one TI-native erase/program operation,
   with no reset while it is empty, and verify before deliberate activation.
   This NONMAIN step was **not performed** in LaunchPad qualification.

After provisioning, reuse the existing CAN tests: normal/cold boot, 20 genuine
changing-payload replies without errors, updates in both directions, interruption
and rollback. These are application-boot acceptance tests, not replaced by flash
verification. The Amiga image expects different board clock/pin wiring from the
LaunchPad; successful flashing does not demonstrate Amiga application boot on it.
Formal brownout testing remains deferred.

Use independent CSC CAN recovery first for application failures. Retain the
previously validated J-Link CSC restoration procedure unchanged. TI-native
CSC repair still needs qualification with the correct halted state, mapping and
permissions; native System Reset on a factory LP is not that proof. No mass erase,
factory reset or security-policy change was used in these tests.

## Standalone BlankCheck limitation

The exposed UniFlash `BlankCheck` operation still times out with vendor defaults
and after reset/ECC-SRAM option tests. Its range and ECC-occupancy semantics remain
unqualified. This is tracked in the [TI support reproduction](uniflash-blankcheck.md),
but is not a prerequisite for ordinary native MAIN erase/program/verify.
TI DriverLib's hardware blank check passes independently, so journal qualification
should reuse TI's supported primitive rather than add a register-level workaround.

References: [MSPM0 UniFlash guide](https://software-dl.ti.com/msp430/esd/MSPM0-SDK/2_09_00_01/docs/english/tools/doc_guide/doc_guide-srcs/uniflash_guide.html),
[UniFlash native CLI](https://software-dl.ti.com/ccs/esd/uniflash/docs/v9_7/uniflash_quick_start_guide.html),
[TI NONMAIN guide](https://www.ti.com/lit/pdf/slaaeo4),
[LP-MSPM0G3519 guide](https://www.ti.com/lit/pdf/slau947).
