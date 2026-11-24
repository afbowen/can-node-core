# Firmware Update Over CAN

This repo contains the infrastructure and tooling to facilitate firmware udpates over CAN. There
are two core components:

- MCU Libraries: receives the new firmware binary over CAN, verifies, and installs.
- Python flashing utility: sends the firmware binary to the target device over CAN.

## Supported Platforms
- ESP32-C3 (compiled with Arduino CLI)


## Concepts

### Components

- **Update Client** - the utility that allows the user to update MCU firmware over CAN.
- **Target** - the MCU being updated over CAN.
- **Update Agent** - the library running on the target MCU that handles update-over-CAN.
  - Performs MCU-side update actions on behalf of the update client.

### Operation
- The update agent is compiled as part of apps loaded onto the target.
- The user updates target firmware by pointing the update client to the desired firmware `.bin`.
- The update client opens communication with the update agent running on the client.
  -

### Blocks
The update client send firmware images to the

- **7 bytes/frame**: Classical CAN supports 8 bytes, with 1 reserved for the sequence number.
- **32 frames/block**: A convenient batching size.
- **224-byte buffer**: Small RAM footprint on the MCU.
- **Retries**: If a block fails, update client will retransmit at most 224 bytes.

## Protocol Definition
The CAN communication protocol is defined by...

- CAN IDs
- Enumerated Commands (Python to MCU)
- Enumerated States (MCU to Python)

Because these values must be known by both the Python updater and the MCU, this definition is
maintained in a common `protocol.json`. When `protocol.json` is changed (and only when it is
changed), we must run the `generate_protocol.py` script to generate...

- `CanFwUpdateProtocol.h` (used by MCU)
- `can_fw_update_protocol.py` (used by Python)

These files should be committed along with `protocol.json` so that tooling works immediately upon
cloning the repo, without needing to generate the protocol.

## Firmware confirmation and rollback

The client now verifies the new boot over CAN before confirming it. Pending images roll back
if they are not confirmed within 120 seconds, and a watchdog resets an application that stops
calling `poll()`. See [confirmation and rollback](docs/validation.md) for usage, protocol formats,
review order, requirements, and the hardware validation procedure.


## MSPM0G3519 (GCC / NoRTOS)

The MSPM0 implementation is in [`mspm0/`](mspm0/); the validated Amiga board port
and minimal application are in [`examples/Mspm0CanEcho/`](examples/Mspm0CanEcho/).
It reuses the existing protocol and Python host. ESP32 remains in `src/`.

See the [MSPM0 build and submodule integration guide](docs/mspm0/README.md),
[fresh-board XDS110 commissioning](docs/mspm0/uniflash-commissioning.md),
[J-Link recovery](docs/mspm0/recovery.md), and
[validation/remaining limits](docs/mspm0/validation.md).

The [MSPM0 FreeRTOS example](examples/Mspm0FreeRTOS/README.md) builds the SDK kernel
from source and integrates the same updater through a small application service.
CAN updates, rollback, application-stall watchdog recovery and repeated
power-cycle/software-reset persistence passed on the Amiga board;
see the [hardware record and remaining limits](docs/mspm0/freertos-validation.md).

The application service now includes an automatic 1 Hz identity heartbeat, with
Git metadata from the consuming firmware repository. See the
[CAN ID registry and payload](docs/can-id-allocation.md) and
[integration instructions](examples/Mspm0FreeRTOS/README.md).
Monitor nodes without sending traffic: `python3 host/heartbeat.py --channel can0`.
The pre-heartbeat reference is tagged `mspm0-freertos-validated-2026-11-24`;
[heartbeat qualification](docs/mspm0/heartbeat-validation.md) records successful
CAN installation of dirty/clean revisions and the actual monitor transition.
