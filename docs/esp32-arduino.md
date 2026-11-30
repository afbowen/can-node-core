# ESP32-C3 / Arduino usage

The example uses node ID **1**, **500 kbit/s** Classical CAN, TX on GPIO **2**, and RX
on GPIO **3**. GPIO **21** drives the example board's transceiver standby pin low.
Adapt these pins and the standby handling to your board. Use an external CAN
transceiver, a common ground, and termination at both ends of the bus. Use a trusted
CAN bus: this protocol does not authenticate firmware or update requests.

## Install and build

Install Arduino CLI and the ESP32 board package. The example has been built with
Arduino-ESP32 **3.3.12**:

```sh
arduino-cli core update-index --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli core install esp32:esp32@3.3.12 --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
```

Run the following from this repository's root. Generate identity before each build
so the heartbeat describes the source being compiled. This board configuration enables
USB serial output on the ESP32-C3's native USB port and uses the default 4 MB OTA
partition layout:

```sh
python3 tools/git_metadata.py --repository "$PWD" \
  --header build/metadata/fw_build_metadata.h --manifest build/metadata/build-manifest.json
arduino-cli compile --fqbn esp32:esp32:esp32c3:CDCOnBoot=cdc,PartitionScheme=default \
  --library "$PWD" --build-path "$PWD/build/CanOtaExample" \
  --build-property "compiler.cpp.extra_flags=-I\"$PWD/build/metadata\"" \
  examples/CanOtaExample
```

Select the board and flash size that match your hardware. The partition table must
contain `otadata` and two OTA application slots (`ota_0` and `ota_1`). Each slot must
fit your compiled application. A "No OTA" layout will not work. CAN updates replace
the application only; they do not change the bootloader or partition table.

## First installation over USB

Install the bootloader, partition table, and updater-enabled application once over
USB. After building with the command above:

```sh
arduino-cli upload --fqbn esp32:esp32:esp32c3:CDCOnBoot=cdc,PartitionScheme=default \
  --port /dev/ttyACM0 --input-dir build/CanOtaExample
```

If necessary, use your board's BOOT/RESET buttons to enter the download bootloader.
Check the serial output at 115200 baud for `CAN ready; firmware confirmation is
managed by the uploader` and a heartbeat on CAN ID `0x6C1` approximately once per
second. The initial USB installation normally needs no confirmation. This USB
step is also required when upgrading from firmware that does not answer `PING`;
the new uploader refuses to start a transfer to an unsupported image.

## Use in your application

Pass `--library /path/to/can-node-core` when compiling your own Arduino sketch, or
install this repository as an Arduino library. See
[`CanOtaExample.ino`](../examples/CanOtaExample/CanOtaExample.ino) for TWAI setup.
The application owns the CAN driver and receives messages:

```cpp
#include <CanFwUpdate.h>
#include <fw_build_metadata.h>

CanFwUpdate updater(1);  // Choose a unique node ID in 1..31.

void setup() {
    // Initialize your CAN driver and other application hardware here.
    // Complete self-checks; reset if initialization fails.
    updater.enableHeartbeat(1, FW_GIT_HASH, FW_GIT_DIRTY);  // Application type 1.
    // Leave firmware confirmation to the uploader's PING/CONFIRM exchange.
}

void loop() {
    twai_message_t msg;
    bool idle = true;
    while (twai_receive(&msg, 0) == ESP_OK) {
        idle = false;
        if (!updater.handleMessage(msg)) {
            // Handle application CAN traffic here.
        }
    }
    // Run application work without long blocking delays.
    // Set idle = false if application CAN transmission is pending.
    updater.poll(idle);
}
```

Dispatch messages and call `poll()` frequently from the same task. The updater uses
Arduino's global `Update` object; do not run another updater concurrently. If your
CAN acceptance filter is restrictive, allow both update command and data IDs.
Reserve these standard CAN IDs for each node:

| Purpose | ID | Node 1 |
| --- | --- | --- |
| Commands to device | `0x600 + node` | `0x601` |
| Data to device | `0x640 + node` | `0x641` |
| Status from device | `0x680 + node` | `0x681` |
| Application heartbeat | `0x6C0 + node` | `0x6C1` |

Every replacement application must include the updater and this integration to
remain updateable over CAN.

### Shared heartbeat and build identity

`enableHeartbeat(nodeType, revision, dirty)` enables the application heartbeat.
Choose a node type in 1–65535 to identify your application; it is independent
of processor type and node ID. The call returns false for an invalid node/type.
Without this call the updater sends no heartbeats. Call it once after CAN setup;
the first heartbeat is due one second later. No extra task or timer is needed.

The eight-byte payload carries application type, eight hexadecimal Git revision
digits, dirty/recovery/pending flags, and an eight-bit counter. The ESP32 adapter
sets pending while awaiting the uploader's `CONFIRM`, clears recovery for application
firmware, and advances the counter only when TWAI accepts a transmission. See the
[shared CAN ID and payload definition](can-id-allocation.md).

Heartbeats are best effort. `poll(false)`, pending CAN RX/TX, an unavailable driver,
and active firmware transfers drop a due heartbeat without catch-up. Call `poll()`
after handling RX and application TX, from the task that owns CAN. Pass false when
your application has higher-priority traffic pending. A heartbeat is a diagnostic
of this service running; application health checks and watchdog policy belong to
your application.

When building a project that uses this library, pass **your firmware project's**
directory to `git_metadata.py --repository`, even if the updater lives in a
submodule. Generate the header outside Arduino's build directory and add its
directory through `compiler.cpp.extra_flags`, as above. Repeat generation before
every compile. The script reports tracked/staged changes and dirty submodules;
ordinary untracked files in the consuming repository are ignored. Add application
inputs to Git before relying on a clean identity. The manifest retains the full
commit SHA; the heartbeat prefix and dirty bit are diagnostics, not attestation.

For source exports without Git, pass `--revision FULL_COMMIT_SHA --dirty 0` (or
`--dirty 1`). Missing Git metadata without an explicit revision is an error.

After installing `python-can` as described below, observe nodes without sending
traffic:

```sh
.venv/bin/python host/heartbeat.py --channel can0
.venv/bin/python host/heartbeat.py --channel can0 --offline-timeout 5
```

The monitor's default offline timeout is three seconds; updates and busy CAN
traffic can temporarily mark a node offline. Pending heartbeats become confirmed
after the uploader accepts the boot.

### Firmware confirmation

The library defers Arduino's automatic confirmation. After an update, the uploader
uses `PING` to identify the new boot and verify CAN communication, then sends
`CONFIRM` for that boot ID. Applications must not self-confirm: completing setup
does not establish that the host can communicate with the new firmware. A pending
image rejects another update until confirmed or rolled back.

Confirmation must arrive within **120 seconds since boot**, including setup time.
PING traffic never extends this deadline. Without confirmation, the library
requests rollback and resets into the previous bootable image. A reset before
confirmation also triggers bootloader rollback.

A watchdog is armed **before `setup()`** and only `poll()` feeds it. With the tested
core it resets the device after approximately **5 seconds** without a poll, so a
hung setup or loop cannot leave a pending image running indefinitely. Complete
setup and call `poll()` within that interval. The watchdog remains active after
confirmation; do not disable or reconfigure it. This protects the task reaching
`poll()`, not unrelated tasks or every application feature.

Use the rollback-enabled core and bootloader installed in the USB step. Both OTA
slots should retain updater-enabled firmware. Rollback requires a previous
bootable image; it cannot recover a failed initial USB installation. See
[confirmation, deadlines, and recovery testing](validation.md) for wire formats and
qualification details.

## Upload over CAN

On the Linux host, install `python-can`:

```sh
python3 -m venv .venv
.venv/bin/pip install python-can
```

Ensure SocketCAN uses the same bitrate as the application. If `can0` is already up
at 500 kbit/s, skip this configuration:

```sh
sudo ip link set can0 down
sudo ip link set can0 type can bitrate 500000
sudo ip link set can0 up
```

Rebuild your application, then send the **application `.ino.bin`**. Do not send the
merged image, bootloader, or partition table binary:

```sh
.venv/bin/python host/flash.py build/CanOtaExample/CanOtaExample.ino.bin \
  --channel can0 --node 1
```

By default the uploader checks the new boot once before confirming it. To observe
CAN reachability for ten seconds before confirmation, add `--verify-seconds 10`.
Alternatively, `--verify-reflash` observes for 1.5 times the measured transfer
duration. Verification must fit inside the 120-second boot confirmation window.

The uploader sends 224-byte blocks and makes up to five attempts per block. Block and
data acknowledgment waits are three seconds each; the device abandons an inactive
transfer after 30 seconds. An interrupted transfer can be restarted from byte zero.
After a post-boot verification failure, wait for rollback before retrying. The
current application remains selected unless the new image passes the final CRC
and Arduino image checks and is selected for boot.

After transfer, the device schedules a reset after one second. The uploader reports
success only after a different, pending boot answers over CAN and acknowledges
confirmation. A new boot that fails verification is left unconfirmed for rollback.
If all confirmation acknowledgments are lost, the uploader reports unknown final
status: the device may already be confirmed. Check its version and heartbeat.
For a first project integration, perform two consecutive CAN updates and reset
the board afterward to verify that the confirmed image persists.
