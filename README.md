# Firmware Update Over CAN

This repo contains the infrastructure and tooling to facilitate firmware udpates over CAN. There
are two core components:

- MCU Libraries: receives the new firmware binary over CAN, verifies, and installs.
- Python flashing utility: sends the firmware binary to the target device over CAN.

## Supported Platforms
- ESP32-C3 (compiled with Arduino CLI)

[ESP32 / Arduino usage](docs/esp32-arduino.md): project integration, building, initial USB
installation, and uploading firmware over CAN.

The [application heartbeat](docs/can-id-allocation.md) reports the consuming
project's Git identity. The ESP32 example enables it. Observe
nodes with `python3 host/heartbeat.py --channel can0` after installing `python-can`.

The uploader verifies a new boot over CAN before confirming it. Unconfirmed images
roll back after 120 seconds, and a startup watchdog resets a stuck setup or loop.
See [confirmation and rollback](docs/validation.md) for the protocol and recovery
checks.

## Protocol Definition
The CAN communication protocol is defined by...

- CAN IDs
- Enumerated Commands (Python to MCU)
- Enumerated Result Codes (MCU to Python)

Because these values must be known by both the Python updater and the MCU, this definition is
maintained in a common `protocol.json`. When `protocol.json` is changed (and only when it is
changed), we must run the `generate_protocol.py` script to generate...

- `CanFwUpdateProtocol.h` (used by MCU)
- `can_fw_update_protocol.py` (used by Python)

These files should be committed along with `protocol.json` so that tooling works immediately upon
cloning the repo, without needing to generate the protocol.
