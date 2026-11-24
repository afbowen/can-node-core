# CAN updater infrastructure identifiers

These are **proprietary messages, not CANopen**. All use classic CAN, standard
11-bit arbitration IDs, and `base_id + node_id`, with node IDs 1–31. Node IDs
must be unique on a bus. Base IDs themselves (node 0) are reserved and unused.

| CAN ID range | Base ID | Purpose |
| --- | --- | --- |
| `0x601–0x61F` | `0x600` | Firmware update commands |
| `0x641–0x65F` | `0x640` | Firmware update data |
| `0x681–0x69F` | `0x680` | Firmware update status |
| `0x6C1–0x6DF` | `0x6C0` | Application node heartbeat |

The updater allocations agree with `protocol.json`, generated C/C++/Python
constants, MSPM0 `protocol.c` and ESP32 `CanFwUpdate.cpp`. The heartbeat base is
defined separately in `common/heartbeat.h` and `host/heartbeat_protocol.py`;
the existing update protocol and generators are unchanged. Tests check agreement
and disjoint ranges. There are no collisions among these infrastructure ranges.

The Amiga examples' `0x500` request / `0x501` echo reply do not overlap them;
they are example traffic, not allocated infrastructure. Legacy receive guards
also reserve node-0 base IDs. The validated Amiga hardware receive filter accepts
`0x500–0x67F` (echo and update requests); transmitting heartbeat does not require
expanding it to receive heartbeats/status from other nodes. This registry does
not establish network-wide allocations; the future `usmt-protocol` repository
will own that registry. Check other network participants separately.

## Heartbeat payload

DLC is exactly 8. Both integer fields are little-endian.

| Bytes | Field | Encoding |
| --- | --- | --- |
| 0–1 | `node_type` | `uint16` |
| 2–5 | Git revision prefix | First 8 hexadecimal commit characters interpreted as `uint32` |
| 6 | Flags | Bit 0 dirty, bit 1 recovery, bit 2 pending confirmation; bits 3–7 zero |
| 7 | Counter | `uint8`, wraps 255 → 0 |

For node 1, type `0x1234`, commit prefix `89abcdef`, pending dirty build, counter
255: ID `0x6C1`, bytes `34 12 ef cd ab 89 05 ff`. Monitors display `89abcdef`.

Normal applications advertise their own compiled metadata, not another bank's
image header. Recovery/CSC heartbeat transmission is deferred; normal application
heartbeats always clear recovery. An absent heartbeat does not distinguish a
silent recovery boot from a disconnected/offline node. There is no GET_INFO
request/response protocol. Revision prefixes are diagnostic identifiers, not
cryptographic image validation or unique firmware IDs; retain the full SHA and
binary hashes in build/validation artifacts.

The first heartbeat is due after 1 second, then at intervals of at least 1000 ms
on the service clock. RX/update replies and queued application frames take
precedence. Active transfers suppress heartbeats. A busy interval is dropped,
never queued or caught up; the counter advances only when the hardware accepts
a heartbeat for transmission, starting at zero after boot. Acceptance is not
proof of delivery. Heavy traffic or programming can cause gaps and false offline
indications; the default monitor timeout is 3 seconds. This is diagnostic traffic,
not a safety watchdog.
