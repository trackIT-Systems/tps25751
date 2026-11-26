import pytest

import tps25751
from tps25751 import (
    TPS25751,
    BootFlag,
    ConnectionState,
    Event,
    FixedPdo,
    ModeError,
    PatchConfigSource,
    PowerRole,
    TypeCCurrent,
    TypeCStateMachine,
)
from tps25751.device import REGISTERS
from fakes import FakeSMBus, FakeTPS


@pytest.fixture
def hw():
    sim = FakeTPS()
    return sim, TPS25751(FakeSMBus({0x20: sim}), timeout=0.1)


def set_reg(sim, reg, value):
    sim.regs[reg] = value.to_bytes(REGISTERS[reg].size, "little")


def get_reg(sim, reg):
    return int.from_bytes(sim.regs[reg], "little")


def test_open():
    assert isinstance(tps25751.open(FakeSMBus({})), TPS25751)


def test_reset_values(hw):
    sim, tps = hw
    assert tps.typec_current == TypeCCurrent.A_3_0
    assert tps.accept_swap_to_sink and not tps.initiate_swap_to_sink
    assert tps.auto_identity_request
    assert tps.typec_state_machine == TypeCStateMachine.DRP
    assert tps.pp_ext_config == tps25751.Pp3Config.SINK
    assert tps.sink_max_current == 3.25
    assert tps.sink_min_power == 65.0
    assert tps.sink_max_voltage == 20.0
    assert tps.sink_min_voltage == 5.0
    assert tps.sleep_time == tps25751.SleepTime.MS_100 and tps.sleep_allowed
    assert tps.firmware_version == "0001.02.05" == tps.version()
    assert tps.gpio_output_enable == 0xCCF
    assert tps.source_guaranteed


def test_write_keeps_other_bits(hw):
    sim, tps = hw
    tps.typec_current = "A_1_5"
    assert get_reg(sim, 0x29) == 0x00015051
    tps.sink_max_voltage = 15.0
    assert get_reg(sim, 0x37) == (0x21919041145076 & ~(0x3FF << 32)) | (300 << 32)
    tps.pps_voltage = 9.0  # bits 115:105 of a 24-byte register
    assert get_reg(sim, 0x37) >> 105 & 0x7FF == 450
    assert tps.pps_voltage == 9.0


def test_write_errors(hw):
    _, tps = hw
    with pytest.raises(ValueError, match="0-10.23 A"):
        tps.sink_max_current = 11
    with pytest.raises(TypeError):
        tps.sink_max_current = "3"
    with pytest.raises(ValueError):
        tps.typec_current = "A_5"
    with pytest.raises(TypeError):
        tps.typec_current = PowerRole.SOURCE
    with pytest.raises(AttributeError, match="read-only"):
        tps.plug_present = True
    with pytest.raises(AttributeError, match="read-only"):
        tps.write_register(0x1A, bytes(5))
    with pytest.raises(ValueError):
        tps.vconn_enabled = "maybe"


def test_status(hw):
    sim, tps = hw
    set_reg(sim, 0x1A, 0x01 | 6 << 1 | 1 << 6 | 2 << 20 | 3 << 22)
    set_reg(sim, 0x26, 3 << 12 | 2 << 38)
    set_reg(sim, 0x3F, 0x03 | 3 << 2)
    set_reg(sim, 0x40, 1 << 4 | 3 << 2 | 1 << 16)
    set_reg(sim, 0x69, 0x61 << 24 | 5 << 8 | 1)
    st = tps.status()
    assert st.plug_present and st.connection_state == ConnectionState.CONNECTED
    assert st.power_role == PowerRole.SINK and st.data_role == tps25751.DataRole.DFP
    assert st.vbus_status == tps25751.VbusStatus.EXPECTED
    assert st.usb_host == tps25751.UsbHost.PRESENT
    assert st.pp_ext_switch == tps25751.Pp3Switch.INPUT
    assert st.power_source == tps25751.PowerSource.VBUS
    assert st.connected and st.partner_provides_power
    assert st.connection_current == tps25751.ConnectionCurrent.PD_CONTRACT
    assert st.cc_pullup == tps25751.CcPullup.A_3_0
    assert st.hard_reset_reason == tps25751.HardResetReason.PORT_PARTNER
    assert st.typec_state == tps25751.TypeCState.ATTACHED_SNK
    assert st.pd_cc_pin == tps25751.PdCcPin.CC1
    assert tps.cc1_state == tps25751.CcPinState.RP_3_0A
    assert st.as_dict()["plug_present"] is True


def test_reserved_code_decodes_as_int(hw):
    sim, tps = hw
    set_reg(sim, 0x69, 0x99 << 24)
    assert tps.typec_state == 0x99


def test_boot_flags(hw):
    sim, tps = hw
    set_reg(sim, 0x2D, 0x19 << 32 | 5 << 29 | 0x1C)
    assert tps.boot_flags == BootFlag.DEAD_BATTERY | BootFlag.EEPROM_PRESENT | BootFlag.REGION0_ATTEMPTED
    assert tps.patch_config_source == PatchConfigSource.EEPROM
    assert tps.revision_id == 0x19


def test_events(hw):
    sim, tps = hw
    assert tps.read_events() == Event.PLUG_INSERT_OR_REMOVAL
    sim.set_event(Event.READY_FOR_PATCH, Event.CMD1_COMPLETE)
    assert Event.READY_FOR_PATCH in tps.read_events()
    tps.clear_events(Event.CMD1_COMPLETE)
    assert tps.read_events() == Event.PLUG_INSERT_OR_REMOVAL | Event.READY_FOR_PATCH
    tps.clear_events()
    assert tps.read_events() == Event(0)
    tps.interrupt_mask = "PLUG_INSERT_OR_REMOVAL | READY_FOR_PATCH"
    assert get_reg(sim, 0x16) == 1 << 3 | 1 << 81
    with pytest.raises(ValueError):
        tps.interrupt_mask = "NOPE"


def test_adc(hw):
    sim, tps = hw
    set_reg(sim, 0x6A, 204 << 24 | 236 << 16 | 100 << 40)
    m = tps.measure()
    assert m.vbus_voltage == pytest.approx(19.992)
    assert m.ldo_3v3_voltage == pytest.approx(3.304)
    assert m.vbus_current_mean == pytest.approx(1.65)
    assert m.as_dict()["adcin1_voltage"] == 0


def test_pdo_lists(hw):
    sim, tps = hw
    assert tps.tx_source_capabilities() == [FixedPdo(5.0, 3.0, True, False, False, True, True)]
    sink = tps.tx_sink_capabilities()
    assert [str(p) for p in sink[:2]] == ["Fixed 5 V 3 A", "Fixed 9 V 3 A"]
    tps.set_tx_sink_capabilities([FixedPdo(5.0, 3.0), FixedPdo(15.0, 2.0)])
    assert [str(p) for p in tps.tx_sink_capabilities()] == ["Fixed 5 V 3 A", "Fixed 15 V 2 A"]
    tps.set_tx_source_capabilities([FixedPdo(5.0, 1.5)])
    assert tps.tx_source_capabilities() == [FixedPdo(5.0, 1.5)]
    assert tps.pdo1_power_path == tps25751.PowerPath.PP5V
    with pytest.raises(ValueError):
        tps.set_tx_sink_capabilities([])
    assert tps.get_source_capabilities()[2].voltage == 15.0
    assert tps.sink_capabilities() == []


def test_contract(hw):
    sim, tps = hw
    assert tps.contract() == tps25751.Contract(None, None, None)
    set_reg(sim, 0x34, 0x0802D12C)
    set_reg(sim, 0x35, 2 << 28 | 300 << 10 | 300)
    c = tps.contract()
    assert c.pdo.voltage == 9.0
    assert c.rdo.object_position == 2 and c.rdo.operating_current == 3.0
    assert c.partner_rdo is None


def test_partner_identity(hw):
    sim, tps = hw
    set_reg(sim, 0x48, 1 << 6 | 2 | 0x11223344 << 8 | 0x55667788 << 40)
    assert tps.identity_response == tps25751.IdentityResponse.ACK
    assert tps.partner_identity() == [0x11223344, 0x55667788]


def test_limited_mode(hw):
    sim, tps = hw
    sim.regs[0x03] = b"PTCH"
    assert tps.boot_flags == BootFlag(0)
    with pytest.raises(ModeError, match="PTCH"):
        tps.typec_current
    with pytest.raises(ModeError):
        tps.typec_current = TypeCCurrent.A_1_5
    regs = tps.read_registers()
    assert set(regs) == {0x03, 0x08, 0x09, 0x14, 0x16, 0x18, 0x2D}
    dump = tps.dump()
    assert dump["mode"] == "PTCH" and "typec_current" not in dump


def test_empty_register_checks_mode(hw):
    sim, tps = hw
    sim.short[0x29] = 0
    assert tps.read_register(0x29) == b""  # APP mode: just empty
    with pytest.raises(tps25751.BusError, match="empty"):
        tps.typec_current = "A_1_5"


def test_dump(hw):
    sim, tps = hw
    d = tps.dump()
    assert d["mode"] == "APP " and d["typec_current"] == TypeCCurrent.A_3_0
    assert len(tps.read_registers()) == len(REGISTERS)
    assert d["tx_source_capabilities"][0].voltage == 5.0


def test_fields():
    fields = TPS25751.fields()
    assert fields["sink_max_voltage"].datasheet == "AutoNegMaxVoltage"
    assert fields["pd_disabled"].disruptive
    infos = {i.name: i for i in TPS25751.field_infos()}
    assert infos["typec_current"].writable and not infos["plug_present"].writable
    assert "0x29[1:0]" in TPS25751.typec_current.__doc__


def test_tasks(hw):
    sim, tps = hw
    tps.system_ready()
    tps.system_ready_reset()
    tps.clear_dead_battery()
    tps.renegotiate()
    tps.get_sink_capabilities()
    tps.send_source_capabilities()
    tps.swap_to_sink()
    tps.swap_to_source()
    tps.swap_to_dfp()
    tps.swap_to_ufp()
    tps.set_gpio(3, True)
    tps.set_gpio(3, False)
    assert sim.log == ["SRDY", "SRYR", "DBfg", "ANeg", "GSkC", "SSrC", "SWSk", "SWSr", "SWDF", "SWUF",
                       "GPsh", "GPsl"]
    assert sim.regs[0x09][0] == 0


def test_reset(hw):
    sim, tps = hw
    tps.typec_current = "DEFAULT"
    tps.warm_reset()
    assert tps.typec_current == TypeCCurrent.A_3_0
    tps.cold_reset()
    assert sim.log == ["Gaid", "GAID"]


def test_reset_timeout(hw):
    sim, tps = hw
    sim.reboot_naks = 10**6
    sim.regs[0x08] = b"Gaid"

    def stuck(task):
        sim.reboot_naks = 10**6

    sim._run = stuck
    with pytest.raises(TimeoutError):
        tps.warm_reset(timeout=0.1)


def test_partner_message(hw):
    sim, tps = hw
    assert tps.partner_message(0x02, category=2) == bytes(range(1, 71))  # 62 + 8 bytes
    assert sim.log == ["GPPI", "MBRd", "MBRd", "MBRd"]
    with pytest.raises(ValueError):
        tps.read_message_buffer(0, 63)
