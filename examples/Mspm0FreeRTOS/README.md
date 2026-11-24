# MSPM0G3519 FreeRTOS application

Minimal application behind the existing CSC: Classic CAN echo `0x500` → `0x501`,
plus the unchanged CAN firmware updater and automatic 1 Hz identity heartbeat.
Lighting outputs remain disabled.
This is the Amiga PCB configuration (16 MHz crystal, PA12 TX / PA13 RX,
500 kbit/s), not a TCU or LaunchPad hardware configuration.

CAN update, timeout rollback and application-stall watchdog observations are
recorded for the Amiga PCB. Journal readback proves durable FreeRTOS confirmation
and cold-boot selection, followed by fallback after three starts without a healthy
acknowledgement. A controlled repeat verified three power cycles and two software
resets with exact image/journal evidence through boot 41. After an additional
operator-confirmed power interruption, boot 42 passed the final CAN check.
The unchanged build-1 image is ready to freeze as this board's development baseline.
The existing NoRTOS echo example, CSC, protocol and host flasher are unchanged.
The pre-heartbeat baseline is preserved at annotated tag
`mspm0-freertos-validated-2026-11-24` (commit `e207a57`). Heartbeat validation is
recorded separately in [heartbeat-validation.md](../../docs/mspm0/heartbeat-validation.md).
The heartbeat milestone passed all four approved CAN transfers; clean image B
is confirmed at boot 47, with unchanged NoRTOS build 2 as fallback. The passive
Python monitor captured the real transition from dirty A to clean B.

See the [hardware qualification record and resume commands](../../docs/mspm0/freertos-validation.md).

## Build and test

From the updater repository:

```sh
make -C examples/Mspm0FreeRTOS test SDK_DIR=/path/to/mspm0-sdk
make -C examples/Mspm0CanEcho test SDK_DIR=/path/to/mspm0-sdk
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```

Use GCC 10.3.1, SysConfig 1.28.2 and MSPM0 SDK 2.11.00.07, commit
`e6793f41ce464fe78f03f100e715d5e30b43f25a`. The new build checks this SDK revision
and rejects tracked changes to its kernel, GCC startup and DriverLib sources.
FreeRTOS 11.2.0, its GCC Cortex-M0 port and `heap_4.c` compile from SDK sources
into `build/libfreertos.a`; no precompiled FreeRTOS library is used or committed.
The GCC startup, flags and SDK FreeRTOS configuration come from the working
`mspm0-freertos-gcc` build. DriverLib uses the same SDK GCC archive as the existing
validated application. POSIX, DPL and CCS are not needed.

`make` produces `build/app.elf`, `app.map` and `app.bin`, and builds no CSC or
NONMAIN artifacts. It also generates `fw_build_metadata.h` and
`build-manifest.json` in that ignored build directory. `SDK_DIR` defaults to
`../mspm0-sdk` beside this repository;
override `SYSCONFIG`, `CROSS_COMPILE`, `BUILD_DIR` or `HOST_CC` as needed.
Clean or use a separate build directory when changing tool paths, flags or
`BUILD_ID` (the existing numeric image-header build field, default 1).
The tests use this reference example's node ID and node type of 1.

For example, a second image for later hardware qualification can be built with:

```sh
make -C examples/Mspm0FreeRTOS BUILD_DIR="$PWD/build/freertos-build2" BUILD_ID=2
```

The new native tests exercise the real service, protocol, backend, journal and
boot policy with the existing flash model and unmodified Python flasher. They
cover both physical bank directions, interrupted programming, trial rollback,
handoff validation, startup health and application watchdog gating. Artifact
tests inspect actual ELF load ranges and vectors, and run the existing image
validator. These tests do not simulate the FreeRTOS scheduler or analog hardware.
The separate NoRTOS suite checks the pinned source and binary equivalence baseline.

## Integrate an application

Start a consuming repository with:

```text
my-firmware/
  Makefile
  app_main.c
  app_config.h
  FreeRTOSConfig.h
  board/board.c
  board/board.syscfg
  third_party/can-fw-update/    pinned submodule
  third_party/mspm0-sdk/        pinned submodule
```

Copy this example's `app_main.c`, `app_config.h`, `FreeRTOSConfig.h` and `board/`;
use the Makefile below.
Review the schematic and configure safe GPIO, clocks and CAN in the project.
`board.c` supplies just two hooks: `fw_board_safe_init()` before backend startup
and `fw_board_can_init()` from the service task. The latter calls SysConfig after
the scheduler starts. CPU clock must already match `configCPU_CLOCK_HZ` when the
scheduler starts and remain unchanged; the example uses 32 MHz throughout.
Keep SysConfig's CAN message RAM compatible with dedicated TX buffer 0 and
RX FIFO 0. Add application receive filters as needed while retaining this node's
updater command/data IDs. Only standard Classic CAN data frames enter the service.

The consuming Makefile is:

```make
UPDATER_DIR := $(CURDIR)/third_party/can-fw-update
SDK_DIR := $(CURDIR)/third_party/mspm0-sdk
BOARD_DIR := $(CURDIR)/board
APP_SOURCES := $(CURDIR)/app_main.c
include $(UPDATER_DIR)/mspm0/freertos.mk
```

Add application C files to `APP_SOURCES`, using distinct basenames. Build paths
should not contain spaces. There is no dependency on the original
`mspm0-freertos-gcc` directory after integration.

`app_config.h` is the application identity configuration:

```c
#define FW_NODE_ID 1U
#define FW_NODE_TYPE 0x0001U
```

Node ID must be 1–31 and match the installed CSC. Node type must be 1–65535.
Calling `fw_start()` automatically enables the heartbeat through the existing
CAN service task. No heartbeat task, timer or application callback is needed.
Identity uses a separate CAN message; the existing image header and updater
wire protocol remain unchanged. See the [CAN ID registry](../../docs/can-id-allocation.md).

### Git identity and heartbeat monitor

`FW_REPOSITORY` defaults to `$(CURDIR)`, the consuming project's make directory.
Git finds that directory's enclosing repository; it does not use the updater
script/submodule's directory. Thus a TCU project advertises its firmware commit,
not its `can-fw-update` dependency commit. Set `FW_REPOSITORY` explicitly if your
build directory is outside the firmware repository. The reference example uses
the enclosing `can-fw-update` repository when built here.
If invoking this example directly inside an updater submodule rather than using
the consuming project's Makefile, explicitly pass `FW_REPOSITORY=/path/to/firmware`.

Every make invocation refreshes metadata, rewriting files only when content
changes. The header embeds the first eight hexadecimal commit digits as a
32-bit value and a dirty bit. The manifest retains the full commit SHA and
whether an explicit override was used. No timestamps or absolute paths enter
these files. Tracked/staged changes and changed/dirty submodules set dirty,
including untracked content within a submodule. Ordinary untracked files in the
consuming repository are ignored; add application inputs to Git before relying
on a clean identity. These flags are diagnostics, not build attestation.

Source exports without Git fail clearly unless given a full revision override:

```sh
make FW_REVISION=0123456789abcdef0123456789abcdef01234567 FW_DIRTY=0
```

`FW_REVISION` accepts a full 40- or 64-digit SHA. `FW_DIRTY=0` or `1` explicitly
overrides cleanliness; without Git and without a dirty override it defaults to
dirty. Release tooling is responsible for the accuracy of explicit overrides.
The numeric `BUILD_ID` remains the existing independent image-header field.

With SocketCAN already configured at the board's bitrate:

```sh
python3 host/heartbeat.py --channel can0
python3 host/heartbeat.py --channel can0 --offline-timeout 5
```

The passive monitor never sends frames. It displays all observed nodes and marks
them offline after three seconds by default; unknown node types stay numeric.
`host/heartbeat_protocol.py` provides the decoder/node state without terminal or
CAN I/O for future GUI reuse. Recovery/CSC transmission is deferred, so recovery
boots may be silent. Heartbeats report this executing application's compiled
metadata and its current pending-confirmation state.

Applications include `freertos.h` and use four functions:

| Function | Application responsibility |
| --- | --- |
| `fw_start()` | Call once from `main()`, before creating application tasks and starting the scheduler. Treat failure as fatal. |
| `fw_can_receive(&frame, timeout_ms)` | Receive application frames in task context; updater frames are handled internally. |
| `fw_can_send(&frame)` | Queue a standard Classic CAN frame without blocking; handle `false` for a full queue or invalid/reserved ID. |
| `fw_app_progress()` | Call from one application health task after meaningful work/health checks, more often than once per second. |

See `app_main.c` for the complete static-task echo example. Its 20 ms receive
timeout lets it report progress when no frames arrive. Updater startup, CSC
handoff checks, journal matching, polling and deadlines are internal to the
service. Trial confirmation remains an explicit host action; CRC validation
and application progress never confirm a trial automatically.

## Scheduling and watchdog contract

One statically allocated task owns MCAN, protocol state and the flash backend.
It runs at priority 2; the example application runs at priority 1. Separate RX/TX
queues each hold eight application frames. Each pass receives at most 32 hardware
frames, handles updater traffic first, then attempts one queued app transmission
then considers one heartbeat and delays one tick. Application tasks must not
access MCAN or backend functions directly. Updater ranges `0x600–0x61f`,
`0x640–0x65f`, `0x680–0x69f` and heartbeat range `0x6c0–0x6df` are reserved;
other nodes' infrastructure traffic is consumed rather than sent to the application.
The copied hardware filter currently accepts only `0x500–0x67f`.

Updater replies use the existing single hardware TX buffer, with a bounded
100 ms wait that yields. Queued application traffic does not block the service
waiting for a free hardware buffer. RX application queue overflow latches a
health failure; the example also treats a failed echo enqueue as fatal. The
queues are bounded, not a promise of lossless operation at every bus load.
There is no hard real-time latency guarantee during flash operations.

Heartbeat encode/timing is portable C in `common/heartbeat.[ch]`. The first frame
is due after one second; each due interval is consumed even when RX/update work,
application TX, or a busy hardware buffer prevents transmission. Active transfers
suppress heartbeat. There is no backlog or catch-up burst. The counter increments
only on hardware acceptance and wraps at 255. An already submitted frame cannot
be preempted; update responses have higher CAN arbitration priority. Heartbeats
neither feed the watchdog nor supply application progress, and stop on a latched
health failure. Loaded buses/programming may exceed the monitor's offline timeout.

FreeRTOS owns SysTick, SVC and PendSV at the application's VTOR (`0x4000`).
The adapter requires 1 ms, 32-bit ticks, static allocation and tickless idle off.
The small config wrapper reuses the SDK defaults, disables the unused software
timer task, and resets on assertion, allocation failure or stack overflow.
The example's tasks/queues are static; the working SDK `heap_4` configuration
remains available for future application allocations.

The hardware watchdog retains its nominal five-second period. There is one
startup feed before application health exists. Subsequent feeds, including
feeds from backend erase and CRC loops, require fresh application progress.
Those backend feed points also yield one tick so the application can run.
A missed one-second progress deadline or explicit fault latches until reboot;
late progress cannot clear it. A failed application receives no updater replies
and cannot be confirmed through the service. A stalled service cannot feed the
watchdog. No idle or interrupt hook feeds it. A tick/interrupt hang is covered
by the independent watchdog, whose real timing still needs hardware validation.

Only the designated health task should call `fw_app_progress()`. For a product
with multiple critical tasks, it must first check those tasks' real progress;
independent unconditional feeds from multiple tasks could mask a failure.
Do not put progress reports in a timer/idle/interrupt hook or a separate task
that continues reporting while the actual application is stuck.

## Bare-metal use and boot compatibility

`mspm0/service.[ch]` has no RTOS or peripheral types. A bare-metal foreground
adapter can initialize it from the validated CSC handoff, report application
progress, call `fw_service_poll()` and offer frames to `fw_service_handle()`;
`true` means consumed, `false` means dispatch to the application. Supply the
existing `hardware.h` operations and gate every watchdog feed with
`fw_service_watchdog_allowed()`. If reusing `application_driver.c`, provide the
monotonic millisecond clock and a suitable `fw_driver_wait()` (a no-op is adequate
for a foreground loop). After RX and application TX, call
`fw_service_heartbeat(now_ms, idle)`; pass false when higher-priority work was
handled or application TX is queued. Supply the nonblocking
`fw_driver_try_send()` operation, compile `common/heartbeat.c`, and generate
`fw_build_metadata.h` with `tools/git_metadata.py` using the consuming repository.
The FreeRTOS Make include and adapter already do all of this.
Do not call service/backend methods concurrently. This
milestone leaves the validated bare-metal example on its existing integration.

The application retains the original 32-byte image format, logical link address
`0x4000`, 240 KiB slot size, SRAM handoff at `0x2020ff00`, node addressing,
224-byte blocks, CRC32, trial timeout and journal/backend behavior. It uses the
existing linker script, including the NONMAIN/data payload exclusions and main
stack reservation. The application-only DriverLib adapter reuses the validated
flash/ECC operations: hardware BLANKVERIFY before programming, generated ECC,
readback through the existing backend, and writes restricted to inactive
application/journal regions. CSC recovery still uses its independent NoRTOS code.

This image requires an already commissioned, matching CSC. It is not a standalone
image at address zero. Initial provisioning still follows the separately reviewed
[commissioning procedure](../../docs/mspm0/uniflash-commissioning.md); this Makefile
does not provision a board or select replacement CSC/NONMAIN artifacts.

## Hardware qualification

The [qualification record](../../docs/mspm0/freertos-validation.md) contains
results, artifact identities and repeatable commands. Updates, explicit boot
confirmation, interruption, real 120-second rollback, watchdog fallback, and
FreeRTOS ↔ NoRTOS transitions passed using CAN only. CSC and NONMAIN were not
programmed. At the end of CAN testing, boot 22 was confirmed FreeRTOS with the
known-good NoRTOS image as fallback. Initial adapter recovery notifications were retained as failed runs;
subsequent complete transactions passed all strict transport checks.

`tests/mspm0_freertos/stalled_app.c` is an explicit fault fixture, built only by
overriding `APP_SOURCES` into a separate build directory. The host test's
`service-watchdog` mode observes the independent updater service after the app
suspends, never confirms it, and requires recovery before the trial deadline.
It is not part of normal builds.

The journal explains the earlier fallback: boots 28–30 lacked healthy records,
then CSC selected the intact previous image at boot 31. Power/contact instability
is a hypothesis, not an established cause. The unchanged FreeRTOS build 1 was
restored and durably confirmed; repeated power cycles and software resets retained
it with matching image hashes and healthy journal records through boot 41.
Recent timed-isolation cycles did not include voltage measurements. The final
boot-42 CAN check passed after an operator-confirmed power interruption; boot 41
remains the last directly fingerprinted image/journal capture. Native post-reset
read limitations are in the linked qualification record.
Before production use, measure stacks
(especially the 1024-word service stack), loaded scheduling and maximum-size
flash/CRC timing, and exercise separate service/interrupt stalls. Formal brownout
testing remains deferred; these development tests do not establish safe real-time
behavior for a future TCU or qualify another PCB configuration.
