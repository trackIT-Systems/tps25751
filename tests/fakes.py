"""Simulated hardware: a TPS25751 host interface with its I2Cc targets, on an smbus2-like bus."""

from __future__ import annotations

import ctypes

from tps25751.device import LIMITED_REGISTERS, REGISTERS

# Reset values from the TRM (little-endian integers of the whole register).
RESET = {
    0x14: 0x08,
    0x27: 0x28101,
    0x28: 0x1220002,
    0x29: 0x00015052,
    0x32: 0x2C2601912C000001,
    0x33: 0x0002D12C3601912C04,
    0x37: 0x21919041145076,
    0x42: 0x00080010,
    0x5C: 0xCCF,
    0x70: 0x03,
    0x78: 0x8000000080000000,
    0x7B: 0xFFFF0200,
}


class FakeTarget:
    """A target with 8-bit register pointer and auto-increment (a charger)."""

    def __init__(self, size: int = 0x49):
        self.regs = bytearray(size)
        self.writes: list[tuple[int, bytes]] = []

    def read(self, reg: int, length: int) -> bytes:
        if reg + length > len(self.regs):
            raise OSError(121, "Remote I/O error")
        return bytes(self.regs[reg : reg + length])

    def write(self, reg: int, data: bytes) -> None:
        self.writes.append((reg, bytes(data)))
        self.regs[reg : reg + len(data)] = data


class FakeTPS:
    """The TPS25751 host interface: registers, CMD1/DATA1 and the 4CC tasks."""

    def __init__(self, mode: bytes = b"APP ", i2cc: dict[int, FakeTarget] | None = None):
        self.regs = {reg: RESET.get(reg, 0).to_bytes(r.size, "little") for reg, r in REGISTERS.items()}
        self.regs[0x03] = mode
        self.regs[0x0F] = bytes([0x05, 0x02, 0x01, 0x00])  # 0001.02.05
        self.i2cc = i2cc if i2cc is not None else {}
        self.eeprom = bytearray(b"\xff" * 0x9000)
        self.eeprom_busy = 0  # FLwd answers busy this many times
        self.flash_address = 0
        self.result = 0  # standard return code for tasks
        self.pending_polls = 0  # CMD1 reads that still show the task as running
        self.burst_address = None
        self.burst = bytearray()
        self.bundle_size = 0
        self.patch_ok = True
        self.reboot_naks = 0  # reads that fail after a reset
        self.log: list[str] = []
        self.short = {}  # reg -> byte count reported instead of the full size

    @property
    def limited(self) -> bool:
        return self.regs[0x03] != b"APP "

    def write(self, data: bytes) -> None:
        reg, count, payload = data[0], data[1], data[2:]
        assert count == len(payload), "byte count must match the payload"
        if self.limited and reg not in LIMITED_REGISTERS:
            raise OSError(121, "Remote I/O error")
        if reg == 0x08:
            self._run(payload.decode("ascii"))
        elif reg == 0x09:
            self.regs[0x09] = payload.ljust(64, b"\0")
        elif reg == 0x18:
            clear = int.from_bytes(payload, "little")
            ev = int.from_bytes(self.regs[0x14], "little") & ~clear
            self.regs[0x14] = ev.to_bytes(11, "little")
        else:
            assert len(payload) == len(self.regs[reg]), f"0x{reg:02X} written with {len(payload)} bytes"
            self.regs[reg] = payload

    def read(self, reg: int, length: int) -> bytes:
        if self.reboot_naks:
            self.reboot_naks -= 1
            raise OSError(121, "Remote I/O error")
        if self.limited and reg not in LIMITED_REGISTERS:
            raise OSError(121, "Remote I/O error")
        value = self.regs.get(reg, b"")
        if reg == 0x08 and self.pending_polls:
            self.pending_polls -= 1
            value = b"BUSY"
        value = value[: self.short.get(reg, len(value))]
        body = (bytes([len(value)]) + value).ljust(length, b"\0")
        return body[:length]

    def set_event(self, *events) -> None:
        ev = int.from_bytes(self.regs[0x14], "little")
        for e in events:
            ev |= int(e)
        self.regs[0x14] = ev.to_bytes(11, "little")

    def _done(self, out: bytes) -> None:
        self.regs[0x09] = out.ljust(64, b"\0")
        self.regs[0x08] = b"\0\0\0\0"

    def _run(self, task: str) -> None:
        self.log.append(task)
        data = self.regs[0x09]
        if task == "I2Cr":
            target, reg, n = data[0], data[1], data[2]
            if target not in self.i2cc:
                return self._done(bytes([1]))
            # like the hardware: only the first 10 bytes are data, the rest reads as zeros
            data = self.i2cc[target].read(reg, min(n, 10)).ljust(n, b"\0")
            self._done(bytes([self.result]) + (data if not self.result else b""))
        elif task == "I2Cw":
            target, n, reg = data[0], data[1], data[2]  # n counts the register offset
            if not self.result and n > 1:
                self.i2cc[target].write(reg, data[3 : 2 + n])
            self._done(bytes([self.result]))
        elif task in ("Gaid", "GAID"):
            self.reboot_naks = 2
            for reg in (0x27, 0x28, 0x29, 0x37):
                self.regs[reg] = RESET[reg].to_bytes(REGISTERS[reg].size, "little")
            self._done(b"")
        elif task in ("SRDY", "SRYR", "DBfg", "ANeg", "GSkC", "SWSk", "SWSr", "SWDF", "SWUF", "SSrC",
                      "GPsh", "GPsl", "PBMe", "GO2P"):
            self._done(bytes([self.result]))
        elif task == "GSrC":
            pdos = [0x0801912C, 0x0802D12C, 0x0804B12C]  # 5 V, 9 V, 15 V at 3 A
            word = len(pdos) | sum(p << (8 + 32 * i) for i, p in enumerate(pdos))
            self.regs[0x30] = word.to_bytes(53, "little")
            self._done(bytes([self.result]))
        elif task == "GPPI":
            self.message = bytes(range(1, 71))  # 70-byte extended message
            self._done(bytes([self.result]))
        elif task == "MBRd":
            offset = data[0] | data[1] << 8
            size = data[2] & 0x3F
            msg = getattr(self, "message", b"")
            self._done(len(msg).to_bytes(2, "little") + msg[offset : offset + size])
        elif task == "PBMs":
            if self.regs[0x03] == b"APP ":
                return self._done(bytes([3]))
            self.bundle_size = int.from_bytes(data[:4], "little")
            self.burst_address = data[4]
            self.burst = bytearray()
            self._done(bytes([0 if data[5] else 6]))
        elif task == "PBMc":
            ok = self.patch_ok and len(self.burst) == self.bundle_size
            out = bytearray(40)
            out[0] = 0x00 if ok else 0x08
            out[3] = 0x00 if ok else 0x80
            out[26] = 0x00 if ok else 0x03  # acFailCode: CRC
            self.burst_address = None
            if ok:
                self.regs[0x03] = b"APP "
                self.set_event(1 << 80)
            self._done(bytes(out))
        elif task == "FLrd":
            addr = int.from_bytes(data[:4], "little")
            self._done(bytes(self.eeprom[addr : addr + 16]))
        elif task == "FLad":
            self.flash_address = int.from_bytes(data[:4], "little")
            self._done(bytes([self.result]))
        elif task == "FLwd":
            if self.eeprom_busy:
                self.eeprom_busy -= 1
                return self._done(bytes([0xFF]))
            chunk = getattr(self, "flwd_len", 32)
            self.eeprom[self.flash_address : self.flash_address + chunk] = data[:chunk]
            self.flash_address += chunk
            self._done(bytes([0]))
        elif task == "FLvy":
            addr = int.from_bytes(data[:4], "little")
            self._done(bytes([0 if self.eeprom[addr : addr + 4] == b"TPSB" else 1]))
        else:
            self.regs[0x08] = b"!CMD"


class FakeSMBus:
    """Enough of smbus2.SMBus for i2c_rdwr; targets are FakeTPS (block protocol) or FakeTarget."""

    def __init__(self, targets: dict[int, object]):
        self.targets = targets
        self.closed = False

    def i2c_rdwr(self, *msgs) -> None:
        pointer = None
        for msg in msgs:
            target = self.targets.get(msg.addr)
            burst_tps = next((t for t in self.targets.values()
                              if isinstance(t, FakeTPS) and t.burst_address == msg.addr), None)
            if burst_tps is not None and not msg.flags & 1:
                burst_tps.burst += bytes(msg)
                continue
            if target is None:
                raise OSError(121, "Remote I/O error")
            if msg.flags & 1:  # read
                data = target.read(pointer, msg.len)
                ctypes.memmove(msg.buf, data, msg.len)
            else:
                buf = bytes(msg)
                if isinstance(target, FakeTPS):
                    if len(buf) == 1:
                        pointer = buf[0]
                    else:
                        target.write(buf)
                else:
                    pointer = buf[0]
                    if len(buf) > 1:
                        target.write(buf[0], buf[1:])

    def close(self) -> None:
        self.closed = True
