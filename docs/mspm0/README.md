# MSPM0 CAN updater

GCC, C99, NoRTOS and TI DriverLib. The validated port is the MSPM0G3519 on the
Amiga Lighting Controller, with Classic CAN at 500 kbit/s. Its lighting enables
remain disabled. ESP32 remains in `src/`; MSPM0 runtime code is in `mspm0/`.
Both use the unchanged root `protocol.json` and `host/flash.py`.

A new [GCC/FreeRTOS application example](../../examples/Mspm0FreeRTOS/README.md)
adds a small application service behind the same CSC. It builds the pinned SDK
kernel from source and leaves this validated NoRTOS example unchanged. Its
offline tests and CAN hardware checks pass, including both update directions,
rollback, application-stall watchdog recovery and repeated power-cycle/software-reset
persistence. The unchanged build-1 image is ready to freeze as this board's
development reference. See the
[qualification record and remaining limits](freertos-validation.md).

Applications using that service automatically send a best-effort 1 Hz heartbeat
after `fw_start()`. Configure `FW_NODE_ID` / `FW_NODE_TYPE` in `app_config.h`;
Git metadata comes from the consuming project's repository. See
[CAN infrastructure IDs](../can-id-allocation.md), the example's build/monitor
instructions, and [heartbeat validation](heartbeat-validation.md).
The pre-heartbeat baseline remains tagged `mspm0-freertos-validated-2026-11-24`.

[Recovery and commissioning](recovery.md) · [Validation and limitations](validation.md) · [XDS110/UniFlash qualification](uniflash.md)

[External XDS110 commissioning](uniflash-commissioning.md) passed fresh-Amiga
provisioning, cold boot, CAN updates in both directions, interruption, rollback
and persistent upper-bank selection across a second fully discharged cold cycle.

J-Link fresh-board commissioning is stopped with an unvalidated capture path.
Use the TI-native procedure for fresh boards. The embedded runtime remains the
validated implementation; installed-CSC J-Link recovery remains separate.

## Build the reference example

Requires ARM GCC 10.3.1, TI MSPM0 SDK 2.11.00.07, SysConfig 1.28.2, a native C/C++
compiler, Python 3.10+ and `python-can`. SDK commit:
`e6793f41ce464fe78f03f100e715d5e30b43f25a`.
From the updater repository:

```sh
make -C examples/Mspm0CanEcho test SDK_DIR=/path/to/mspm0-sdk
python3 -m unittest discover -s tests -v
```

The first command builds CSC, both echo images and the native MSPM0 regression
models, then runs the MSPM0 suite. The second runs the existing ESP32/client suite.
`SYSCONFIG`, `CROSS_COMPILE`, `HOST_CC` and `BUILD_DIR` can be overridden.
No test command communicates with hardware. Outputs default to the example's
`build/`, never the SDK or runtime source directories. `validated.json` pins
runtime/guard sources, tool versions and all three reference binary hashes.
Binary equivalence requires those tool versions and the unchanged example/node.

The protocol suite alone requires neither the TI SDK nor ARM tools:

```sh
make -C examples/Mspm0CanEcho test-protocol
```

## Use as a submodule

The firmware project owns the application, board port and build outputs:

```text
my-firmware/
  Makefile
  main.c
  board/                      board.syscfg, mspm0.c, commission.json,
                              nonmain_baseline.syscfg (schema only)
  third_party/
    can-fw-update/            pinned submodule
    mspm0-sdk/                pinned submodule
  build/
  commissioning/              private per-board snapshots/plans
```

Add the updater from your remote and pin a reviewed MSPM0 commit. Add the SDK
from `https://github.com/TexasInstruments/mspm0-sdk.git` and pin the commit above.
Commit the two gitlinks and `.gitmodules` in the firmware repository. Cloning a
consumer then uses `git submodule update --init --recursive`.

Copy `examples/Mspm0CanEcho/board/` and `app_main.c` (as `main.c`) into the project
for the first integration. Review the actual schematic before changing pins,
safe output levels, clock sources or CAN timing. Do not copy Amiga GPIO safety
settings blindly into a different board. Only this part/layout is supported by
commissioning; another MSPM0 part needs a reviewed port, not just a JSON edit.

The complete starting Makefile is:

```make
UPDATER_DIR := $(CURDIR)/third_party/can-fw-update
SDK_DIR := $(CURDIR)/third_party/mspm0-sdk
BOARD_DIR := $(CURDIR)/board
APP_SOURCES := $(CURDIR)/main.c
include $(UPDATER_DIR)/mspm0/mspm0.mk
```

`make` builds `build/boot.bin` and `build/app.bin`. Add C files to `APP_SOURCES`
as needed, using distinct basenames. `BOARD_DIR` selects one explicit board port;
there is no runtime board framework. `NODE` defaults to 1. Keep it consistent with
`board/commission.json` and all installed CSC/application images. Clean before
changing node, compiler flags or tool paths. Build paths should not contain spaces.
`make flash` deliberately refuses; use the separately reviewed commissioning tool.
The full `make test` fixture belongs to the echo example; consumers can run
`make test-protocol` and their own application tests.

The NONMAIN schema is generated separately, only when needed for commissioning:

```sh
make "$PWD/build/nonmain-baseline/bcr.bin"
```

It is never linked into either firmware image. Do not flash it directly.

## Minimal application contract

The reference `app_main.c` is the complete minimal application. Keep its header
and startup sequence: safe outputs/early watchdog, tick, handoff checks and
`backend_start()`. The fixed SRAM handoff is consumed by CSC; it is not an
alternative to durable journal validation.

| Existing interface | Application responsibility |
| --- | --- |
| `backend_start()` | Initialize from the validated CSC handoff as shown in the example. |
| `fw_handle()` | Offer every received frame to the updater first, with accurate standard/extended, remote and FD flags. It returns whether the frame was handled. |
| `fw_poll()` | Call regularly from the foreground loop with `hw_millis()`. It services protocol deadlines and the watchdog. |
| `backend_healthy()` | Call after startup health checks succeed; the existing 10-second policy clears confirmed-image startup attempts. It does not confirm a trial. |
| `hardware.h`, `mspm0.h` | Board support owns flash, reset, watchdog, time, send and recovery operations. Applications reuse these operations. |

The echo example calls `hw_run()`. A product application can replace that call
with its own short DriverLib receive loop, dispatch unhandled frames to its
application, and retain the calls above. Initialize the board peripherals as the
reference loop does. Do not change the shared board recovery loop just to add
application messages: CSC must remain independently usable with invalid apps.

CSC links only fixed updater/boot sources and the selected board support.
`APP_SOURCES` never enter its link. Applications must preserve the linker contract,
SRAM handoff, tick/fault handlers and watchdog behavior. Do not feed the watchdog
from an interrupt that would conceal a blocked foreground loop. Startup and loop
latency must fit the nominal five-second watchdog and existing protocol deadlines.

## Fixed flash and boot contract

| Physical range | Purpose |
| --- | --- |
| `0x00000000–0x00003fff` | CSC A, 16 KiB reserved |
| `0x00004000–0x0003ffff` | Application A |
| `0x00040000–0x00043fff` | Identical CSC B |
| `0x00044000–0x0007ffff` | Application B |
| `0x41d03800–0x41d03bff` | Journal page 0 |
| `0x41d03c00–0x41d03fff` | Journal page 1 |

Applications always link at logical `0x4000`; CSC selects the physical bank
before INITDONE. Normal application updates can write only the logical inactive
application and the journal. CSC and NONMAIN are outside the CAN write boundary.
The linker excludes NONMAIN/BSL/data payloads and reserves the SRAM handoff at
`0x2020ff00`. Keep the layout, linker, image validation and board flash bounds
consistent and unchanged for this port.

BEGIN durably invalidates only the inactive descriptor before erase. END validates
vectors/header/size and flash CRC, then publishes a candidate. Before launching,
CSC durably records a trial. A failed trial or reset before confirmation selects
the fallback; no valid app leaves CSC in independent CAN recovery. Normal confirmed
startup failures are bounded too. Details are in [recovery.md](recovery.md).

## CAN operation after commissioning

Use stable power, proper termination and a direct CAN adapter/PCB GND connection.
The Amiga port uses PA12 TX, PA13 RX, a 16 MHz crystal, 40 MHz CAN clock and 32 MHz
CPU. Bring up SocketCAN separately:

```sh
sudo -v
./third_party/can-fw-update/tools/mspm0/reset_can.sh
```

Require `can0` UP, ERROR-ACTIVE and 500000 bit/s. A changing-payload echo test and
confirmed boot observation use explicit application and expected boot ID:

```sh
python3 third_party/can-fw-update/tools/mspm0/test_boot_can.py \
  --image build/app.bin --boot-id 1 --node 1 --report logs/boot.json
```

The expected boot ID must match the actual journal, not an assumed reset count.
The checker requires 12 seconds of stable confirmed PINGs, 20 correct `0x500`
request/`0x501` reply exchanges and a fresh final PING, with no CAN errors. Echo
IDs are not node-addressed; use an isolated bench. A transmit ACK/local echo does
not count as an MCU reply.

Subsequent application updates use the existing shared host:

```sh
python3 third_party/can-fw-update/host/flash.py build/app.bin --channel can0 --node 1
```

For controlled qualification, `tools/mspm0/test_can_update.py` retains confirm,
interrupt, rollback and watchdog test modes, with independent raw CAN error
logging. The two-node bench can use `--reboot-silence 1.5` to avoid transmitting
while its only peer restarts. Watchdog testing needs an intentionally faulted
fixture, never a normal release. These are state-changing hardware tests.
