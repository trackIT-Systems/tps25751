"""Loading a patch bundle (firmware patch and application configuration) over I2Ct.

Without a valid configuration in its EEPROM, the TPS25751 stops in 'PTCH' mode and waits for a host
to push the bundle (TRM SLVUCR8B, section 5.2 and tasks 4.5.1-4.5.4; TI application note SLVAFV8):

1. wait for INT_EVENT1.ReadyForPatch and MODE = 'PTCH';
2. 'PBMs' with the bundle size, a free I2C address for the burst data and a timeout;
3. write the bundle as plain I2C writes to that address (in any number of transactions);
4. 'PBMc': the controller checks the CRC, applies the bundle and enters 'APP ' mode.

The bundle is the binary that TI's application customization tool exports for loading over I2C.
'PBMe' aborts a started download.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from .bus import BusError
from .device import APP, TPS25751
from .flags import Event

BURST_ADDRESS = 0x35  # any address that no other target on the bus uses
BURST_TIMEOUT = 0x32  # PBMs timeout in 100 ms units; TI recommends 5 s
CHUNK = 256  # bytes per burst write transaction

PATCH_START_STATUS = {
    0x04: "invalid bundle size",
    0x05: "invalid target address",
    0x06: "invalid timeout value",
}

DEVICE_PATCH_STATUS = {
    0x00: "success",
    0x20: "not ready",
    0x40: "not a patch",
    0x41: "patch header checksum mismatch",
    0x42: "patch not compatible with this ROM",
    0x43: "patch code checksum mismatch",
    0x44: "null patch received",
    0x45: "error patch received",
}

APP_CONFIG_FAIL = {
    0x00: "none",
    0x01: "wrong header version",
    0x02: "too much data",
    0x03: "CRC check failed",
}


class PatchError(OSError):
    """The patch bundle was not accepted."""


@dataclass(frozen=True)
class PatchResult:
    """The output of 'PBMc' (TRM table 4-16)."""

    return_code: int  # rpReturnIndicator (7:4), acReturnIndicator (3:0): 0 ok, 2 info, 4 warning, 8 error
    device_patch_status: int
    app_config_status: int  # 0x00 success, 0x40 warning, 0x80 failure
    patch_bundle_good: bool
    rom_patch_state: int
    bundle_signature: int
    patch_header_crc: int
    patch_body_crc: int
    bundle_flags: int
    bundle_total_size: int
    rom_version_expected: int
    config_bundle_good: bool
    app_config_state: int
    app_config_fail: int
    header_version: int
    indicated_data_size: int
    transferred_crc: int
    calculated_crc: int

    @classmethod
    def decode(cls, data: bytes) -> PatchResult:
        w = int.from_bytes(data[:40].ljust(40, b"\0"), "little")

        def f(msb: int, lsb: int) -> int:
            return w >> lsb & ((1 << (msb - lsb + 1)) - 1)

        return cls(
            return_code=f(7, 0),
            device_patch_status=f(23, 16),
            app_config_status=f(31, 24),
            patch_bundle_good=bool(f(39, 32)),
            rom_patch_state=f(47, 40),
            bundle_signature=f(63, 48),
            patch_header_crc=f(95, 64),
            patch_body_crc=f(127, 96),
            bundle_flags=f(143, 128),
            bundle_total_size=f(159, 144),
            rom_version_expected=f(191, 160),
            config_bundle_good=bool(f(199, 192)),
            app_config_state=f(207, 200),
            app_config_fail=f(215, 208),
            header_version=f(223, 216),
            indicated_data_size=f(239, 224),
            transferred_crc=f(287, 256),
            calculated_crc=f(319, 288),
        )

    @property
    def ok(self) -> bool:
        return not self.return_code & 0x88 and self.app_config_status < 0x80

    def describe(self) -> str:
        return (f"device patch: {DEVICE_PATCH_STATUS.get(self.device_patch_status, hex(self.device_patch_status))}, "
                f"app config: {APP_CONFIG_FAIL.get(self.app_config_fail, hex(self.app_config_fail))}, "
                f"CRC 0x{self.transferred_crc:08X}/0x{self.calculated_crc:08X}")


def wait_ready_for_patch(tps: TPS25751, timeout: float = 5.0) -> None:
    """Wait for INT_EVENT1.ReadyForPatch and MODE 'PTCH'."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            if Event.READY_FOR_PATCH in tps.events and tps.mode() == "PTCH":
                return
        except BusError:
            pass
        if time.monotonic() > deadline:
            raise PatchError(f"not ready for a patch within {timeout} s (mode {tps.mode()!r})")
        time.sleep(0.01)


def go_to_patch_mode(tps: TPS25751) -> None:
    """Return to 'PTCH' mode ('GO2P'); only for the NegotiateHighVoltage dead-battery configuration."""
    tps.task("GO2P")


def abort_patch(tps: TPS25751) -> None:
    """End a started patch download ('PBMe'); the controller stays in 'PTCH' mode."""
    tps.task("PBMe")


def load_patch(
    tps: TPS25751,
    bundle: bytes,
    burst_address: int = BURST_ADDRESS,
    chunk: int = CHUNK,
    timeout: float = 5.0,
    progress: Callable[[int, int], None] | None = None,
) -> PatchResult:
    """Push ``bundle`` to a controller waiting in 'PTCH' mode and wait for 'APP ' mode."""
    if not bundle:
        raise ValueError("empty patch bundle")
    if not 0x08 <= burst_address <= 0x77 or burst_address == tps.address:
        raise ValueError(f"burst address 0x{burst_address:02X} must be a free 7-bit address")
    mode = tps.mode()
    if mode == APP:
        raise PatchError("the controller already runs a configuration ('APP '); reset it to load a patch")
    wait_ready_for_patch(tps, timeout)

    status = tps.run_4cc("PBMs", len(bundle).to_bytes(4, "little") + bytes([burst_address, BURST_TIMEOUT]))[0]
    if status:
        raise PatchError(f"'PBMs': {PATCH_START_STATUS.get(status, f'status 0x{status:02X}')}")
    try:
        for offset in range(0, len(bundle), chunk):
            tps.raw_write(burst_address, bundle[offset : offset + chunk])
            if progress:
                progress(min(offset + chunk, len(bundle)), len(bundle))
        time.sleep(0.001)
        result = PatchResult.decode(tps.run_4cc("PBMc", out_len=40, timeout=timeout))
    except BaseException:
        try:
            abort_patch(tps)
        except OSError:
            pass
        raise
    if not result.ok:
        raise PatchError(f"'PBMc' failed: {result.describe()}")

    deadline = time.monotonic() + timeout
    while True:
        try:
            if tps.mode() == APP:
                break
        except BusError:
            pass
        if time.monotonic() > deadline:
            raise PatchError(f"no 'APP ' mode within {timeout} s after 'PBMc' ({result.describe()})")
        time.sleep(0.01)
    return result
