import json

import pytest

from tps25751 import Event, cli
from fakes import FakeSMBus, FakeTarget, FakeTPS


@pytest.fixture
def hw(monkeypatch):
    """Bus 1: a TPS25751 with a charger on I2Cc; bus 2: one in PTCH mode; bus 3: nothing."""
    charger = FakeTarget()
    charger.regs[0x48] = 0x19
    tps = FakeTPS(b"APP ", {0x6B: charger})
    ptch = FakeTPS(b"PTCH")
    ptch.set_event(Event.READY_FOR_PATCH)
    buses = {1: FakeSMBus({0x20: tps}), 2: FakeSMBus({0x20: ptch}), 3: FakeSMBus({})}
    import smbus2

    monkeypatch.setattr(smbus2, "SMBus", lambda n: buses[n])
    return tps, ptch, charger


def run(capsys, *argv):
    code = cli.main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


@pytest.mark.parametrize("text, unit, value", [
    ("9", "V", 9.0), ("9V", "V", 9.0), ("500mA", "A", 0.5), ("27 W", "W", 27.0), ("2s", "s", 2.0),
])
def test_parse_quantity(text, unit, value):
    assert cli.parse_quantity(text, unit) == pytest.approx(value)


@pytest.mark.parametrize("text, unit", [("2A", "V"), ("abc", "V"), ("14m", "V")])
def test_parse_quantity_errors(text, unit):
    with pytest.raises(ValueError):
        cli.parse_quantity(text, unit)


def test_parse_hex():
    assert cli.parse_hex("0102") == b"\x01\x02"
    assert cli.parse_hex("0x01,0x02") == b"\x01\x02"


def test_info(hw, capsys):
    code, out, _ = run(capsys, "--bus", "1", "--json", "info")
    data = json.loads(out)
    assert data["mode"] == "APP " and data["firmware_version"] == "0001.02.05"
    assert data["events"] == ["PLUG_INSERT_OR_REMOVAL"]
    code, out, _ = run(capsys, "--bus", "2", "info")
    assert "PTCH" in out and "firmware_version" not in out


def test_no_bus(hw):
    with pytest.raises(SystemExit):
        cli.main(["info"])


def test_bus_failure(hw, capsys):
    code, _, err = run(capsys, "--bus", "3", "info")
    assert code == 1 and "Remote I/O" in err


def test_status_contract_adc(hw, capsys):
    code, out, _ = run(capsys, "--bus", "1", "--json", "status")
    assert json.loads(out)["connection_state"] == "NONE"
    code, out, _ = run(capsys, "--bus", "1", "contract")
    assert "tx_sink_capabilities" in out and "Fixed 9 V 3 A" in out
    tps, _, _ = hw
    tps.regs[0x35] = (1 << 28 | 300 << 10 | 300).to_bytes(16, "little")
    code, out, _ = run(capsys, "--bus", "1", "--json", "contract")
    assert json.loads(out)["rdo"]["object_position"] == 1
    code, out, _ = run(capsys, "--bus", "1", "adc")
    assert "vbus_voltage" in out and "0 V" in out


def test_status_in_patch_mode(hw, capsys):
    code, _, err = run(capsys, "--bus", "2", "status")
    assert code == 1 and "not available in mode 'PTCH'" in err


def test_get_set(hw, capsys):
    tps, _, _ = hw
    code, out, err = run(capsys, "--bus", "1", "set", "sink_max_voltage", "15V")
    assert code == 0 and "15 V" in out and "was 20 V" in err
    code, out, _ = run(capsys, "--bus", "1", "get", "sink_max_voltage", "typec_current")
    assert "15 V" in out and "A_3_0" in out
    code, out, _ = run(capsys, "--bus", "1", "set", "typec_current", "a_1_5")
    assert "A_1_5" in out


def test_set_guards(hw, capsys):
    with pytest.raises(SystemExit, match="reconnect"):
        cli.main(["--bus", "1", "set", "pd_disabled", "on"])
    code, out, _ = run(capsys, "--bus", "1", "set", "pd_disabled", "on", "--yes")
    assert "True" in out
    with pytest.raises(SystemExit, match="read-only"):
        cli.main(["--bus", "1", "set", "plug_present", "1"])
    with pytest.raises(SystemExit, match="no property"):
        cli.main(["--bus", "1", "get", "nonsense"])
    code, _, err = run(capsys, "--bus", "1", "set", "sink_max_current", "20A")
    assert code == 1 and "0-10.23 A" in err


def test_dump(hw, capsys):
    code, out, _ = run(capsys, "--bus", "1", "dump", "--raw")
    assert "29 PORT_CONTROL" in out and "52 50 01 00" in out
    code, out, _ = run(capsys, "--bus", "1", "--json", "dump", "--raw")
    assert json.loads(out)["0x29"] == "52 50 01 00"
    code, out, _ = run(capsys, "--bus", "1", "--json", "dump")
    data = json.loads(out)
    assert data["typec_current"] == "A_3_0" and data["customer_use"] == "00 " * 7 + "00"
    assert data["tx_source_capabilities"] == ["Fixed 5 V 3 A"]
    code, out, _ = run(capsys, "--bus", "1", "dump")
    assert "contract_pdo" in out


def test_fields_offline(capsys):
    code, out, _ = run(capsys, "fields")
    assert "sink_max_voltage" in out and "AutoNegMaxVoltage" in out and "(reconnects)" in out
    code, out, _ = run(capsys, "--json", "fields")
    assert any(f["name"] == "typec_current" for f in json.loads(out))


def test_events(hw, capsys):
    tps, _, _ = hw
    code, out, _ = run(capsys, "--bus", "1", "events", "--clear")
    assert "PLUG_INSERT_OR_REMOVAL" in out
    code, out, _ = run(capsys, "--bus", "1", "events")
    assert out.split()[-1] == "-"


def test_task(hw, capsys):
    code, out, _ = run(capsys, "--bus", "1", "--json", "task", "I2Cr", "6B", "48", "01", "-n", "2")
    assert json.loads(out)["data1"] == "00 19"
    code, _, err = run(capsys, "--bus", "1", "task", "XXXX")
    assert code == 1 and "not recognised" in err


def test_reset(hw, capsys):
    tps, _, _ = hw
    with pytest.raises(SystemExit):
        cli.main(["--bus", "1", "reset"])
    code, out, _ = run(capsys, "--bus", "1", "reset", "--yes")
    assert "APP" in out and tps.log == ["Gaid"]
    run(capsys, "--bus", "1", "reset", "--cold", "--yes")
    assert tps.log[-1] == "GAID"


def test_i2c(hw, capsys):
    _, _, charger = hw
    code, out, _ = run(capsys, "--bus", "1", "i2c", "read", "0x6B", "0x48", "1")
    assert "19" in out
    code, out, _ = run(capsys, "--bus", "1", "i2c", "write", "0x6B", "0x10", "00")
    assert charger.writes == [(0x10, b"\0")]
    with pytest.raises(SystemExit):
        cli.main(["--bus", "1", "i2c", "read", "0x6B", "0x48", "1", "2"])


def test_patch(hw, capsys, tmp_path):
    _, ptch, _ = hw
    f = tmp_path / "bundle.bin"
    f.write_bytes(b"bundle" * 100)
    with pytest.raises(SystemExit, match="600 bytes"):
        cli.main(["--bus", "2", "patch", str(f)])
    code, out, _ = run(capsys, "--bus", "2", "patch", str(f), "--yes")
    assert code == 0 and "APP" in out and ptch.burst == b"bundle" * 100


def test_eeprom(hw, capsys, tmp_path):
    tps, _, _ = hw
    image = tmp_path / "eeprom.bin"
    image.write_bytes(b"TPSB" + bytes(60))
    with pytest.raises(SystemExit, match="overwrites 64 bytes"):
        cli.main(["--bus", "1", "eeprom", "write", str(image)])
    code, out, _ = run(capsys, "--bus", "1", "--json", "eeprom", "write", str(image), "--yes")
    assert json.loads(out) == {"written": 64, "valid": True}
    code, out, _ = run(capsys, "--bus", "1", "eeprom", "read", "0", "4")
    assert "54 50 53 42" in out
    dest = tmp_path / "out.bin"
    run(capsys, "--bus", "1", "eeprom", "read", "0", "64", "-o", str(dest))
    assert dest.read_bytes() == image.read_bytes()
    code, out, _ = run(capsys, "--bus", "1", "eeprom", "verify", "0x100")
    assert "False" in out
