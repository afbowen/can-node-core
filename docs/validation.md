# Firmware confirmation and rollback

## Review order

1. `protocol.json`, `tools/generate_protocol.py`, and the generated definitions:
   `ResultCode` replaces `Status`; existing numeric values and transfer frames are unchanged.
2. `src/CanFwUpdate.h` and `src/esp32/arduino/CanFwUpdate.cpp`: boot identification,
   PING/CONFIRM, absolute rollback deadline, watchdog subscription, and application hooks.
3. `host/flash.py`: session states, transfer retries, post-boot verification, and confirmation.
4. `tests/`: deterministic client simulations and the production C++ handler running against
   fake ESP32 APIs. These tests do not emulate the ESP32 bootloader or watchdog hardware.

## Build and use

Requires Python 3.10+, `python-can`, and an ESP32 Arduino core with bootloader rollback,
`verifyRollbackLater()`, and an initialized task watchdog configured to panic/reboot.
The example compiles with ESP32 Arduino core 3.3.12 and its default OTA partition scheme.
The bootloader already installed on the device must support rollback too; an application-only
CAN update cannot change that bootloader.

Build and provision as described in [ESP32 / Arduino usage](esp32-arduino.md),
including Git metadata generation. After building:

```sh
# Default: observe the pending image over CAN, then confirm it.
python3 host/flash.py build/esp32c3_can_test/arduino/esp32c3_can_test.ino.bin --channel can0 --node 1

# Observe for 1.5 times the measured transfer duration before confirmation.
python3 host/flash.py build/esp32c3_can_test/arduino/esp32c3_can_test.ino.bin --verify-reflash

# Observe for an explicit duration instead.
python3 host/flash.py build/esp32c3_can_test/arduino/esp32c3_can_test.ino.bin --verify-seconds 60
```

Match the SocketCAN bitrate to the application. The current example uses **500 kbit/s**.
Only the application initializes TWAI and receives frames. Keep passing messages to
`updater.handleMessage(msg)` and calling `updater.poll()` from the loop. No additional
application confirmation call or task is required.

The client states are:

```text
IDLE -> TRANSFERRING -> WAITING_FOR_BOOT -> VERIFYING -> CONFIRMING -> COMPLETE
                                 Any error or cancellation -> FAILED
```

During transfer, the progress bar advances only after acknowledgment. After the new boot
answers, the uploader announces that transfer is complete and it is checking CAN responses
before confirmation. A separate countdown shows the remaining observation time, replacing
the completed transfer bar. Omit verification options or pass `--verify-seconds 0` to confirm
after the initial new-boot check without an additional observation delay.
A lost block ACK is recovered by querying the block offset again. DATA ACK waits are three
seconds, shorter than the target's 30-second inactivity timeout. A lost END ACK is recovered
only if the client finds a different, pending boot and successfully confirms it.

The client first PINGs the original firmware. It refuses to transfer if the original image lacks
PING support or is already pending. Install the new library over USB on a reachable test board
first, then use the CAN client to install another image containing the same confirmation path.
Both the new and fallback applications must retain CAN update support.

## Wire format

All frames use standard 11-bit CAN IDs. Multibyte integers are little-endian.

| Direction | CAN ID | Payload |
| --- | --- | --- |
| PING request | `0x600 + node` | `[0x86]` |
| PING response | `0x680 + node` | `[0x86, pending:u8, boot_id:u32, uptime_seconds:u16]` |
| CONFIRM request | `0x600 + node` | `[0x87, boot_id:u32]` |
| CONFIRM response | `0x680 + node` | `[0x87, result:u8, boot_id:u32]` |

PING has a dedicated eight-byte layout; byte 1 is a pending flag (0 or 1), **not** a result code.
The boot ID is a random 32-bit token generated once per boot. Uptime saturates at 65535 seconds.
These fields detect unexpected reboots; they are not authentication or proof of image identity.
CONFIRM succeeds for the named boot while pending, and is idempotent after success so a lost
ACK can be retried. A mismatched boot or a transfer/reboot in progress returns `BAD_STATE`.

Existing BEGIN/BLOCK/DATA/END/ABORT frames retain their original formats. Their six-byte
responses remain `[command:u8, result:u8, committed_bytes:u32]`. Renaming the enum does not
change the wire values. Legacy clients can still transfer, but cannot confirm the resulting image;
use the updated client for the complete flow.

## Deadlines and watchdog

A pending image must be confirmed within **120 seconds since boot**, including application
setup time. PING and other traffic never extend this deadline. The handler checks it in both
`poll()` and `handleMessage()` and before confirmation. Expiration requests rollback and reboot;
if that OTA API fails, the handler requests a reset so the bootloader can perform rollback.
An unexpected reset of a pending image also invokes bootloader rollback.

The Arduino startup hook arms a watchdog user **before `setup()`**, and only `poll()` feeds it.
The installed core's watchdog timeout is used; it is **5 seconds** in the tested 3.3.12 build.
A blocking setup, stuck application loop, or failure to reach `poll()` therefore causes a panic/reset.
This subscription stays active after confirmation. Applications must complete setup and call
`poll()` within the watchdog interval. Other code must not disable or reconfigure this protection.
This does not protect startup before the hook runs, or failures after a firmware image has
already been confirmed; a reset of a confirmed image runs that same image again.

Verification durations must fit the remaining pending window. The client reserves three seconds
for rounding and confirmation, refuses impossible requests, and checks the target's boot ID,
pending flag, and nondecreasing uptime throughout extended verification. A 40-second transfer
requests 60 seconds with `--verify-reflash`. No confirmation is sent after a verification failure.

The default mode checks CAN reachability only. It does not establish that every application
feature is healthy. Extended observation catches later CAN failures and resets, but cannot
guarantee that an application will remain healthy indefinitely.

If the final confirmation ACK is lost on every attempt, the client reports uncertainty. The target
may already have marked the image valid; it must not be assumed to roll back in that case.

## Verification

Run from the repository root (requires `gcc` and `g++` for the native tests):

```bash
python3 -m unittest discover -s tests -v
```

The automated tests cover successful updates, partial blocks, lost DATA/END/CONFIRM ACKs,
verification durations, changed boot IDs, decreasing uptime, CAN disconnection, confirmation
refusal/timeouts, CRC/sequence errors, interrupted transfers, boot-time watchdog subscription,
late confirmation, the absolute deadline, and rollback API failure.
They also exercise state visibility, pre-flash callback ordering and context, retries,
ABORT/session timeout, begin/write/end failures, callback removal, and lost replies with
zero-wait CAN enqueue. Host tests verify the hook before fake flash operations; actual
application GPIO behavior requires validation in the consuming application.

Before installing on an inaccessible device, validate the following on a reachable ESP32-C3
with a known good CAN-capable fallback in the other OTA slot. Automated fakes cannot verify
flash partition contents, the installed bootloader, real power failures, or watchdog resets.

| Test | Expected result |
| --- | --- |
| Default, explicit, and reflash verification modes | Updated image replies over CAN; CONFIRM succeeds; later reset keeps it |
| Cancel or disconnect CAN during a block | Inactive image is abandoned; original firmware stays reachable |
| Disconnect CAN after reboot, before confirmation | Pending image rolls back by its 120-second deadline; fallback replies after CAN restoration |
| Repeated PING without CONFIRM for 120 seconds | PING does not extend the deadline; fallback boots |
| Crash or reset before CONFIRM | Bootloader selects the fallback; client reports failure |
| Infinite loop in pending `setup()` or the main loop | Watchdog resets the MCU; bootloader selects fallback |
| Disable CAN reception in the new image | Verification fails and the pending image rolls back |
| Cut power during transfer and before confirmation | Device recovers using a valid image; pending image is not silently confirmed |
| Drop acknowledgment frames | Retry recovery works without double-counting or premature success |

Keep USB recovery available throughout these tests. Do not deploy a partial confirmation flow,
an image without the updater integration, or an untested bootloader/partition combination to an
inaccessible device. This remains a prototype without image authentication.

The rollback behavior follows the [ESP-IDF OTA documentation](https://docs.espressif.com/projects/esp-idf/en/v5.5/esp32c3/api-reference/system/ota.html).
Watchdog subscriptions follow the [ESP-IDF task watchdog documentation](https://docs.espressif.com/projects/esp-idf/en/v5.5/esp32c3/api-reference/system/wdts.html).

## ESP32-C3 bench results — 2026-11-30

Tested one ESP32-C3 revision 1.1 with 4 MB flash, Arduino-ESP32 3.3.12, the default
OTA layout, native USB serial, and SocketCAN at 500 kbit/s. The firmware was built
from the working tree based on `0d00a4f7`, with the changes in this branch. All 40
automated tests passed, including the real C++ handler compiled with fake hardware.

| Hardware check | Observed result |
| --- | --- |
| Successful update with one DATA, END, and CONFIRM acknowledgment discarded | Client recovered, confirmed the new boot, and reported success; zero captured raw CAN error frames in this run |
| PING continuously without CONFIRM | Trial responded through uptime 119 seconds; confirmed fallback reachable 121.74 seconds after END; no CONFIRM sent |
| New application stops dispatching CAN update requests | Client refused confirmation; confirmed fallback reachable 121.62 seconds after END |
| New application hangs in setup before its first poll | Updater watchdog reported a missed feed at about 5 seconds; confirmed fallback reachable 7.07 seconds after END |
| New application hangs in loop | Updater watchdog reported a missed feed; confirmed fallback reachable 7.07 seconds after END |
| Normal update with ten seconds of observation | New boot remained reachable, was confirmed, and emitted confirmed heartbeats |
| Reset after confirmation | Same normal example remained selected; fresh PING reported a confirmed boot and heartbeats resumed |

Fault images were temporary copies of the example: one omitted message dispatch,
one waited indefinitely in setup after CAN initialization, and one waited
indefinitely in loop. The normal application binary used in these checks had
SHA-256 `1af3b4d8677e73c68ec9f5489d033833b9eee36c008c8a8818136b4c669e08f9`.
The final board was left running that example with both OTA slots containing
updater-capable firmware.

SocketCAN captured raw error/control notifications in the reset-related runs:
502 during the continuous-PING deadline check, 334 during the CAN-dispatch-failure
check, 561/649 during the setup/loop hang checks, 333 during the final normal
update, and 823 during the post-confirmation reset. The captures include controller
state notifications. Communication recovered; these results do not qualify error-free operation
on a loaded network. An earlier CAN-dispatch run was interrupted by recreation of
the host CAN interface and was excluded; the complete repeat passed.

Physical power cuts, brownout behavior, loaded-network operation, and application
functional health remain deployment-specific qualification work. These bench
results establish update confirmation and recovery on this board/configuration,
not a general production or functional-safety certification.

## Application integration checks — 2026-11-30

Validated the application state API, pre-flash callback, zero-wait replies, and
reorganized Arduino example in the working tree based on `3d60b451`. The wire
definition and host utility were unchanged. All 40 automated tests passed,
including 18 production C++ handler scenarios. Built the reference Makefile with
Arduino CLI 1.2.2 and Arduino-ESP32 3.3.12, native USB, 4 MB flash, and default OTA
partitions. The normal binary was 316240 bytes, within each 1310720-byte OTA slot.

Used the ESP32-C3 revision 1.1 bench board on `/dev/ttyACM0`, CAN TX/RX GPIO2/3,
transceiver standby GPIO21 low, and SocketCAN `can0` at 500 kbit/s. Updated over
CAN throughout; the bootloader and partition table were not reflashed.

| Hardware check | Observed result |
| --- | --- |
| Discard one DATA, END, and CONFIRM acknowledgment | Transfer recovered; new boot observed for ten seconds and confirmed; 46.0 seconds total |
| Install serial-instrumented example using the new updater | New boot confirmed; serial showed PENDING followed by READY |
| BEGIN, repeated BEGIN, and ABORT | Hook ran on each attempt before Arduino Update was running; state entered RECEIVING and returned to READY after ABORT |
| Inactive transfer with repeated PING | Returned to READY exactly 30.0 seconds after the last BEGIN; same boot remained running and confirmed |
| Restore normal example | CAN transfer and confirmation passed; instrumented source reported the pre-flash hook, RECEIVING, and REBOOTING before the normal image booted |
| Reset after confirmation | Normal image remained selected; PING reported a new confirmed boot and normal heartbeats resumed |

The instrumentation added serial logging to a temporary copy of the example;
it did not drive application GPIO loads. Callback ordering against begin/write/end
operations and flash failures was also checked using the production handler with
fake hardware. Tower GPIO safe-state behavior still needs application-level testing.

The final normal binary SHA-256 was
`41a159a39ff8eefa69d2c1dfb54cc7c2a38b48973d637eccfbf3726fe5e44505`.
The temporary instrumented binary SHA-256 was
`c434c7205ac5259ed2777e11c4bb7fe7eb7a1f5fc043ac3c4c442d2b5a24b89f`.
Both advertised revision `3d60b451` with the dirty flag set. The board was left
running the confirmed normal example, with updater-capable images in both slots.

One initial transfer stopped at 123648 bytes with host `ENOBUFS` while `can0` had
`txqueuelen=10`; the original application remained running. The queue could not be
changed without a sudo password and remained at 10. Restarting the transfer passed,
as did the two subsequent full transfers. The usage guide now recommends a host
transmit queue of 128 frames; that larger queue was not tested in this run.

Raw CAN error/control notifications numbered 0 in the discarded-ACK run, 316 during
instrumented installation, 334 during restoration, and 857 around the final reset.
Communication recovered. These checks do not qualify error-free operation on a
loaded bus, and do not add physical power-cut or brownout coverage.

Temporary reports and serial logs were retained under `/tmp/can-node-confirm-hardware/`
(runs `20261130T230733Z`, `20261130T230856Z`, `20261130T231049Z`,
`20261130T231215Z`, and `20261130T231251Z`), with lifecycle event timing in
`/tmp/can-node-app-integration-hardware/lifecycle.json`.
