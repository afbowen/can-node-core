#! /usr/bin/env python3

"""Minimal block-based firmware sender over Classical CAN (SocketCAN)."""
import argparse
from dataclasses import dataclass
from enum import Enum, auto
import math
import struct
import sys
import time
import zlib
from pathlib import Path
import can

from can_fw_update_protocol import (
    CMD_ID_BASE, DATA_ID_BASE, STATUS_ID_BASE, Command, ResultCode,
    BLOCK_SIZE, CONFIRMATION_TIMEOUT_MS,
)


class _Progress:
    def __init__(self, total, status):
        self.total = total
        self.status = status
        self.last_refresh = status.started
        self.width = 0
        self.phase = "Uploading"
        self.refresh(force=True)

    def refresh(self, force=False):
        now = time.monotonic()
        if not force and now - self.last_refresh < 0.1:
            return
        self.last_refresh = now

        # Console output for user
        elapsed = now - self.status.started
        fraction = self.status.completed / self.total if self.total else 0
        filled = int(24 * fraction)
        bar = "#" * filled + "-" * (24 - filled)
        eta = "--"

        if self.status.state == SessionState.TRANSFERRING and self.status.completed:
            eta = f"{elapsed * (self.total - self.status.completed) / self.status.completed:.1f}s"
        line = (
            f"{self.phase} [{bar}] {fraction:6.1%} "
            f"{self.status.completed}/{self.total} bytes | "
            f"{elapsed:.1f}s elapsed | ETA {eta}"
        )
        if self.status.state == SessionState.VERIFYING:
            remaining = self.status.verification_duration - (now - self.status.verification_started)
            line = (
                f"{self.phase} | {max(0, remaining):.1f}s remaining before confirmation | "
                f"{elapsed:.1f}s elapsed"
            )
        print("\r" + line.ljust(self.width), end="", flush=True, file=sys.stderr)
        self.width = len(line)

    def advance(self, completed):
        self.status.completed = completed
        self.refresh(force=True)

    def message(self, message):
        print("\r" + " " * self.width + "\r" + message, file=sys.stderr)
        self.width = 0
        self.refresh(force=True)

    def finish(self, phase):
        self.phase = phase
        self.refresh(force=True)
        print(file=sys.stderr, flush=True)


class SessionState(Enum):
    IDLE             = auto()
    TRANSFERRING     = auto()
    WAITING_FOR_BOOT = auto()
    VERIFYING        = auto()
    CONFIRMING       = auto()
    COMPLETE         = auto()
    FAILED           = auto()


@dataclass
class SessionStatus:
    state: SessionState = SessionState.IDLE  # Current update operation.
    started              : float = 0.0       # Monotonic start time for the full session.
    completed            : int   = 0         # Firmware bytes acknowledged by the target.
    transfer_duration    : float = 0.0       # Seconds spent transferring firmware blocks.
    verification_duration: float = 0.0       # Requested post-boot observation period.
    verification_started : float = 0.0       # Start of the post-boot observation period.
    previous_boot_id: int | None = None      # Original image's boot identity.
    boot_id         : int | None = None      # Pending image's boot identity.
    last_uptime          : int   = 0         # Last observed uptime, in seconds.
    confirmation_deadline: float = 0.0       # Conservative local deadline to confirm.


@dataclass(frozen=True)
class BootStatus:
    pending: bool
    boot_id: int
    uptime: int  # Seconds since target boot, saturated at 65535.


class FlashSession:
    """One update, with transport operations kept separate from state transitions."""

    def __init__(self, bus, node, image, tries=5, verify_reflash=False, verify_seconds=None):
        if not 1 <= node <= 31 or not image or tries < 1:
            raise ValueError("Expected node 1..31, a nonempty image, and at least one attempt")
        if verify_seconds is not None and (
                not math.isfinite(verify_seconds) or verify_seconds < 0 or
                verify_seconds >= CONFIRMATION_TIMEOUT_MS / 1000 - 3):
            raise ValueError("Verification duration must be finite, nonnegative, and less than 117 seconds")
        if verify_reflash and verify_seconds is not None:
            raise ValueError("Choose either verify_reflash or verify_seconds")

        self.bus            = bus
        self.image          = image
        self.tries          = tries
        self.verify_reflash = verify_reflash
        self.verify_seconds = verify_seconds

        self.cmd_id   = CMD_ID_BASE    + node
        self.data_id  = DATA_ID_BASE   + node
        self.reply_id = STATUS_ID_BASE + node

        self.status = SessionStatus(started=time.monotonic())
        self.progress = _Progress(len(image), self.status)

    def run(self):
        transitions = {
            SessionState.IDLE:             (self.prepare,       SessionState.TRANSFERRING),
            SessionState.TRANSFERRING:     (self.transfer,      SessionState.WAITING_FOR_BOOT),
            SessionState.WAITING_FOR_BOOT: (self.wait_for_boot, SessionState.VERIFYING),
            SessionState.VERIFYING:        (self.verify,        SessionState.CONFIRMING),
            SessionState.CONFIRMING:       (self.confirm,       SessionState.COMPLETE),
        }

        try:
            while self.status.state != SessionState.COMPLETE:
                curr_state = self.status.state
                if curr_state not in transitions:
                    raise RuntimeError(f"Unexpected session state: {curr_state}")

                action, next_state = transitions[curr_state]
                action()
                self.status.state = next_state

            self.progress.finish("Complete")
            print("Success; updated firmware is reachable over CAN and confirmed")

        except (Exception, KeyboardInterrupt) as exc:
            # After reboot, leave the new image pending so its deadline rolls it back.
            if self.status.state == SessionState.TRANSFERRING and not isinstance(exc, can.CanError):
                try:
                    self.send(self.cmd_id, bytes([Command.ABORT]))
                except can.CanError:
                    pass

            self.status.state = SessionState.FAILED
            self.progress.finish("Cancelled" if isinstance(exc, KeyboardInterrupt) else "Failed")
            raise

    def set_phase(self, phase):
        self.progress.phase = phase
        self.progress.refresh(force=True)

    def send(self, arbitration_id, data):
        self.bus.send(can.Message(arbitration_id=arbitration_id, is_extended_id=False, data=data), timeout=2)

    def wait_for(self, cmd, timeout=3):
        deadline = time.monotonic() + timeout
        length = 8 if cmd == Command.PING else 6
        while time.monotonic() < deadline:
            self.progress.refresh()
            msg = self.bus.recv(timeout=min(0.1, max(0, deadline - time.monotonic())))
            if not msg or msg.is_extended_id or msg.is_remote_frame or msg.is_error_frame or msg.is_fd:
                continue
            if msg.arbitration_id == self.reply_id and len(msg.data) == length and msg.data[0] == cmd:
                return bytes(msg.data)
        raise TimeoutError(f"No reply to {cmd.name}")

    def response(self, cmd, timeout=3):
        data = self.wait_for(cmd, timeout)
        return data[1], struct.unpack_from('<I', data, 2)[0]

    def ping(self, timeout=1):
        self.send(self.cmd_id, bytes([Command.PING]))
        data = self.wait_for(Command.PING, timeout)
        _, pending, boot_id, uptime = struct.unpack('<BBIH', data)
        if pending not in (0, 1):
            raise RuntimeError("Malformed PING pending flag")
        return BootStatus(bool(pending), boot_id, uptime)

    def prepare(self):
        self.set_phase("Checking target")
        # Discard old status frames before identifying the currently running image.
        while self.bus.recv(timeout=0) is not None:
            pass
        boot = None
        for _ in range(self.tries):
            try:
                boot = self.ping()
                break
            except TimeoutError:
                continue
        if boot is None:
            raise RuntimeError("Target did not answer PING; install firmware with CAN confirmation support first")
        if boot.pending:
            raise RuntimeError("Target is still pending validation; wait for rollback before retrying")
        self.status.previous_boot_id = boot.boot_id

    def transfer(self):
        self.set_phase("Uploading")
        started = time.monotonic()
        self.send(self.cmd_id, struct.pack('<BI', Command.BEGIN, len(self.image)))
        err, offset = self.response(Command.BEGIN, 10)
        if err != ResultCode.OK or offset != 0:
            raise RuntimeError(f"BEGIN failed: error={err} offset={offset}")

        for offset in range(0, len(self.image), BLOCK_SIZE):
            chunk = self.image[offset:offset + BLOCK_SIZE]
            self.transfer_block(offset, chunk)
            self.progress.advance(offset + len(chunk))
        self.status.transfer_duration = time.monotonic() - started
        self.status.verification_duration = (
            1.5 * self.status.transfer_duration if self.verify_reflash else self.verify_seconds or 0.0
        )
        if self.status.verification_duration >= CONFIRMATION_TIMEOUT_MS / 1000 - 3:
            raise RuntimeError("Measured transfer requires more verification time than the confirmation window allows")
        self.set_phase("Finalizing...")
        self.send(self.cmd_id, struct.pack('<BI', Command.END, zlib.crc32(self.image)))
        try:
            err, current = self.response(Command.END, 15)
        except TimeoutError:
            # A lost END ACK can accompany a successful reboot. Only the pending
            # image's PING/CONFIRM exchange can establish success from here.
            self.progress.message("END acknowledgment lost; checking for the new boot")
            return
        if err != ResultCode.OK or current != len(self.image):
            raise RuntimeError(f"END failed: error={err}, offset={current}")

    def transfer_block(self, offset, chunk):
        for attempt in range(1, self.tries + 1):
            self.send(self.cmd_id, struct.pack('<BIH', Command.BLOCK, offset, len(chunk)))
            try:
                err, current = self.response(Command.BLOCK)
                if err == ResultCode.BAD_STATE and offset > 0 and current == 0:
                    raise RuntimeError("Target rebooted; restart update from byte 0")
                if err == ResultCode.BAD_OFFSET and current == offset + len(chunk):
                    return  # The target committed this block but its DATA ACK was lost.
                if err != ResultCode.OK or current != offset:
                    raise RuntimeError(f"BLOCK rejected: error={err}, offset={current}")
                for seq, start in enumerate(range(0, len(chunk), 7)):
                    self.send(self.data_id, bytes([seq]) + chunk[start:start + 7])
                    time.sleep(0.00002)  # Preserve the existing 20 us frame pacing.
                # Retry within the target's 30-second inactivity timeout.
                err, current = self.response(Command.DATA)
                if err == ResultCode.OK and current == offset + len(chunk):
                    return
                self.progress.message(f"Block {offset} failed (error={err}, offset={current})")
            except TimeoutError:
                self.progress.message(f"Block {offset}: retry {attempt}/{self.tries}")
        raise RuntimeError(f"Block {offset} failed after {self.tries} attempts")

    def wait_for_boot(self):
        self.set_phase("Waiting for boot")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                boot = self.ping(timeout=0.5)
            except TimeoutError:
                continue
            if boot.boot_id == self.status.previous_boot_id:
                time.sleep(0.1)
                continue
            if not boot.pending:
                raise RuntimeError("New boot is not pending validation; rollback or automatic confirmation occurred")
            self.status.boot_id = boot.boot_id
            self.status.last_uptime = boot.uptime
            # Reserve time for seconds rounding and confirmation retransmissions.
            self.status.confirmation_deadline = time.monotonic() + CONFIRMATION_TIMEOUT_MS / 1000 - boot.uptime - 3
            if time.monotonic() + self.status.verification_duration >= self.status.confirmation_deadline:
                raise RuntimeError("Verification duration exceeds the remaining 120-second confirmation window")
            return
        raise TimeoutError("Updated firmware did not become reachable over CAN")

    def verify(self):
        self.status.verification_started = time.monotonic()
        # The PING in wait_for_boot is sufficient for the default zero-duration check.
        if not self.status.verification_duration:
            self.progress.message(
                "Transfer complete. New firmware answered over CAN; "
                "confirming without an observation delay.")
            return
        self.set_phase("Checking new firmware over CAN")
        self.progress.message(
            "Transfer complete. Checking new firmware over CAN for "
            f"{self.status.verification_duration:g}s before confirmation.")
        deadline = self.status.verification_started + self.status.verification_duration
        while time.monotonic() < deadline:
            self.check_confirmation_budget()
            boot = self.ping()
            if boot.boot_id != self.status.boot_id or boot.uptime < self.status.last_uptime:
                raise RuntimeError("Target rebooted during verification; leaving firmware unconfirmed")
            if not boot.pending:
                raise RuntimeError("Firmware left pending state before client confirmation")
            self.status.last_uptime = boot.uptime
            time.sleep(min(0.5, max(0, deadline - time.monotonic())))
        if self.status.verification_duration:
            # Check once more at the end of the observation period.
            self.check_confirmation_budget()
            boot = self.ping()
            if boot.boot_id != self.status.boot_id or boot.uptime < self.status.last_uptime or not boot.pending:
                raise RuntimeError("Target changed boot/state at the end of verification")

    def check_confirmation_budget(self):
        if time.monotonic() >= self.status.confirmation_deadline:
            raise TimeoutError("Confirmation window exhausted; leaving firmware pending for rollback")

    def confirm(self):
        self.set_phase("Confirming")
        for _ in range(self.tries):
            self.check_confirmation_budget()
            self.send(self.cmd_id, struct.pack('<BI', Command.CONFIRM, self.status.boot_id))
            try:
                err, boot_id = self.response(Command.CONFIRM, 1)
            except TimeoutError:
                continue
            if boot_id != self.status.boot_id:
                raise RuntimeError("Confirmation came from a different boot")
            if err != ResultCode.OK:
                raise RuntimeError(f"CONFIRM failed: error={err}")
            return
        raise TimeoutError("Firmware confirmation was not acknowledged; final status is unknown")


def flash(bus, node: int, image: bytes, tries: int = 5,
          verify_reflash: bool = False, verify_seconds: float | None = None) -> None:
    FlashSession(bus, node, image, tries, verify_reflash, verify_seconds).run()


def main():
    p = argparse.ArgumentParser(description="ESP32-C3 firmware update over CAN")
    p.add_argument("firmware", type=Path, help="Compiled Arduino .ino.bin")
    p.add_argument("--channel", default="can0", help="Linux SocketCAN interface")
    p.add_argument("--node", type=int, default=1, help="Node ID 1..31")
    verification = p.add_mutually_exclusive_group()
    verification.add_argument("--verify-reflash", action="store_true",
                              help="PING for 1.5 times the measured transfer duration before confirming")
    verification.add_argument("--verify-seconds", type=float, metavar="N",
                              help="PING for N seconds before confirming; 0 skips the observation delay (default: one PING)")
    args = p.parse_args()
    if args.verify_seconds is not None and (
            not math.isfinite(args.verify_seconds) or args.verify_seconds < 0 or
            args.verify_seconds >= CONFIRMATION_TIMEOUT_MS / 1000 - 3):
        p.error("--verify-seconds must be finite, nonnegative, and less than 117")
    if not 1 <= args.node <= 31:
        p.error("--node must be in 1..31")
    image = args.firmware.read_bytes()
    if not image:
        p.error("Firmware file is empty")
    with can.Bus(interface="socketcan", channel=args.channel) as bus:
        flash(bus, args.node, image, verify_reflash=args.verify_reflash, verify_seconds=args.verify_seconds)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Update cancelled", file=sys.stderr)
        sys.exit(130)
    except can.CanError as exc:
        print(f"CAN communication failed: {exc}", file=sys.stderr)
        sys.exit(1)
    except (TimeoutError, RuntimeError) as exc:
        print(f"Update failed: {exc}", file=sys.stderr)
        sys.exit(1)
