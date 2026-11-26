"""The TPS25751 USB PD controller (TPS25751D with internal PPHV switch, TPS25751S with external switch).

Both variants share one host interface (TRM SLVUCR8B), so one class serves them. Every register is
an independent little-endian block; the properties read their register live on each access.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, fields as dc_fields
from typing import Any

from .bus import BusError, HostInterface, TaskError
from .enums import (
    ApdoIlimOvershoot,
    ApdoVbusUvp,
    CableSwitch,
    CcPinState,
    CcPullup,
    ChargerAdvertise,
    ChargerAdvertiseStatus,
    ChargerDetect,
    ChargerDetectStatus,
    ConnectionCurrent,
    ConnectionState,
    DataRole,
    HardResetReason,
    IdentityResponse,
    IlimOvershoot,
    LegacyMode,
    PatchConfigSource,
    PdCcPin,
    PlugOrientation,
    PortType,
    PowerPath,
    PowerRole,
    PowerSource,
    Pp1Config,
    Pp1Switch,
    Pp3Config,
    Pp3Switch,
    Pp5vOvp,
    PpsRequestInterval,
    PpsTemperature,
    RcpThreshold,
    RdoPriority,
    SinkUvpTrip,
    SleepTime,
    SoftResetReason,
    TypeCCurrent,
    TypeCOption,
    TypeCState,
    TypeCStateMachine,
    UsbHost,
    Usb3Rate,
    VbusOvpUsage,
    VbusStatus,
)
from .fields import Bit, Choice, Field, FieldInfo, Flags, Number, Raw, field_info
from .flags import BootFlag, Event
from .pdo import Pdo, Rdo, decode_pdo, decode_rdo

ADDRESS = 0x20
APP = "APP "


@dataclass(frozen=True)
class Register:
    name: str
    size: int  # bytes, from the TRM bit ranges; the controller's byte count wins when shorter
    writable: bool = False


REGISTERS: dict[int, Register] = {
    0x03: Register("MODE", 4),
    0x06: Register("CUSTUSE", 8),
    0x08: Register("CMD1", 4, True),
    0x09: Register("DATA1", 64, True),
    0x0F: Register("VERSION", 4),
    0x14: Register("INT_EVENT1", 11),
    0x16: Register("INT_MASK1", 11, True),
    0x18: Register("INT_CLEAR1", 11, True),
    0x1A: Register("STATUS", 5),
    0x26: Register("POWER_PATH_STATUS", 5),
    0x27: Register("GLOBAL_SYSTEM_CONFIG", 15, True),
    0x28: Register("PORT_CONFIG", 17, True),
    0x29: Register("PORT_CONTROL", 4, True),
    0x2D: Register("BOOT_FLAGS", 5),
    0x30: Register("RX_SOURCE_CAPS", 53),
    0x31: Register("RX_SINK_CAPS", 53),
    0x32: Register("TX_SOURCE_CAPS", 63, True),
    0x33: Register("TX_SINK_CAPS", 53, True),
    0x34: Register("ACTIVE_PDO_CONTRACT", 6),
    0x35: Register("ACTIVE_RDO_CONTRACT", 16),
    0x37: Register("AUTO_NEGOTIATE_SINK", 24, True),
    0x3F: Register("POWER_STATUS", 2),
    0x40: Register("PD_STATUS", 4),
    0x42: Register("PD3_CONFIG", 4, True),
    0x48: Register("RX_IDENTITY_SOP", 25),
    0x5C: Register("IO_CONFIG", 49),
    0x69: Register("TYPE_C_STATE", 4),
    0x6A: Register("ADC_RESULTS", 13),
    0x70: Register("SLEEP_CONTROL", 1, True),
    0x72: Register("GPIO_STATUS", 8),
    0x77: Register("TX_SOURCE_CAPS_EXT", 15, True),
    0x78: Register("TX_SOURCE_INFO", 8, True),
    0x7A: Register("TX_PPS_STATUS", 4, True),
    0x7B: Register("TX_BATTERY_STATUS", 16, True),
    0x7D: Register("TX_BATTERY_CAPS", 36, True),
    0x7E: Register("TX_SINK_CAPS_EXT", 14, True),
    0x98: Register("LIQUID_DETECTION_CONFIG", 11, True),
}

# The registers available outside 'APP ' mode (BOOT, PTCH).
LIMITED_REGISTERS = frozenset({0x03, 0x08, 0x09, 0x14, 0x16, 0x18, 0x2D})

PD_TASK_TIMEOUT = 5.0  # tasks that wait for the port partner


class ModeError(BusError):
    """The register is not available in the controller's present mode (BOOT or PTCH)."""


class VersionField(Field):
    """The firmware version VVVV.MM.RR (hexadecimal)."""

    kind = "version"

    def __init__(self, reg: int, **kw):
        super().__init__(reg, 31, 0, readonly=True, **kw)

    def decode(self, raw: int) -> str:
        return f"{raw >> 16:04X}.{raw >> 8 & 0xFF:02X}.{raw & 0xFF:02X}"

    def describe(self) -> str:
        return "VVVV.MM.RR"


@dataclass(frozen=True)
class PortStatus:
    """The port state from STATUS, POWER_PATH_STATUS, POWER_STATUS, PD_STATUS and TYPE_C_STATE."""

    plug_present: bool
    connection_state: ConnectionState | int
    plug_orientation: PlugOrientation | int
    power_role: PowerRole | int
    data_role: DataRole | int
    vbus_status: VbusStatus | int
    usb_host: UsbHost | int
    legacy_mode: LegacyMode | int
    power_source: PowerSource | int
    pp5v_switch: Pp1Switch | int
    pp_ext_switch: Pp3Switch | int
    vconn_switch: CableSwitch | int
    pp5v_overcurrent: bool
    vconn_overcurrent: bool
    connected: bool
    partner_provides_power: bool
    connection_current: ConnectionCurrent | int
    charger_detect_status: ChargerDetectStatus | int
    pd_power_role: PowerRole | int
    port_type: PortType | int
    cc_pullup: CcPullup | int
    hard_reset_reason: HardResetReason | int
    soft_reset_reason: SoftResetReason | int
    typec_state: TypeCState | int
    pd_cc_pin: PdCcPin | int

    def as_dict(self) -> dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in dc_fields(self)}


@dataclass(frozen=True)
class Contract:
    """The active USB PD contract: the selected source PDO and the RDO (``None`` without a contract)."""

    pdo: Pdo | None
    rdo: Rdo | None
    partner_rdo: Rdo | None  # the port partner's request while the controller is the source


@dataclass(frozen=True)
class Measurements:
    """ADC Results in V and A. TI marks them as debug values."""

    vbus_voltage: float
    vbus_current_mean: float
    vbus_current_peak: float
    ldo_3v3_voltage: float
    adcin1_voltage: float
    adcin2_voltage: float
    gpio0_voltage: float
    gpio2_voltage: float
    gpio4_voltage: float
    gpio5_voltage: float

    def as_dict(self) -> dict[str, float]:
        return {f.name: getattr(self, f.name) for f in dc_fields(self)}


def _num(reg, msb, lsb, step, unit, datasheet, doc, **kw) -> Number:
    return Number(reg, msb, lsb, step=step, unit=unit, datasheet=datasheet, doc=doc, **kw)


def _ro(cls, *args, **kw):
    return cls(*args, readonly=True, **kw)


def _adc(msb, step, unit, datasheet, doc) -> Number:
    return Number(0x6A, msb, msb - 7, step=step, unit=unit, readonly=True, datasheet=datasheet, doc=doc)


def _gpio_event(gpio: int, lsb: int) -> Field:
    return Field(0x5C, lsb + 7, lsb, readonly=True, datasheet=f"GPIO {gpio} Mapped Event",
                 doc=f"GPIO event mapped to GPIO{gpio} (TRM section 5.4)")


GSC = {"disruptive": True}  # writes to GLOBAL_SYSTEM_CONFIG and PORT_CONFIG reconnect the port


class TPS25751(HostInterface):
    """A TPS25751 on a Linux I2C bus (target address 0x20, 0x21, 0x22 or 0x23 by ADCINx).

    Every property reads or writes the controller on access; writes are read-modify-write of the
    register. Outside 'APP ' mode only MODE, CMD1, DATA1, the interrupt registers and BOOT_FLAGS
    answer; other accesses raise :class:`ModeError`.
    """

    # 0x06, 0x0F: identification
    customer_use = Raw(0x06, 63, 0, datasheet="Customer Use", doc="8 bytes set by the application configuration")
    firmware_version = VersionField(0x0F, datasheet="Version", doc="Bootloader/application version")

    # 0x14, 0x16: interrupts
    events = _ro(Flags, 0x14, 87, 0, Event, datasheet="INT_EVENT1",
                 doc="Latched events; clear them with clear_events()")
    interrupt_mask = Flags(0x16, 87, 0, Event, datasheet="INT_MASK1", doc="Events that pull I2Ct_IRQ low")

    # 0x1A: STATUS
    plug_present = _ro(Bit, 0x1A, 0, datasheet="PlugPresent", doc="A plug is connected")
    connection_state = _ro(Choice, 0x1A, 3, 1, ConnectionState, datasheet="ConnState", doc="Connection details")
    plug_orientation = _ro(Choice, 0x1A, 4, 4, PlugOrientation, datasheet="PlugOrientation", doc="Plug orientation")
    power_role = _ro(Choice, 0x1A, 5, 5, PowerRole, datasheet="PortRole", doc="CC terminations / power role")
    data_role = _ro(Choice, 0x1A, 6, 6, DataRole, datasheet="DataRole", doc="Data role")
    vbus_status = _ro(Choice, 0x1A, 21, 20, VbusStatus, datasheet="VbusStatus", doc="VBUS state")
    usb_host = _ro(Choice, 0x1A, 23, 22, UsbHost, datasheet="UsbHostPresent", doc="USB host attachment")
    legacy_mode = _ro(Choice, 0x1A, 25, 24, LegacyMode, datasheet="ActingAsLegacy", doc="Acting as a non-PD device")
    bist_active = _ro(Bit, 0x1A, 27, datasheet="BIST", doc="A BIST procedure is in progress")
    soc_ack_timeout = _ro(Bit, 0x1A, 30, datasheet="SocAckTimeout", doc="The SoC did not answer within 100 ms")

    # 0x26: POWER_PATH_STATUS
    vconn_switch = _ro(Choice, 0x26, 1, 0, CableSwitch, datasheet="PPCable1Switch", doc="VCONN switch")
    pp5v_switch = _ro(Choice, 0x26, 8, 6, Pp1Switch, datasheet="PP1Switch", doc="PP5V switch")
    pp_ext_switch = _ro(Choice, 0x26, 14, 12, Pp3Switch, datasheet="PP3Switch", doc="PP_EXT switch")
    pp5v_overcurrent = _ro(Bit, 0x26, 28, datasheet="PP1Overcurrent", doc="Over-current on PP5V")
    vconn_overcurrent = _ro(Bit, 0x26, 34, datasheet="PPCable1Overcurrent", doc="Over-current on VCONN")
    power_source = _ro(Choice, 0x26, 39, 38, PowerSource, datasheet="PowerSource",
                       doc="Supply of the PD controller (VBUS while the dead battery flag is set)")

    # 0x27: GLOBAL_SYSTEM_CONFIG (a write reconnects the port)
    vconn_enabled = Bit(0x27, 0, datasheet="PPCable1SwitchConfig", doc="VCONN on PP_CABLE1 when required", **GSC)
    pp5v_config = Choice(0x27, 10, 8, Pp1Config, datasheet="PP1Config", doc="Use of the PP5V switch", **GSC)
    pp5v_ilim_overshoot = Choice(0x27, 15, 14, IlimOvershoot, datasheet="ILIMOverShoot",
                                 doc="PP5V current limit margin", **GSC)
    pp_ext_config = Choice(0x27, 18, 16, Pp3Config, datasheet="PP3Config", doc="Use of the PP_EXT switch", **GSC)
    rcp_threshold = Choice(0x27, 23, 22, RcpThreshold, datasheet="RCPThreshold",
                           doc="Reverse current protection threshold on PP_EXT", **GSC)

    # 0x28: PORT_CONFIG (a write reconnects the port)
    typec_state_machine = Choice(0x28, 1, 0, TypeCStateMachine, datasheet="TypeCStateMachine",
                                 doc="Default Type-C state machine", **GSC)
    typec_option = Choice(0x28, 9, 8, TypeCOption, datasheet="TypeCSupportOptions",
                          doc="Optional Try.SRC / Try.SNK states", **GSC)
    pd_disabled = Bit(0x28, 10, datasheet="DisablePD", doc="USB PD off", **GSC)
    usb_communication_capable = Bit(0x28, 11, datasheet="USBCommunicationCapable",
                                    doc="Report USB communication capability in PDO1", **GSC)
    debug_accessory_enabled = Bit(0x28, 12, datasheet="DebugAccessorySupport", doc="Debug accessory support", **GSC)
    usb3_rate = Choice(0x28, 14, 13, Usb3Rate, datasheet="USB3Rate", doc="USB3 signaling rate", **GSC)
    vbus_ovp_usage = Choice(0x28, 17, 16, VbusOvpUsage, datasheet="VBUSOVPUsage", doc="VBUS OVP trip point", **GSC)
    pp5v_ovp = Choice(0x28, 21, 20, Pp5vOvp, datasheet="OVPforPP5V", doc="VBUS OVP while sourcing from PP5V", **GSC)
    sink_uvp_trip = Choice(0x28, 26, 24, SinkUvpTrip, datasheet="VBUSSinkUVPTripHV",
                           doc="Sink disconnect margin below the minimal expected VBUS", **GSC)
    apdo_vbus_uvp = Choice(0x28, 28, 27, ApdoVbusUvp, datasheet="APDOVBUSUVPThreshold",
                           doc="Source UVP threshold for variable contracts", **GSC)
    apdo_ilim_overshoot = Choice(0x28, 30, 29, ApdoIlimOvershoot, datasheet="APDOILIMOverShoot",
                                 doc="Source current limit margin for variable contracts", **GSC)

    # 0x29: PORT_CONTROL
    typec_current = Choice(0x29, 1, 0, TypeCCurrent, datasheet="TypeCCurrent", doc="Type-C current advertisement")
    accept_swap_to_sink = Bit(0x29, 4, datasheet="ProcessSwapToSink", doc="Accept PR_Swap to sink")
    initiate_swap_to_sink = Bit(0x29, 5, datasheet="InitiateSwapToSink", doc="Initiate PR_Swap to sink")
    accept_swap_to_source = Bit(0x29, 6, datasheet="ProcessSwapToSource", doc="Accept PR_Swap to source")
    initiate_swap_to_source = Bit(0x29, 7, datasheet="InitiateSwapToSource", doc="Initiate PR_Swap to source")
    accept_swap_to_ufp = Bit(0x29, 12, datasheet="ProcessSwapToUFP", doc="Accept DR_Swap to UFP")
    initiate_swap_to_ufp = Bit(0x29, 13, datasheet="InitiateSwapToUFP", doc="Initiate DR_Swap to UFP")
    accept_swap_to_dfp = Bit(0x29, 14, datasheet="ProcessSwapToDFP", doc="Accept DR_Swap to DFP")
    initiate_swap_to_dfp = Bit(0x29, 15, datasheet="InitiateSwapToDFP", doc="Initiate DR_Swap to DFP")
    auto_identity_request = Bit(0x29, 16, datasheet="AutomaticIDRequest", doc="Send Discover Identity automatically")
    unconstrained_power = Bit(0x29, 19, datasheet="UnconstrainedPower", doc="Unconstrained power present")
    current_monitor_enabled = Bit(0x29, 20, datasheet="EnableCurrentMonitor",
                                  doc="PP5V current monitor in ADC_RESULTS (keeps the controller active)")
    dp_dm_15k_pulldown = Bit(0x29, 24, datasheet="Resistor15kPresent", doc="15 kOhm pull-downs on D+/D-")
    dcd_enabled = Bit(0x29, 25, datasheet="DCDEnable", doc="BC 1.2 data contact detection")
    charger_advertise = Choice(0x29, 28, 26, ChargerAdvertise, datasheet="ChargerAdvertiseEnable",
                               doc="Legacy charger to emulate")
    charger_detect = Choice(0x29, 31, 30, ChargerDetect, datasheet="ChargerDetectEnable",
                            doc="Legacy chargers to detect")

    # 0x2D: BOOT_FLAGS
    boot_flags = _ro(Flags, 0x2D, 19, 0, BootFlag, datasheet="BOOT_FLAGS", doc="Boot and configuration load status")
    patch_config_source = _ro(Choice, 0x2D, 31, 29, PatchConfigSource, datasheet="PatchConfigSource",
                              doc="Where the configuration was loaded from")
    revision_id = _ro(Field, 0x2D, 39, 32, datasheet="RevisionID", doc="Silicon revision")

    # 0x32: TX_SOURCE_CAPS (the PDOs: tx_source_capabilities())
    pdo1_power_path = Choice(0x32, 9, 8, PowerPath, datasheet="PowerPathForPDO1", doc="Switch used for source PDO 1")

    # 0x37: AUTO_NEGOTIATE_SINK
    rdo_priority = Choice(0x37, 0, 0, RdoPriority, datasheet="AutoNegRDOPriority",
                          doc="Tie-breaker between PDOs of equal power")
    sink_no_usb_suspend = Bit(0x37, 1, datasheet="NoUSBSuspend", doc="NoUSBSusp flag in the RDO")
    sink_auto_min_power = Bit(0x37, 2, datasheet="AutoComputeSinkMinPower",
                              doc="Compute sink_min_power from TX_SINK_CAPS")
    sink_no_capability_mismatch = Bit(0x37, 3, datasheet="NoCapabilityMismatch",
                                      doc="Never set Capability Mismatch in the RDO")
    sink_auto_min_voltage = Bit(0x37, 4, datasheet="AutoComputeSinkMinVoltage",
                                doc="Compute sink_min_voltage from TX_SINK_CAPS")
    sink_auto_max_voltage = Bit(0x37, 5, datasheet="AutoComputeSinkMaxVoltage",
                                doc="Compute sink_max_voltage from TX_SINK_CAPS")
    sink_disable_on_mismatch = Bit(0x37, 6, datasheet="AutoDisableSinkUponCapabilityMismatch",
                                   doc="Open the sink path on a capability mismatch")
    sink_max_current = _num(0x37, 21, 12, 0.01, "A", "AutoNegMaxCurrent", "Maximal current to request")
    sink_min_power = _num(0x37, 31, 22, 0.25, "W", "AutoNegSinkMinRequiredPower",
                          "Minimal operating power of the sink")
    sink_max_voltage = _num(0x37, 41, 32, 0.05, "V", "AutoNegMaxVoltage", "Maximal voltage to request")
    sink_min_voltage = _num(0x37, 51, 42, 0.05, "V", "AutoNegMinVoltage", "Minimal voltage to request")
    sink_mismatch_power = _num(0x37, 61, 52, 0.25, "W", "AutoNegCapabilitiesMismatchPower",
                               "Capability mismatch below this power")
    pps_enabled = Bit(0x37, 64, datasheet="PPSEnableSinkMode", doc="Negotiate a PPS contract")
    pps_request_interval = Choice(0x37, 66, 65, PpsRequestInterval, datasheet="PPSRequestInterval",
                                  doc="PPS request repetition")
    pps_constant_voltage = Bit(0x37, 67, datasheet="PPSOperatingMode", doc="Constant voltage (else current limit)")
    pps_require_full_range = Bit(0x37, 68, datasheet="PPSRequiredFullVoltageRange",
                                 doc="Only a PPS source covering the full TX_SINK_CAPS range")
    pps_disable_sink_on_non_apdo = Bit(0x37, 69, datasheet="PPSDisableSinkUponNonAPDOContract",
                                       doc="Open the sink path before a non-PPS request")
    pps_current = _num(0x37, 102, 96, 0.05, "A", "PPSOperatingCurrent", "PPS operating current")
    pps_voltage = _num(0x37, 115, 105, 0.02, "V", "PPSOperatingVoltage", "PPS output voltage")

    # 0x3F: POWER_STATUS
    connected = _ro(Bit, 0x3F, 0, datasheet="PowerConnection", doc="A connection is present")
    partner_provides_power = _ro(Bit, 0x3F, 1, datasheet="SourceSink",
                                 doc="The connection provides power (the controller is the sink)")
    connection_current = _ro(Choice, 0x3F, 3, 2, ConnectionCurrent, datasheet="TypeCCurrent",
                             doc="Current of the connection")
    charger_detect_status = _ro(Choice, 0x3F, 7, 4, ChargerDetectStatus, datasheet="ChargerDetectStatus",
                                doc="Legacy charger detection result")
    charger_advertise_status = _ro(Choice, 0x3F, 9, 8, ChargerAdvertiseStatus, datasheet="ChargerAdvertiseStatus",
                                   doc="Legacy charger advertisement")

    # 0x40: PD_STATUS
    cc_pullup = _ro(Choice, 0x40, 3, 2, CcPullup, datasheet="CCPullUp", doc="Source pull-up seen as a sink")
    port_type = _ro(Choice, 0x40, 5, 4, PortType, datasheet="PortType", doc="Present Type-C power role")
    pd_power_role = _ro(Choice, 0x40, 6, 6, PowerRole, datasheet="PresentPDRole", doc="Present PD power role")
    soft_reset_reason = _ro(Choice, 0x40, 12, 8, SoftResetReason, datasheet="SoftResetDetails",
                            doc="Reason of the last soft reset")
    hard_reset_reason = _ro(Choice, 0x40, 21, 16, HardResetReason, datasheet="HardResetDetails",
                            doc="Reason of the last hard reset")

    # 0x42: PD3_CONFIG
    unchunked_supported = Bit(0x42, 4, datasheet="UnchunkedSupported", doc="Unchunked extended messages")
    auto_get_manufacturer_info = Bit(0x42, 7, datasheet="AutoGetMIDB",
                                     doc="Send Get_Manufacturer_Info after Discover Identity")
    source_cap_extended_supported = Bit(0x42, 8, datasheet="SupportSourceExtendedMessage",
                                        doc="Answer Get_Source_Cap_Extended from 0x77")
    battery_cap_supported = Bit(0x42, 10, datasheet="SupportBatteryCapabilitiesMessage",
                                doc="Answer Get_Battery_Cap from 0x7D")
    battery_status_supported = Bit(0x42, 11, datasheet="SupportBatteryStatusMessage",
                                   doc="Answer Get_Battery_Status from 0x7B")
    sink_cap_extended_supported = Bit(0x42, 17, datasheet="SupportSinkCapExtended",
                                      doc="Answer Get_Sink_Cap_Extended from 0x7E")
    source_info_supported = Bit(0x42, 18, datasheet="SupportGetSourceInfo", doc="Answer Get_Source_Info from 0x78")
    get_revision_supported = Bit(0x42, 19, datasheet="SupportGetRevision", doc="Answer Get_Revision")
    pps_status_supported = Bit(0x42, 20, datasheet="SupportPPSStatus", doc="Answer Get_PPS_Status from 0x7A")

    # 0x48: RX_IDENTITY_SOP (the VDOs: partner_identity())
    identity_response = _ro(Choice, 0x48, 7, 6, IdentityResponse, datasheet="ResponseType",
                            doc="Answer to the SOP Discover Identity request")

    # 0x5C: IO_CONFIG (set by the configuration, read-only at runtime); GPIO bitmaps, bit n = GPIOn
    gpio_output_enable = _ro(Field, 0x5C, 12, 0, datasheet="GPIOOutputEnable", doc="GPIOs enabled as outputs")
    gpio_interrupt_enable = _ro(Field, 0x5C, 44, 32, datasheet="GPIOInterruptEnable", doc="GPIO interrupts")
    gpio_initial_value = _ro(Field, 0x5C, 76, 64, datasheet="InitialValue", doc="Initial output levels")
    gpio_open_drain = _ro(Field, 0x5C, 108, 96, datasheet="OpenDrainOutputEnable", doc="Open-drain outputs")
    gpio_pulldown = _ro(Field, 0x5C, 172, 160, datasheet="InternalPullDownEnable", doc="Weak pull-downs")
    gpio_pullup = _ro(Field, 0x5C, 204, 192, datasheet="InternalPullUpEnable", doc="Weak pull-ups")
    gpio_event_polarity = _ro(Field, 0x5C, 268, 256, datasheet="GPIOEventPolarity", doc="Inverted output events")
    gpio0_event = _gpio_event(0, 288)
    gpio1_event = _gpio_event(1, 296)
    gpio2_event = _gpio_event(2, 304)
    gpio3_event = _gpio_event(3, 312)
    gpio4_event = _gpio_event(4, 320)
    gpio5_event = _gpio_event(5, 328)
    gpio6_event = _gpio_event(6, 336)
    gpio7_event = _gpio_event(7, 344)
    gpio10_event = _gpio_event(10, 368)
    gpio11_event = _gpio_event(11, 376)
    gpio12_event = _gpio_event(12, 384)

    # 0x69: TYPE_C_STATE
    pd_cc_pin = _ro(Choice, 0x69, 7, 0, PdCcPin, datasheet="CCPinForPD", doc="CC pin used for USB PD")
    cc1_state = _ro(Choice, 0x69, 15, 8, CcPinState, datasheet="CC1PinState", doc="CC1 pin state")
    cc2_state = _ro(Choice, 0x69, 23, 16, CcPinState, datasheet="CC2PinState", doc="CC2 pin state")
    typec_state = _ro(Choice, 0x69, 31, 24, TypeCState, datasheet="TypeCPortState", doc="Type-C state machine")

    # 0x6A: ADC_RESULTS
    adcin1_voltage = _adc(7, 0.014, "V", "ADCIN1", "ADCIN1 voltage")
    adcin2_voltage = _adc(15, 0.014, "V", "ADCIN2", "ADCIN2 voltage")
    ldo_3v3_voltage = _adc(23, 0.014, "V", "LDO3V3", "LDO_3V3 voltage")
    vbus_voltage = _adc(31, 0.098, "V", "VBUS", "VBUS voltage")
    vbus_current_mean = _adc(47, 0.0165, "A", "IVBUS_Mean", "Mean power path current (with current_monitor_enabled)")
    gpio4_voltage = _adc(63, 0.014, "V", "GPIO4", "GPIO4 voltage")
    gpio5_voltage = _adc(71, 0.014, "V", "GPIO5", "GPIO5 voltage")
    gpio0_voltage = _adc(79, 0.014, "V", "GPIO0", "GPIO0 voltage")
    gpio2_voltage = _adc(87, 0.014, "V", "GPIO2", "GPIO2 voltage")
    vbus_current_peak = _adc(95, 0.0165, "A", "IVBUS_Peak", "Peak power path current (with current_monitor_enabled)")

    # 0x70: SLEEP_CONTROL
    sleep_allowed = Bit(0x70, 0, datasheet="SleepModeAllowed", doc="Sleep when idle")
    sleep_time = Choice(0x70, 2, 1, SleepTime, datasheet="SleepTime", doc="Idle time before sleeping")

    # 0x72: GPIO_STATUS (bitmaps, bit n = GPIOn)
    gpio_levels = _ro(Field, 0x72, 12, 0, datasheet="GPIOData", doc="Levels of GPIO0-12")
    gpio_outputs = _ro(Field, 0x72, 39, 32, datasheet="GPIODirection", doc="GPIO0-7 configured as outputs")

    # 0x77: TX_SOURCE_CAPS_EXT (sent when source_cap_extended_supported; raw USB PD SCEDB fields)
    scedb_voltage_regulation = Field(0x77, 7, 0, datasheet="VoltageRegulation", doc="SCEDB voltage regulation")
    scedb_holdup_time = Field(0x77, 15, 8, datasheet="HoldUpTime", doc="SCEDB hold-up time (ms)")
    scedb_compliance = Field(0x77, 23, 16, datasheet="Compliance", doc="SCEDB compliance")
    scedb_touch_current = Field(0x77, 31, 24, datasheet="TouchCurrent", doc="SCEDB touch current")
    scedb_peak_current1 = Field(0x77, 47, 32, datasheet="PeakCurrent1", doc="SCEDB peak current 1")
    scedb_peak_current2 = Field(0x77, 63, 48, datasheet="PeakCurrent2", doc="SCEDB peak current 2")
    scedb_peak_current3 = Field(0x77, 79, 64, datasheet="PeakCurrent3", doc="SCEDB peak current 3")
    scedb_touch_temperature = Field(0x77, 87, 80, datasheet="TouchTemperature", doc="SCEDB touch temperature")
    scedb_source_inputs = Field(0x77, 95, 88, datasheet="SourceInputs", doc="SCEDB source inputs")
    scedb_fixed_batteries = Field(0x77, 99, 96, datasheet="NumberFixedBatteries", doc="Fixed batteries (max 4)")
    scedb_hot_swappable_batteries = Field(0x77, 103, 100, datasheet="NumberHotSwappableBatteries",
                                          doc="Hot swappable batteries (max 4)")
    scedb_source_pdp = _num(0x77, 110, 104, 1, "W", "SourcePDP", "Source power rating")

    # 0x78: TX_SOURCE_INFO
    source_reported_pdp = _num(0x78, 7, 0, 1, "W", "PortReportedPDP", "Power the port advertises")
    source_present_pdp = _num(0x78, 15, 8, 1, "W", "PortPresentPDP", "Power the port can supply now")
    source_maximum_pdp = _num(0x78, 23, 16, 1, "W", "PortMaximumPDP", "Power the port is designed for")
    source_guaranteed = Bit(0x78, 31, datasheet="PortType", doc="Guaranteed (else managed) capability port")

    # 0x7A: TX_PPS_STATUS
    pps_status_voltage = _num(0x7A, 15, 0, 0.02, "V", "OutputVoltage", "PPS status: output voltage")
    pps_status_current = _num(0x7A, 23, 16, 0.05, "A", "OutputCurrent", "PPS status: output current")
    pps_status_temperature = Choice(0x7A, 26, 25, PpsTemperature, datasheet="PTF", doc="PPS status: temperature")
    pps_status_current_limit = Bit(0x7A, 27, datasheet="OMF", doc="PPS status: current limit (else CV) mode")

    # 0x7E: TX_SINK_CAPS_EXT (sent when sink_cap_extended_supported; raw USB PD SKEDB fields)
    skedb_version = Field(0x7E, 7, 0, datasheet="SKEDBVersion", doc="SKEDB version")
    skedb_load_step = Field(0x7E, 15, 8, datasheet="LoadStep", doc="SKEDB load step")
    skedb_load_characteristics = Field(0x7E, 31, 16, datasheet="SinkLoadChar", doc="SKEDB load characteristics")
    skedb_compliance = Field(0x7E, 39, 32, datasheet="Compliance", doc="SKEDB compliance")
    skedb_touch_temperature = Field(0x7E, 47, 40, datasheet="TouchTemprature", doc="SKEDB touch temperature")
    skedb_battery_info = Field(0x7E, 55, 48, datasheet="BatteryInfo", doc="SKEDB battery info")
    skedb_sink_modes = Field(0x7E, 63, 56, datasheet="SinkModes", doc="SKEDB sink modes")
    skedb_min_pdp = _num(0x7E, 71, 64, 1, "W", "SinkMinimumPDP", "Sink minimal power")
    skedb_operational_pdp = _num(0x7E, 79, 72, 1, "W", "SinkOperationalPDP", "Sink operational power")
    skedb_max_pdp = _num(0x7E, 87, 80, 1, "W", "SinkMaximumPDP", "Sink maximal power")

    # 0x98: LIQUID_DETECTION_CONFIG
    dry_wait_time = _num(0x98, 15, 0, 1, "s", "WaitTimeInSecNonLiquid", "Wait time while dry")
    liquid_wait_time = _num(0x98, 31, 16, 1, "s", "WaitTimeInSecLiquid", "Wait time while liquid is detected")
    liquid_samples = Field(0x98, 39, 32, datasheet="NumberOfSamples", doc="Samples averaged (a power of two)")
    dry_low_threshold = _num(0x98, 47, 40, 0.014, "V", "LowThresholdADCNoLiquid", "Dry: low threshold")
    dry_high_threshold = _num(0x98, 55, 48, 0.014, "V", "HighThresholdADCNoLiquid", "Dry: high threshold")
    liquid_low_threshold = _num(0x98, 63, 56, 0.014, "V", "LowThresholdADCLiquid", "Liquid: low threshold")
    liquid_high_threshold = _num(0x98, 71, 64, 0.014, "V", "HighThresholdADCLiquid", "Liquid: high threshold")
    dry_sample_time = _num(0x98, 75, 72, 0.01, "s", "SampleTimeIn10msNoLiquid", "Sample time while dry")
    liquid_sample_time = _num(0x98, 79, 76, 0.01, "s", "SampleTimeIn10msLiquid", "Sample time with liquid")
    liquid_detected = Bit(0x98, 80, datasheet="LiquidDetectionState", doc="Liquid detected")
    corrosion_mitigation_enabled = Bit(0x98, 81, datasheet="EnableCorrosionMitigation",
                                       doc="Disable the port while liquid is detected")
    liquid_detection_enabled = Bit(0x98, 82, datasheet="EnableLiquidDetection", doc="Liquid detection on SBU")

    def __repr__(self) -> str:
        return f"TPS25751(address=0x{self.address:02X})"

    # --- register access ---

    def read_register(self, reg: int) -> bytes:
        """The contents of register ``reg`` (little-endian, as long as the controller reports)."""
        size = REGISTERS[reg].size if reg in REGISTERS else 64
        try:
            data = self.block_read(reg, size)
        except BusError:
            self._check_mode(reg)
            raise
        if not data:
            self._check_mode(reg)
        return data

    def write_register(self, reg: int, data: bytes) -> None:
        """Write the contents of register ``reg``."""
        if reg in REGISTERS and not REGISTERS[reg].writable:
            raise AttributeError(f"register 0x{reg:02X} ({REGISTERS[reg].name}) is read-only")
        try:
            self.block_write(reg, data)
        except BusError:
            self._check_mode(reg)
            raise

    def _check_mode(self, reg: int) -> None:
        if reg in LIMITED_REGISTERS:
            return
        mode = self.mode()
        if mode != APP:
            name = REGISTERS[reg].name if reg in REGISTERS else f"0x{reg:02X}"
            raise ModeError(f"{name} is not available in mode {mode!r}; load a configuration first")

    def _write_field(self, field: Field, raw: int) -> None:
        current = self.read_register(field.reg)
        if not current:
            raise BusError(f"register 0x{field.reg:02X} reads empty")
        self.write_register(field.reg, field.merge(current, raw))

    @classmethod
    def fields(cls) -> dict[str, Field]:
        """All properties, in register order."""
        found: dict[str, Field] = {}
        for klass in reversed(cls.__mro__):
            for name, attr in vars(klass).items():
                if isinstance(attr, Field) and not name.startswith("_"):
                    found[name] = attr
        return dict(sorted(found.items(), key=lambda kv: (kv[1].reg, kv[1].lsb)))

    @classmethod
    def field_infos(cls) -> list[FieldInfo]:
        return [field_info(f) for f in cls.fields().values()]

    def read(self, *names: str) -> dict[str, Any]:
        """Several properties, reading each register once."""
        fields = self.fields()
        regs: dict[int, bytes] = {}
        out: dict[str, Any] = {}
        for name in names:
            f = fields[name]
            if f.reg not in regs:
                regs[f.reg] = self.read_register(f.reg)
            out[name] = f.decode(f.extract(regs[f.reg]))
        return out

    def read_registers(self) -> dict[int, bytes]:
        """Every register of the map (only the limited set outside 'APP ' mode)."""
        regs = REGISTERS if self.mode() == APP else {r: REGISTERS[r] for r in sorted(LIMITED_REGISTERS)}
        return {reg: self.read_register(reg) for reg in regs}

    def dump(self) -> dict[str, Any]:
        """Mode, every property, and the PDO lists, decoded from one read per register."""
        mode = self.mode()
        values: dict[str, Any] = {"mode": mode}
        names = [n for n, f in self.fields().items() if mode == APP or f.reg in LIMITED_REGISTERS]
        values.update(self.read(*names))
        if mode == APP:
            values["source_capabilities"] = self.source_capabilities()
            values["sink_capabilities"] = self.sink_capabilities()
            values["tx_source_capabilities"] = self.tx_source_capabilities()
            values["tx_sink_capabilities"] = self.tx_sink_capabilities()
            c = self.contract()
            values["contract_pdo"] = c.pdo
            values["contract_rdo"] = c.rdo
        return values

    # --- decoded views ---

    def version(self) -> str:
        """The firmware version VVVV.MM.RR."""
        return self.firmware_version

    def status(self) -> PortStatus:
        """Connection, roles, power path and PD state."""
        return PortStatus(**self.read(*(f.name for f in dc_fields(PortStatus))))

    def measure(self) -> Measurements:
        """The ADC results from one read."""
        return Measurements(**self.read(*(f.name for f in dc_fields(Measurements))))

    def read_events(self) -> Event:
        """The latched events (INT_EVENT1); they stay until :meth:`clear_events`."""
        return self.events

    def clear_events(self, events: Event | int | None = None) -> None:
        """Clear ``events`` (all by default) in INT_EVENT1 through INT_CLEAR1."""
        mask = Flags(0x18, 87, 0, Event, datasheet="INT_CLEAR1").flag_mask if events is None else int(events)
        self.write_register(0x18, mask.to_bytes(REGISTERS[0x18].size, "little"))

    def _pdos(self, reg: int, first_bit: int) -> list[Pdo]:
        word = int.from_bytes(self.read_register(reg), "little")
        count = min(word & 7, 7)
        return [decode_pdo(word >> (first_bit + 32 * i) & 0xFFFFFFFF) for i in range(count)]

    def _set_pdos(self, reg: int, first_bit: int, pdos: list[Pdo]) -> None:
        if not 1 <= len(pdos) <= 7:
            raise ValueError(f"1-7 PDOs, not {len(pdos)}")
        current = self.read_register(reg)
        word = int.from_bytes(current, "little")
        word &= ~(((1 << (32 * 7)) - 1) << first_bit) & ~7
        word |= len(pdos)
        for i, pdo in enumerate(pdos):
            word |= pdo.encode() << (first_bit + 32 * i)
        self.write_register(reg, word.to_bytes(len(current), "little"))

    def source_capabilities(self) -> list[Pdo]:
        """The source PDOs last received from the port partner (RX_SOURCE_CAPS)."""
        return self._pdos(0x30, 8)

    def sink_capabilities(self) -> list[Pdo]:
        """The sink PDOs last received from the port partner (RX_SINK_CAPS)."""
        return self._pdos(0x31, 8)

    def tx_source_capabilities(self) -> list[Pdo]:
        """The source PDOs the controller offers (TX_SOURCE_CAPS)."""
        return self._pdos(0x32, 24)

    def set_tx_source_capabilities(self, pdos: list[Pdo]) -> None:
        self._set_pdos(0x32, 24, pdos)

    def tx_sink_capabilities(self) -> list[Pdo]:
        """The sink PDOs the controller reports (TX_SINK_CAPS)."""
        return self._pdos(0x33, 8)

    def set_tx_sink_capabilities(self, pdos: list[Pdo]) -> None:
        """Set the sink PDOs; call :meth:`renegotiate` to request a new contract."""
        self._set_pdos(0x33, 8, pdos)

    def contract(self) -> Contract:
        """The active contract (ACTIVE_PDO_CONTRACT, ACTIVE_RDO_CONTRACT)."""
        pdo = int.from_bytes(self.read_register(0x34), "little") & 0xFFFFFFFF
        rdo = int.from_bytes(self.read_register(0x35), "little")
        return Contract(
            pdo=decode_pdo(pdo) if pdo else None,
            rdo=decode_rdo(rdo & 0xFFFFFFFF),
            partner_rdo=decode_rdo(rdo >> 96 & 0xFFFFFFFF),
        )

    def partner_identity(self) -> list[int]:
        """The VDOs of the partner's Discover Identity response (ID header, cert stat, product, ...)."""
        word = int.from_bytes(self.read_register(0x48), "little")
        return [word >> (8 + 32 * i) & 0xFFFFFFFF for i in range(min(word & 7, 6))]

    # --- 4CC tasks (TRM chapter 4) ---

    def _restart(self, task: str, timeout: float) -> None:
        self.block_write(0x08, task.encode("ascii"))
        deadline = time.monotonic() + timeout
        time.sleep(0.05)
        while True:
            try:
                if self.block_read(0x08, 4) in (b"", b"\0\0\0\0"):
                    return
            except BusError:
                pass  # NAKs while rebooting
            if time.monotonic() > deadline:
                raise TimeoutError(f"no answer within {timeout} s after '{task}'")
            time.sleep(0.05)

    def warm_reset(self, timeout: float = 5.0) -> None:
        """Restart the processor ('Gaid'); the registers return to the configuration's values."""
        self._restart("Gaid", timeout)

    def cold_reset(self, timeout: float = 5.0) -> None:
        """Cold restart through the OTP bootloader ('GAID'): the configuration is loaded again."""
        self._restart("GAID", timeout)

    def system_ready(self) -> None:
        """Enable the sink switch configured to wait for the system ('SRDY')."""
        self.task("SRDY")

    def system_ready_reset(self) -> None:
        """Disable the enabled sink switch ('SRYR')."""
        self.task("SRYR")

    def clear_dead_battery(self) -> None:
        """Clear the dead battery flag ('DBfg'): the controller then runs from VIN_3V3."""
        self.task("DBfg")

    def renegotiate(self) -> None:
        """Re-evaluate AUTO_NEGOTIATE_SINK and request a new contract if needed ('ANeg')."""
        self.task("ANeg", timeout=PD_TASK_TIMEOUT)

    def get_source_capabilities(self) -> list[Pdo]:
        """Ask the partner for its source capabilities ('GSrC') and return them."""
        self.task("GSrC", timeout=PD_TASK_TIMEOUT)
        return self.source_capabilities()

    def get_sink_capabilities(self) -> list[Pdo]:
        """Ask the partner for its sink capabilities ('GSkC') and return them."""
        self.task("GSkC", timeout=PD_TASK_TIMEOUT)
        return self.sink_capabilities()

    def send_source_capabilities(self) -> None:
        """Send TX_SOURCE_CAPS to the partner ('SSrC'), as a source."""
        self.task("SSrC", timeout=PD_TASK_TIMEOUT)

    def swap_to_sink(self) -> None:
        """PR_Swap to sink ('SWSk')."""
        self.task("SWSk", timeout=PD_TASK_TIMEOUT)

    def swap_to_source(self) -> None:
        """PR_Swap to source ('SWSr')."""
        self.task("SWSr", timeout=PD_TASK_TIMEOUT)

    def swap_to_dfp(self) -> None:
        """DR_Swap to DFP ('SWDF')."""
        self.task("SWDF", timeout=PD_TASK_TIMEOUT)

    def swap_to_ufp(self) -> None:
        """DR_Swap to UFP ('SWUF')."""
        self.task("SWUF", timeout=PD_TASK_TIMEOUT)

    def read_message_buffer(self, offset: int = 0, size: int = 62, unlock: bool = False) -> tuple[int, bytes]:
        """Read the Rx message buffer ('MBRd'): (total message size, ``size`` bytes at ``offset``)."""
        if not 0 <= size <= 62:
            raise ValueError(f"MBRd reads 0-62 bytes, not {size}")
        data = bytes([offset & 0xFF, offset >> 8 & 0xFF, size | unlock << 6])
        out = self.run_4cc("MBRd", data, 2 + size, PD_TASK_TIMEOUT)
        return int.from_bytes(out[:2], "little"), out[2 : 2 + size]

    def partner_message(self, message_type: int, category: int = 0, frame: int = 0, payload: bytes = b"") -> bytes:
        """Send a USB PD Get message ('GPPI') and return the partner's response from the Rx buffer.

        ``category`` 0 = control, 1 = data, 2 = extended; ``frame`` 0 = SOP, 1 = SOP', 2 = SOP''.
        """
        header = (frame & 3) << 13 | (len(payload) & 0x1F) << 8 | (category & 3) << 5 | (message_type & 0x1F)
        self.task("GPPI", header.to_bytes(2, "little") + payload, timeout=PD_TASK_TIMEOUT)
        size, out = self.read_message_buffer(0, 62)
        message = bytearray(out[:size])
        while len(message) < size:
            _, more = self.read_message_buffer(len(message), min(62, size - len(message)))
            message += more
        self.read_message_buffer(0, 0, unlock=True)
        return bytes(message)

    def set_gpio(self, gpio: int, high: bool) -> None:
        """Drive a GPIO configured as output ('GPsh' / 'GPsl')."""
        self.task("GPsh" if high else "GPsl", bytes([gpio]))

    def i2c_read(self, target: int, reg: int, length: int) -> bytes:
        """Read up to 10 bytes from ``target`` on the controller's I2Cc bus ('I2Cr').

        The TRM allows 64, but the controller returns only the first 10 bytes and zeros after them
        (seen on hardware); :class:`I2CcDevice` splits longer reads.
        """
        if not 1 <= length <= 10:
            raise ValueError(f"I2Cr reads 1-10 bytes, not {length}")
        return self._i2cc_task("I2Cr", bytes([target & 0x7F, reg, length]), 1 + length)

    def i2c_write(self, target: int, reg: int, payload: bytes) -> None:
        """Queue a write of up to 11 bytes to ``target`` on I2Cc ('I2Cw').

        Success means only that the transaction was queued; read the value back to be sure.
        The length byte counts the register offset as well as the payload: with only the payload
        counted, the controller writes the register offset without the data (seen on hardware).
        """
        if not 1 <= len(payload) <= 11:
            raise ValueError(f"I2Cw writes 1-11 bytes, not {len(payload)}")
        self._i2cc_task("I2Cw", bytes([target & 0x7F, 1 + len(payload), reg, *payload]), 1)

    def _i2cc_task(self, task: str, data: bytes, out_len: int) -> bytes:
        try:
            return self.task(task, data, out_len)
        except TaskError as e:
            if e.result == 3 and (mode := self.mode()) != APP:
                raise ModeError(f"'{task}' is not available in mode {mode!r}; load a configuration first") from e
            raise


def open(bus: int | str | object, address: int = ADDRESS, timeout: float = 1.0) -> TPS25751:  # noqa: A001
    """The TPS25751 at ``address`` on ``bus``."""
    return TPS25751(bus, address, timeout)
