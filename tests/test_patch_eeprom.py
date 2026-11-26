import pytest

from tps25751 import (
    TPS25751,
    EepromError,
    ModeError,
    Event,
    PatchError,
    load_patch,
    read_eeprom,
    verify_eeprom,
    write_eeprom,
)
from tps25751.patch import PatchResult, go_to_patch_mode
from fakes import FakeSMBus, FakeTPS


def setup(mode=b"PTCH", ready=True):
    sim = FakeTPS(mode)
    if ready:
        sim.set_event(Event.READY_FOR_PATCH)
    return sim, TPS25751(FakeSMBus({0x20: sim}), timeout=0.2)


def test_load_patch():
    sim, tps = setup()
    bundle = bytes(range(256)) * 3 + b"end"
    seen = []
    result = load_patch(tps, bundle, chunk=100, progress=lambda d, t: seen.append((d, t)))
    assert result.ok
    assert sim.burst == bundle
    assert tps.mode() == "APP "
    assert Event.PATCH_LOADED in tps.read_events()
    assert sim.log == ["PBMs", "PBMc"]
    assert seen[-1] == (len(bundle), len(bundle)) and len(seen) == 8


def test_patch_refused_in_app_mode():
    _, tps = setup(b"APP ")
    with pytest.raises(PatchError, match="already"):
        load_patch(tps, b"x")


def test_patch_not_ready():
    _, tps = setup(ready=False)
    with pytest.raises(PatchError, match="not ready"):
        load_patch(tps, b"x", timeout=0.05)


def test_patch_arguments():
    _, tps = setup()
    with pytest.raises(ValueError):
        load_patch(tps, b"")
    with pytest.raises(ValueError):
        load_patch(tps, b"x", burst_address=0x20)


def test_patch_start_rejected(monkeypatch):
    sim, tps = setup()
    import tps25751.patch as patch

    monkeypatch.setattr(patch, "BURST_TIMEOUT", 0)
    with pytest.raises(PatchError, match="invalid timeout"):
        load_patch(tps, b"abc")


def test_patch_crc_failure():
    sim, tps = setup()
    sim.patch_ok = False
    with pytest.raises(PatchError, match="CRC check failed"):
        load_patch(tps, b"abc")
    assert tps.mode() == "PTCH"


def test_patch_aborts_on_error():
    sim, tps = setup()
    real = tps.raw_write

    def failing(addr, data):
        real(addr, data)
        raise OSError(5, "I/O error")

    tps.raw_write = failing
    with pytest.raises(OSError):
        load_patch(tps, b"abc")
    assert sim.log == ["PBMs", "PBMe"]


def test_patch_result_decode():
    data = bytearray(40)
    data[0] = 0x40  # rp warning
    data[2] = 0x00
    data[4] = 1
    data[24] = 1
    data[25] = 7
    data[32:36] = (0x12345678).to_bytes(4, "little")
    r = PatchResult.decode(bytes(data))
    assert r.ok and r.patch_bundle_good and r.config_bundle_good and r.app_config_state == 7
    assert r.transferred_crc == 0x12345678
    data[0] = 0x08
    assert not PatchResult.decode(bytes(data)).ok


def test_go_to_patch_mode():
    sim, tps = setup(b"APP ")
    go_to_patch_mode(tps)
    assert sim.log == ["GO2P"]


def test_eeprom_write_read_verify():
    sim, tps = setup(b"APP ")
    image = b"TPSB" + bytes(range(200))
    sim.eeprom_busy = 2
    seen = []
    write_eeprom(tps, image, progress=lambda d, t: seen.append(d))
    assert sim.eeprom[: len(image)] == image
    assert seen[-1] == len(image)
    assert read_eeprom(tps, 0, len(image)) == image
    assert read_eeprom(tps, 4, 3) == bytes([0, 1, 2])
    assert verify_eeprom(tps)
    assert not verify_eeprom(tps, 0x100)
    assert sim.log.count("FLad") == 1


def test_eeprom_busy_timeout():
    sim, tps = setup(b"APP ")
    sim.eeprom_busy = 10**6
    with pytest.raises(EepromError, match="busy"):
        write_eeprom(tps, b"x" * 32, busy_timeout=0.02)


def test_eeprom_readback_mismatch():
    sim, tps = setup(b"APP ")
    sim.flwd_len = 16  # the fake writes only half of each chunk
    with pytest.raises(EepromError, match="differs at 0x00010"):
        write_eeprom(tps, bytes(range(32)))


def test_eeprom_write_error(monkeypatch):
    sim, tps = setup(b"APP ")
    orig = sim._run

    def bad(task):
        orig(task)
        if task == "FLwd":
            sim.regs[0x09] = bytes([0x05]) + bytes(63)

    sim._run = bad
    with pytest.raises(EepromError, match="0x05"):
        write_eeprom(tps, b"x")
    with pytest.raises(ValueError):
        write_eeprom(tps, b"x", chunk=65)


def test_eeprom_needs_app_mode():
    _, tps = setup(b"PTCH")
    for call in (lambda: read_eeprom(tps, 0, 16), lambda: write_eeprom(tps, b"x"), lambda: verify_eeprom(tps)):
        with pytest.raises(ModeError, match="PTCH"):
            call()
