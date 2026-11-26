import pytest

from tps25751 import BatteryPdo, FixedPdo, PpsPdo, UnknownPdo, VariablePdo, decode_pdo, decode_rdo


@pytest.mark.parametrize("raw, text", [
    (0x2601912C, "Fixed 5 V 3 A"),  # TX_SOURCE_CAPS PDO 1 reset value
    (0x0002D12C, "Fixed 9 V 3 A"),  # TX_SINK_CAPS PDO 2 reset value
    (0x0006414B, "Fixed 20 V 3.31 A"),
])
def test_fixed(raw, text):
    pdo = decode_pdo(raw)
    assert str(pdo) == text
    assert pdo.encode() == raw


def test_fixed_flags():
    pdo = decode_pdo(0x3601912C)
    assert pdo.dual_role_power and pdo.suspend_or_higher_capability and pdo.usb_communication
    assert pdo.dual_role_data and not pdo.unconstrained_power
    assert pdo.power == 15.0


@pytest.mark.parametrize("pdo", [
    VariablePdo(21.0, 5.0, 2.0),
    BatteryPdo(16.8, 9.0, 60.0),
    PpsPdo(21.0, 3.3, 3.0, power_limited=True),
    FixedPdo(15.0, 1.5, extra=3),
])
def test_roundtrip(pdo):
    assert decode_pdo(pdo.encode()) == pdo
    assert str(pdo)


def test_unknown_apdo():
    raw = 0xD0000000 | 123
    pdo = decode_pdo(raw)
    assert isinstance(pdo, UnknownPdo) and pdo.encode() == raw and "APDO" in str(pdo)


def test_range():
    with pytest.raises(ValueError, match="voltage"):
        FixedPdo(60.0, 1.0).encode()


def test_rdo():
    assert decode_rdo(0) is None
    rdo = decode_rdo(1 << 28 | 1 << 26 | 150 << 10 | 300)
    assert rdo.object_position == 1 and rdo.capability_mismatch
    assert rdo.operating_current == 1.5 and rdo.max_current == 3.0
    assert str(rdo) == "PDO 1, 1.5 A (max 3 A)"
