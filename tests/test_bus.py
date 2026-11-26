import pytest

import tps25751

from tps25751 import TPS25751, BusError, I2CcDevice, TaskError
from fakes import FakeSMBus, FakeTarget, FakeTPS


def setup(mode=b"APP "):
    charger = FakeTarget()
    charger.regs[0x48] = 0x19
    sim = FakeTPS(mode, {0x6B: charger})
    return charger, sim, TPS25751(FakeSMBus({0x20: sim}), timeout=0.1)


def test_mode():
    _, _, tps = setup()
    assert tps.mode() == "APP "
    assert repr(tps) == "TPS25751(address=0x20)"


def test_block_read_uses_byte_count():
    _, sim, tps = setup()
    sim.short[0x27] = 14
    assert len(tps.read_register(0x27)) == 14
    assert len(tps.block_read(0x29, 64)) == 4


def test_i2c_read_write():
    charger, sim, tps = setup()
    assert tps.i2c_read(0x6B, 0x48, 1) == bytes([0x19])
    tps.i2c_write(0x6B, 0x0F, bytes([0x00]))
    assert charger.writes == [(0x0F, b"\0")]
    assert sim.log == ["I2Cr", "I2Cw"]


def test_polls_until_done():
    _, sim, tps = setup()
    sim.pending_polls = 3
    assert tps.i2c_read(0x6B, 0x48, 1) == bytes([0x19])


def test_timeout():
    _, sim, tps = setup()
    sim.pending_polls = 10**6
    with pytest.raises(TaskError, match="not completed"):
        tps.i2c_read(0x6B, 0x48, 1)


def test_unknown_task():
    _, _, tps = setup()
    with pytest.raises(TaskError, match="not recognised"):
        tps.run_4cc("XXXX")
    with pytest.raises(ValueError):
        tps.run_4cc("TOOLONG")
    with pytest.raises(ValueError):
        tps.run_4cc("I2Cr", bytes(65))


def test_task_rejected():
    _, sim, tps = setup()
    sim.result = 3
    with pytest.raises(TaskError, match="rejected") as e:
        tps.i2c_read(0x6B, 0x48, 1)
    assert e.value.result == 3


def test_task_nack_on_i2cc():
    _, _, tps = setup()
    with pytest.raises(TaskError, match="timed out"):
        tps.i2c_read(0x50, 0, 1)


def test_length_limits():
    _, _, tps = setup()
    with pytest.raises(ValueError):
        tps.i2c_read(0x6B, 0, 65)
    with pytest.raises(ValueError):
        tps.i2c_write(0x6B, 0, bytes(12))


def test_i2cc_device_chunks():
    charger, sim, tps = setup()
    dev = I2CcDevice(tps, 0x6B)
    assert dev.queued_writes
    assert "0x6B" in repr(dev)
    regs = dev.read(0x00, 0x49)
    assert regs[0x48] == 0x19 and len(regs) == 0x49
    assert sim.log == ["I2Cr", "I2Cr"]  # 64 + 9 bytes
    dev.write(0x28, bytes(range(1, 15)))  # 14 bytes: 11 + 3
    assert charger.writes[-2:] == [(0x28, bytes(range(1, 12))), (0x33, bytes([12, 13, 14]))]


def test_bus_errors():
    tps = TPS25751(FakeSMBus({}))
    with pytest.raises(BusError):
        tps.mode()
    with pytest.raises(BusError):
        tps.block_write(0x09, b"x")
    with pytest.raises(BusError):
        tps.raw_write(0x35, b"x")


def test_owned_bus(monkeypatch):
    import smbus2

    opened = []

    class Owned(FakeSMBus):
        def __init__(self, bus):
            super().__init__({})
            opened.append(bus)

    monkeypatch.setattr(smbus2, "SMBus", Owned)
    with TPS25751(3) as tps:
        assert opened == [3]
    assert tps._bus.closed
    dev = I2CcDevice(TPS25751(4), 0x6B)
    dev.close()
    assert dev.tps._bus.closed


def test_i2cc_rejected_in_patch_mode():
    _, sim, tps = setup(b"PTCH")
    sim.result = 3
    with pytest.raises(ModeError, match="PTCH"):
        tps.i2c_read(0x6B, 0x48, 1)
