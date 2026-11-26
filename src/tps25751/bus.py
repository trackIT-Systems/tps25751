"""The TPS25751 host interface on a Linux I2C bus: TI's block protocol and the 4CC command interface.

Registers use TI's block protocol: register number, a byte count, then the data, for writes and
reads alike (TPS25751 Technical Reference Manual, SLVUCR8B, section 1.2). A 4CC task is started by
writing its input to DATA1 (0x09) and its four ASCII characters to CMD1 (0x08); CMD1 reads 0 when
the task is done and ``!CMD`` when it is unknown.
"""

from __future__ import annotations

import time

REG_MODE = 0x03
REG_CMD1 = 0x08
REG_DATA1 = 0x09

DATA1_SIZE = 64

TASK_RESULTS = {
    0x0: "success",
    0x1: "timed out or aborted",
    0x3: "rejected",
    0x4: "rejected, Rx buffer locked",
}


class BusError(OSError):
    """A transfer to the PD controller failed."""


class TaskError(BusError):
    """A 4CC task failed: unknown to the controller, timed out, or returned a non-zero result."""

    def __init__(self, task: str, message: str, result: int | None = None):
        super().__init__(f"4CC task '{task}': {message}")
        self.task = task
        self.result = result


class HostInterface:
    """The I2C target port (I2Ct) of a TPS25751 (default address 0x20).

    ``bus`` is the bus number, a device path, or an open ``smbus2.SMBus``.
    """

    def __init__(self, bus: int | str | object, address: int = 0x20, timeout: float = 1.0):
        from smbus2 import SMBus

        self._owned = not hasattr(bus, "i2c_rdwr")
        self._bus = SMBus(bus) if self._owned else bus
        self.address = address
        self.timeout = timeout

    def __repr__(self) -> str:
        return f"{type(self).__name__}(address=0x{self.address:02X})"

    def block_read(self, reg: int, length: int) -> bytes:
        """Up to ``length`` bytes of register ``reg``; fewer if the register is shorter."""
        from smbus2 import i2c_msg

        wr = i2c_msg.write(self.address, [reg])
        rd = i2c_msg.read(self.address, length + 1)
        try:
            self._bus.i2c_rdwr(wr, rd)
        except OSError as e:
            raise BusError(e.errno, f"TPS25751 read 0x{reg:02X}: {e.strerror}") from e
        data = bytes(rd)
        return data[1 : 1 + min(data[0], length)]  # the first byte is the register's byte count

    def block_write(self, reg: int, data: bytes) -> None:
        from smbus2 import i2c_msg

        msg = i2c_msg.write(self.address, [reg, len(data), *data])
        try:
            self._bus.i2c_rdwr(msg)
        except OSError as e:
            raise BusError(e.errno, f"TPS25751 write 0x{reg:02X}: {e.strerror}") from e

    def raw_write(self, address: int, data: bytes) -> None:
        """A plain I2C write of ``data`` to ``address`` on the same bus (patch burst data)."""
        from smbus2 import i2c_msg

        try:
            self._bus.i2c_rdwr(i2c_msg.write(address, data))
        except OSError as e:
            raise BusError(e.errno, f"write {len(data)} bytes to 0x{address:02X}: {e.strerror}") from e

    def mode(self) -> str:
        """The operating mode: ``APP `` (configured and running), ``BOOT`` or ``PTCH``."""
        return self.block_read(REG_MODE, 4).decode("ascii", errors="replace")

    def run_4cc(self, task: str, data: bytes = b"", out_len: int = 1, timeout: float | None = None) -> bytes:
        """Run a 4CC task and return the first ``out_len`` bytes of DATA1."""
        if len(task) != 4:
            raise ValueError(f"a 4CC task has 4 characters, not {task!r}")
        if len(data) > DATA1_SIZE:
            raise ValueError(f"DATA1 takes at most {DATA1_SIZE} bytes, not {len(data)}")
        if data:
            self.block_write(REG_DATA1, data)
        self.block_write(REG_CMD1, task.encode("ascii"))
        timeout = self.timeout if timeout is None else timeout
        deadline = time.monotonic() + timeout
        while True:
            cmd = self.block_read(REG_CMD1, 4)
            if cmd in (b"", b"\0\0\0\0"):
                break
            if cmd == b"!CMD":
                raise TaskError(task, "not recognised by the controller")
            if time.monotonic() > deadline:
                raise TaskError(task, f"not completed within {timeout} s")
            time.sleep(0.002)
        return self.block_read(REG_DATA1, out_len).ljust(out_len, b"\0")

    def task(self, task: str, data: bytes = b"", out_len: int = 1, timeout: float | None = None) -> bytes:
        """Run a 4CC task with the standard return code in byte 0; return the bytes after it."""
        out = self.run_4cc(task, data, out_len, timeout)
        result = out[0] & 0x0F
        if result:
            raise TaskError(task, TASK_RESULTS.get(result, f"result 0x{result:X}"), result)
        return out[1:]

    def close(self) -> None:
        if self._owned:
            self._bus.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()
