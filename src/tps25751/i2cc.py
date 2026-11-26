"""A target on the TPS25751's I2C controller bus (I2Cc), reached through the 4CC tasks I2Cr and I2Cw.

The PD controller owns its I2Cc bus, typically shared with a battery charger and its EEPROM. A
host on the target port (I2Ct) can run single transactions there (TRM SLVUCR8B, 4.6.3, 4.6.4).
:class:`I2CcDevice` offers them as ``read(reg, n)`` / ``write(reg, data)`` with a ``queued_writes``
attribute, the device interface of the ``bq2579x`` charger driver.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .device import TPS25751

I2CR_MAX = 10  # data bytes per I2Cr: the TRM allows 64, the controller returns only 10
I2CW_MAX = 11  # payload bytes per I2Cw (input bytes 4-14)


class I2CcDevice:
    """A target at ``address`` on the I2Cc bus of ``tps``.

    Longer transfers are split into chunks of 10 (read) and 11 (write) bytes. The controller only
    queues writes behind its own transactions (``queued_writes``), so read written values back.
    """

    queued_writes = True

    def __init__(self, tps: TPS25751, address: int):
        self.tps = tps
        self.address = address

    def __repr__(self) -> str:
        return f"I2CcDevice({self.tps!r}, address=0x{self.address:02X})"

    def read(self, reg: int, length: int) -> bytes:
        out = bytearray()
        while len(out) < length:
            n = min(I2CR_MAX, length - len(out))
            out += self.tps.i2c_read(self.address, reg + len(out), n)
        return bytes(out)

    def write(self, reg: int, data: bytes) -> None:
        for i in range(0, len(data), I2CW_MAX):
            self.tps.i2c_write(self.address, reg + i, data[i : i + I2CW_MAX])

    def close(self) -> None:
        self.tps.close()
