# Amiga commissioning with external XDS110

**Qualified on one factory-fresh Amiga PCB using external XDS110 on 2026-11-18.**
Use UniFlash 9.7.1.5912 and the unchanged Amiga CSC/echo binaries. No LaunchPad
application port is involved. [Qualification evidence and limits](uniflash.md).
TI DSS requires Java on PATH; the wrapper selects UniFlash's bundled C++ libraries.

## Prepare without holding the connector

```sh
make -C examples/Mspm0CanEcho test commission-helper SDK_DIR=/path/to/mspm0-sdk
python3 -m unittest discover -s tests -v
```

`commission-helper` builds a small SRAM-only DriverLib diagnostic. It checks
every 8-byte word in MAIN, DATA and the first 1 KiB NONMAIN configuration sector
with hardware BLANKVERIFY, without
erase/program operations. It is separate from CSC/application binaries. Native
inspection canonicalizes genuinely blank words to FF and reads occupied words
exactly; raw erased bytes are never treated as proof of blank state. The second
1 KiB NONMAIN OTP sector is read twice for stability, never blank-scanned or written.

The utility validates the ELF/BIN load scope and binds both to the snapshot/plan.
The native pre-write PC guard accepts only the diagnostic's verified completion
loop, with SECSTATUS `1`, normal bank mapping and zero MAIN/DATA firewalls.
It does not accept arbitrary SRAM execution. The existing J-Link installed-CSC
repair guards remain unchanged; this is not an installed-CSC repair utility.

## Wire the external programmer

With LaunchPad USB disconnected, remove the J101 isolation shunts so its onboard
MCU, UART and power rails cannot load the external target. Use **J102**, the XDS110
side, rather than J103, which connects to the onboard MCU.

| XDS110 J102 | Amiga net |
| --- | --- |
| 2 | SWDIO / PA19 |
| 4 | SWCLK / PA20 |
| 10 | nRST |
| 3 (GND) | GND |
| 1 | **Leave disconnected** |

J102 pin 1 is wired to the probe's own 3.3 V supply, not a J-Link-style VTref
input. Do not join it to the externally powered Amiga Vref/3.3 V net. Verify the
actual TC2070 cable/adapter mapping before connecting; an unmodified ribbon may
join the two supplies. These pins are from [TI SLAU947, Figure 4-5](https://www.ti.com/lit/pdf/slau947).
This setup uses 3.3 V target logic and external Amiga power, with a direct ground.

For loose jumper wires, the corresponding XDS110-side **J101** pins are
**1 GND, 11 nRST, 13 SWDIO, 15 SWCLK**. Use the pin-1 marking and TI schematic
to identify the probe side; do not infer orientation from a photograph. The
TC2070 end still needs its actual cable/adapter pin mapping checked.

Reconnect LaunchPad USB and confirm XDS110 serial `MG000001`. Leave the TC2070
released until instructed to hold it. Confirm stable Amiga Vref and nRST and that
the previously commissioned reference PCB is disconnected from CAN and SWD.

## Read-only hold, then prepare the actual board plan

The operator holds the connector only after the read command is prepared:

```sh
python3 tools/commission.py inspect --programmer uniflash --probe MG000001 \
  --board examples/Mspm0CanEcho/board/commission.json \
  --helper "$PWD/examples/Mspm0CanEcho/build" --output "$PWD/build/amiga-new/inspect"
```

The native session has a 45-second host limit and no retries. Stop on any error,
explicitly release the connector, and investigate without asking the operator to
keep holding. Inspection holds the application out of execution and rejects nonempty MAIN or
journal, unexpected security/mapping/protection, or incompatible geometry. Before
disconnect, it selects a verified private SRAM parking loop. Debug detach may
resume that loop; it never relies on an unmanaged BKPT to hold the application.

After releasing the connector, prepare and review the per-device plan:

```sh
python3 tools/commission.py plan \
  --board examples/Mspm0CanEcho/board/commission.json \
  --snapshot "$PWD/build/amiga-new/inspect" --output "$PWD/build/amiga-new/plan" \
  --boot examples/Mspm0CanEcho/build/boot.bin \
  --app examples/Mspm0CanEcho/build/app.bin \
  --schema examples/Mspm0CanEcho/build/nonmain-baseline/bcr.bin
```

Keep these private per-device files and hashes. The plan retains exact originals,
hardware blank maps, identity, permitted sectors and NONMAIN differences. Inspect
the actual plan before further hardware access. Do not reuse another board's dump.

BLANKVERIFY is required for unused regions; programmed bytes require exact raw
readback. [SLAU846F §6.3.6](https://www.ti.com/lit/pdf/slau846) notes that programming
all ones can still pass BLANKVERIFY. Native expected references therefore use
map value `2` only for explicitly programmed all-FF words: force raw readback and
accept either hardware blank result. Actual hardware maps contain only `0`/`1`.
Unused words and all other preservation comparisons remain strict.

## Guarded programming holds

Use the actual reviewed plan SHA256, not a placeholder or a copied approval:

```sh
python3 tools/commission.py program --plan "$PWD/build/amiga-new/plan" \
  --probe MG000001 --approve-plan REVIEWED_PLAN_SHA256 --allow-nonmain \
  --stage lower-csc
```

Stages remain `lower-csc`, `upper-csc`, `app-b`, `app-a`, `journal`, `nonmain`.
The measured read-only hold was 6.4 seconds; programming takes about 10 seconds
per stage. For a legless connector, prepare these Bash commands while released:

```bash
program=(python3 tools/commission.py program --plan "$PWD/build/amiga-new/plan"
  --probe MG000001 --approve-plan REVIEWED_PLAN_SHA256 --allow-nonmain)
```

Request **HOLD**, then run the first group. An error stops the group immediately:

```bash
(
  for stage in lower-csc upper-csc app-b; do
    "${program[@]}" --stage "$stage" || exit 1
  done
)
```

Explicitly **RELEASE**, check all three success messages and saved logs, and stop
on any error. Then request a new **HOLD** for the final group:

```bash
(
  for stage in app-a journal nonmain; do
    "${program[@]}" --stage "$stage" || exit 1
  done
)
```

Explicitly **RELEASE** immediately on completion or error. These are two roughly
30-second programming holds, after the separate read-only inspection and offline
plan review. Do not rerun a failed group from the beginning. Each operation verifies
the complete expected before/after MAIN, DATA, NONMAIN, identity and hardware
blank maps. PC/security/mapping changes stop further operations immediately.
There is no automatic erase/retry/reset recovery.

After a stop, retain power and inspect the saved captures before another hold.
An already correct stage need not be programmed again: select the next stage
only after its complete expected-before state has been reviewed. Never edit
snapshots or reference hashes to bypass a failed check.

MAIN uses explicit MAIN-only sector ranges. Journal programming has **no erase**
and loads exactly 64 bytes at `0x41d03800`; the other 248 journal words must remain
genuinely blank. Both CSC/app copies and the journal must pass before NONMAIN.

NONMAIN is a separate, single TI erase/program operation, with only its 1024-byte
payload and TI's documented necessary-sector policy. Permitted value changes
are CSC `0x41c00018`, swap `0x41c0001a` (AABB to FFFF), and BCR CRC `0x41c000b4`.
Preserve all debug, BSL, recovery, password and other configuration values. The
payload ends at `0x41c003ff`; the second sector `0x41c00400–0x41c007ff` is OTP
and must never be erased/programmed. See [TI SLAAEO4 §2.3](https://www.ti.com/lit/pdf/slaaeo4).
Initial NONMAIN provisioning requires stable power; it is not power-loss qualified.

The utility uses native DSS `loadBinaryProgram` for flash, with full verification
and exact readback; `loadRaw(..., 32, false)` is used only for the RAM diagnostic.
Flash remains read-only in the debugger memory map; it is not bypassed. Disable
both flash-reset settings and both `AutoRunToLabelOnRestart`/`AutoRunToLabelOnReset`
options. Run-to-main defaults to enabled in TI DSS and must not be inherited.

TI may leave the CPU halted in its own lower-SRAM programming algorithm after
loading. That post-load context is accepted only immediately after the native
call, with halt/security/mapping/protection checked. Before any later write,
reload and verify the private diagnostic and compare the complete expected state.
The utility parks the MCU in verified SRAM before disconnect, without starting
the application. No factory reset or mass erase is used.

## Release SWD, then activate and validate over CAN

After final verified preservation, explicitly release/disconnect the TC2070.
Use a true cold power cycle to activate NONMAIN: disconnect powered CAN USB and
12 V, confirm Vref decays near zero, then restore 12 V and CAN. Debug/CAN
backfeeding must not substitute for a cold cycle. Bring `can0` up at 500 kbit/s
using `tools/mspm0/reset_can.sh`; require ERROR-ACTIVE.

Use the [existing CAN commands](README.md#can-operation-after-commissioning) to
require 20 changing-payload MCU echoes without errors, stable confirmed boot,
confirmed app2/app1 updates in both bank directions, interrupted transfer and real
confirmation-timeout rollback. CRC/readback alone do not establish boot success.
Qualification finished with confirmed B/build 2, boot 7, after a second fully
discharged cold cycle. All seven stable observation runs passed 20 changing
payload echoes each; no raw CAN errors, counter increases or bus-off were observed.
For subsequent development, run the unchanged host from the updater checkout
with the consuming project's application binary:

```sh
python3 host/flash.py /path/to/application.bin --channel can0 --node 1
```

The commissioning utility is not an application update or installed-CSC repair
path.
Use CAN only after SWD release; retain the pinned J-Link CSC restoration artifacts
and [recovery procedure](recovery.md). XDS110 installed-CSC restoration remains
unqualified. Formal brownout testing remains deferred.
