# Firmware Update Over CAN

This repo contains the infrastructure and tooling to facilitate firmware updates over CAN. There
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

## Repository layout

- `protocol.json`: shared update wire definition; generated C++ and Python constants stay committed.
- `common/`: portable C heartbeat code.
- `src/CanFwUpdate.h`: public Arduino C++ API, including update state and an optional pre-flash callback.
- `src/esp32/arduino/`: ESP32 Arduino implementation; public include names remain unchanged.
- `examples/arduino/esp32c3_can_test/`: CAN bench-board pins and a build pinned to Arduino CLI 1.2.2 and ESP32 core 3.3.12.
- `host/`, `tools/`, `tests/`, `docs/`: host utilities, generation tools, offline tests, and integration/validation notes.

The consuming application owns board pins, transceiver control, CAN initialization,
output safety, and its flash layout. The updater does not encode tower-specific behavior.
The updater remains C++; the portable heartbeat helpers are C. It does not yet expose
a C-callable update API.
Additional board examples can share the same ESP32 implementation. A future native ESP-IDF
port needs its own explicitly selected build sources; placing an unconditional second backend
under Arduino's recursively compiled `src/` tree would compile both.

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
