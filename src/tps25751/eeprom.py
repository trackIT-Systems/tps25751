"""The configuration EEPROM on the TPS25751's I2Cc bus (7-bit address 0x50, at least 36 KiB).

At boot the controller loads its patch and application configuration from this EEPROM. The host
reaches it only through the PD controller, with the 4CC tasks (TRM SLVUCR8B, 4.5.5-4.5.8):

- 'FLrd': read 16 bytes at a 32-bit address;
- 'FLad': set the start address of the following writes;
- 'FLwd': write up to 64 bytes (TI recommends 32-byte chunks, the EEPROM page size) and advance
  the address; 0xFF means busy;
- 'FLvy': check the patch/configuration header at an address.

The tasks are rejected outside 'APP ' mode; 'FLrd' has no return code, so the mode is checked
first. The image is the EEPROM binary that TI's application customization tool exports; this module
writes it byte for byte and does not interpret its layout.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from .device import APP, TPS25751, ModeError

READ_CHUNK = 16
WRITE_CHUNK = 32
BUSY = 0xFF


class EepromError(OSError):
    """An EEPROM write did not complete or did not read back."""


def _check_mode(tps: TPS25751) -> None:
    mode = tps.mode()
    if mode != APP:
        raise ModeError(f"the EEPROM tasks are not available in mode {mode!r}")


def read_eeprom(tps: TPS25751, address: int, length: int,
                progress: Callable[[int, int], None] | None = None) -> bytes:
    """``length`` bytes from ``address`` ('FLrd')."""
    _check_mode(tps)
    out = bytearray()
    while len(out) < length:
        out += tps.run_4cc("FLrd", (address + len(out)).to_bytes(4, "little"), READ_CHUNK)
        if progress:
            progress(min(len(out), length), length)
    return bytes(out[:length])


def write_eeprom(
    tps: TPS25751,
    image: bytes,
    address: int = 0,
    verify: bool = True,
    chunk: int = WRITE_CHUNK,
    busy_timeout: float = 1.0,
    progress: Callable[[int, int], None] | None = None,
) -> None:
    """Write ``image`` at ``address`` ('FLad', 'FLwd'), then compare it with a read-back."""
    if not 1 <= chunk <= 64:
        raise ValueError(f"FLwd writes 1-64 bytes, not {chunk}")
    _check_mode(tps)
    tps.task("FLad", address.to_bytes(4, "little"))
    for offset in range(0, len(image), chunk):
        data = image[offset : offset + chunk]
        deadline = time.monotonic() + busy_timeout
        while (rc := tps.run_4cc("FLwd", data)[0]) == BUSY:
            if time.monotonic() > deadline:
                raise EepromError(f"EEPROM busy at 0x{address + offset:05X} for {busy_timeout} s")
            time.sleep(0.005)
        if rc:
            raise EepromError(f"'FLwd' at 0x{address + offset:05X}: return code 0x{rc:02X}")
        if progress:
            progress(min(offset + chunk, len(image)), len(image))
    if verify:
        readback = read_eeprom(tps, address, len(image))
        if readback != image:
            first = next(i for i, (a, b) in enumerate(zip(readback, image, strict=True)) if a != b)
            raise EepromError(f"read-back differs at 0x{address + first:05X}: "
                              f"0x{readback[first]:02X} instead of 0x{image[first]:02X}")


def verify_eeprom(tps: TPS25751, address: int = 0) -> bool:
    """Whether the patch/configuration header at ``address`` is valid ('FLvy')."""
    _check_mode(tps)
    return tps.run_4cc("FLvy", address.to_bytes(4, "little"))[0] == 0
