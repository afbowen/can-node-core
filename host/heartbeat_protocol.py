"""Application heartbeat decoder and node state; independent of CAN I/O and UI."""
from dataclasses import dataclass
import struct

HEARTBEAT_ID_BASE = 0x6c0
DIRTY, RECOVERY, PENDING = 1, 2, 4


@dataclass(frozen=True)
class Heartbeat:
    node_id: int
    node_type: int
    git_hash: int
    flags: int
    counter: int

    @property
    def revision(self):
        return f'{self.git_hash:08x}'


def decode_heartbeat(identifier, data, *, extended=False, remote=False,
                     fd=False, error=False, dlc=8):
    """Return None for anything other than a valid classic standard heartbeat."""
    if (extended or remote or fd or error or dlc != 8 or len(data) != 8 or
            not HEARTBEAT_ID_BASE < identifier <= HEARTBEAT_ID_BASE + 31):
        return None
    node_type, git_hash, flags, counter = struct.unpack('<HIBB', data)
    if flags & ~7:
        return None
    return Heartbeat(identifier - HEARTBEAT_ID_BASE, node_type, git_hash, flags, counter)


@dataclass
class Node:
    heartbeat: Heartbeat
    last_seen: float

    def online(self, now, timeout):
        return now - self.last_seen < timeout


class NodeMonitor:
    def __init__(self):
        self.nodes = {}

    def observe(self, heartbeat, now):
        if heartbeat is not None:
            self.nodes[heartbeat.node_id] = Node(heartbeat, now)
