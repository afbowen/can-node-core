#!/usr/bin/env python3
"""Require real, matching 0x501 replies and unchanged SocketCAN error counters."""

import argparse
import json
import secrets
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import can


def interface_status(channel):
    result = subprocess.run(
        ["ip", "-json", "-details", "-statistics", "link", "show", "dev", channel],
        check=True, capture_output=True, text=True,
    )
    status = json.loads(result.stdout)[0]
    info = status["linkinfo"]
    if info["info_kind"] != "can":
        raise RuntimeError("A physical CAN interface is required")
    data = info["info_data"]
    if "UP" not in status["flags"] or data["state"] != "ERROR-ACTIVE":
        raise RuntimeError(f"Interface must be UP and ERROR-ACTIVE: {data}")
    if data["bittiming"]["bitrate"] != 500000:
        raise RuntimeError("Interface must use 500000 bit/s")
    if {"LOOPBACK", "LISTEN-ONLY"}.intersection(data.get("ctrlmode", [])):
        raise RuntimeError("Interface must use normal CAN mode")
    return status


def error_counters(status):
    counters = dict(status["linkinfo"].get("info_xstats", {}))
    for direction in ("rx", "tx"):
        for name in ("errors", "dropped", "over_errors", "missed_errors", "carrier_errors"):
            counters[f"{direction}_{name}"] = status.get("stats64", {}).get(direction, {}).get(name, 0)
    return counters


def run_test(channel, count, timeout, report):
    before = interface_status(channel)
    report["before"] = before
    print(json.dumps({"before": before}), flush=True)
    with can.Bus(interface="socketcan", channel=channel, receive_own_messages=False,
                 local_loopback=False, fd=False) as bus:
        for sequence in range(count):
            payload = sequence.to_bytes(4, "big") + secrets.token_bytes(4)
            sent_at = time.time()
            bus.send(can.Message(arbitration_id=0x500, is_extended_id=False,
                                 data=payload, check=True), timeout=timeout)
            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError(f"Request {sequence + 1}: no matching MCU reply")
                reply = bus.recv(remaining)
                if reply is None:
                    raise RuntimeError(f"Request {sequence + 1}: timeout waiting for 0x501")
                if reply.is_error_frame:
                    raise RuntimeError(f"CAN error frame: {reply}")
                if not reply.is_rx or reply.timestamp < sent_at:
                    continue
                if reply.arbitration_id != 0x501 or reply.is_extended_id:
                    continue
                if reply.is_remote_frame or reply.is_fd or reply.dlc != 8 or reply.data != payload:
                    raise RuntimeError(f"Request {sequence + 1}: incorrect reply {reply}")
                report["exchanges"].append({"sequence": sequence + 1, "payload": payload.hex(),
                                            "reply_id": "0x501", "timestamp": reply.timestamp})
                print(f"{sequence + 1:02d}/{count}: 500#{payload.hex()} -> 501#{reply.data.hex()}", flush=True)
                break
            time.sleep(0.02)
        # Include any delayed error notifications in the observation window.
        deadline = time.monotonic() + 0.1
        while time.monotonic() < deadline:
            message = bus.recv(max(0, deadline - time.monotonic()))
            if message is not None and message.is_error_frame:
                raise RuntimeError(f"CAN error frame: {message}")
    after = interface_status(channel)
    report["after"] = after
    print(json.dumps({"after": after}), flush=True)
    if error_counters(before) != error_counters(after):
        raise RuntimeError(f"CAN error counters changed: {error_counters(before)} -> {error_counters(after)}")
    report["result"] = "PASS"
    print(f"PASS: {count} consecutive matching MCU replies at 500 kbps; no new CAN errors.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", default="can0")
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--timeout", type=float, default=1.0)
    args = parser.parse_args()
    if args.count < 20 or args.timeout <= 0:
        parser.error("--count must be at least 20 and --timeout positive")
    report = {"started_utc": datetime.now(timezone.utc).isoformat(), "channel": args.channel,
              "exchanges": [], "result": "FAIL"}
    try:
        run_test(args.channel, args.count, args.timeout, report)
    except (RuntimeError, OSError, subprocess.SubprocessError, can.CanError) as error:
        report["error"] = str(error)
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    finally:
        # Capture the post-failure interface state without masking the failure.
        result = subprocess.run(["ip", "-details", "-statistics", "link", "show", "dev", args.channel],
                                capture_output=True, text=True)
        report["final_interface_text"] = result.stdout + result.stderr
        print(report["final_interface_text"], flush=True)
        logs = Path.cwd() / "logs"
        logs.mkdir(exist_ok=True)
        path = logs / ("can-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".json")
        path.write_text(json.dumps(report, indent=2) + "\n")
        print(f"Report: {path}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
