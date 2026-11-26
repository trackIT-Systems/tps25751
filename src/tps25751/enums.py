"""Enumerations for the choice fields; the values are the register codes (TRM SLVUCR8B, chapter 3)."""

from __future__ import annotations

from enum import IntEnum


# 0x1A STATUS

class ConnectionState(IntEnum):
    """ConnState: details of a connected plug."""

    NONE = 0
    DISABLED = 1
    CORROSION_MITIGATION = 2  # Ra/Ra
    DEBUG_RD_RD = 3
    RA_ONLY = 4  # Ra but no Rd
    DEBUG_RP_RP = 5
    CONNECTED = 6  # no Ra
    CONNECTED_RA = 7


class PlugOrientation(IntEnum):
    """Plug orientation (valid with a connection)."""

    CC1 = 0  # upside-up
    CC2 = 1  # upside-down


class PowerRole(IntEnum):
    """Port role: the CC terminations, and the power role once connected."""

    SINK = 0
    SOURCE = 1


class DataRole(IntEnum):
    """Data role (valid with a connection)."""

    UFP = 0
    DFP = 1


class VbusStatus(IntEnum):
    """VBUS Status: the present state of VBUS."""

    VSAFE0V = 0  # < 0.8 V
    VSAFE5V = 1  # 4.75-5.5 V
    EXPECTED = 2  # within the expected limits
    OTHER = 3


class UsbHost(IntEnum):
    """USB Host Present: USB host attachment status."""

    NONE = 0
    NOT_DATA_CAPABLE = 1
    NOT_PD_CAPABLE = 2
    PRESENT = 3


class LegacyMode(IntEnum):
    """Acting as Legacy: whether the controller acts as a non-PD device."""

    NO = 0
    SINK = 1
    SOURCE = 2
    DEAD_BATTERY_SINK = 3


# 0x26 POWER_PATH_STATUS

class PowerSource(IntEnum):
    """Power Source: what powers the PD controller (VBUS while the dead battery flag is set)."""

    RESERVED = 0
    VIN_3V3 = 1
    VBUS = 2


class Pp3Switch(IntEnum):
    """PP3 Switch: state of the PP_EXT switch."""

    DISABLED = 0
    FAULT = 1
    OUTPUT = 2
    INPUT = 3


class Pp1Switch(IntEnum):
    """PP1 Switch: state of the PP5V switch."""

    DISABLED = 0
    FAULT = 1
    OUTPUT = 2


class CableSwitch(IntEnum):
    """PPCable1 Switch: state of the VCONN switch."""

    DISABLED = 0
    FAULT = 1
    CC1 = 2
    CC2 = 3


# 0x27 GLOBAL_SYSTEM_CONFIG

class RcpThreshold(IntEnum):
    """RCP Threshold on PP_EXT (nominal)."""

    MV_6 = 0
    MV_8 = 1
    MV_10 = 2
    MV_12 = 3


class Pp3Config(IntEnum):
    """PP3 Config: use of the PP_EXT switch."""

    DISABLED = 0
    SOURCE = 1
    SINK = 2
    SINK_WAIT_SRDY = 3
    BIDIRECTIONAL = 4
    BIDIRECTIONAL_WAIT_SRDY = 5


class IlimOvershoot(IntEnum):
    """ILIM Over Shoot: PP5V current limit margin."""

    MA_0 = 0
    MA_100 = 1
    MA_200 = 2
    MA_500 = 3


class Pp1Config(IntEnum):
    """PP1 Config: use of the PP5V switch."""

    DISABLED = 0
    SOURCE = 1


# 0x28 PORT_CONFIG

class ApdoIlimOvershoot(IntEnum):
    """APDO ILIM Over Shoot: current limit above a negotiated variable PDO current."""

    MA_25 = 0
    MA_50 = 1
    MA_75 = 2
    STATIC_2900MA = 3


class ApdoVbusUvp(IntEnum):
    """APDO VBUS UVP Threshold: as a fraction of the negotiated variable PDO voltage."""

    PCT_90 = 0
    PCT_88 = 1
    PCT_92 = 2


class SinkUvpTrip(IntEnum):
    """VBUS Sink UVP Trip HV: disconnect at (1 - x) times the minimal expected VBUS."""

    PCT_5 = 0
    PCT_10 = 1
    PCT_15 = 2
    PCT_20 = 3
    PCT_25 = 4
    PCT_30 = 5
    PCT_40 = 6
    PCT_50 = 7


class Pp5vOvp(IntEnum):
    """OVP for PP5V: VBUS over-voltage threshold while sourcing from PP5V."""

    V_5_25 = 0
    V_5_5 = 1
    V_5_8 = 2
    V_6_1 = 3


class VbusOvpUsage(IntEnum):
    """VBUS OVP Usage: OVP trip point."""

    SLEW_0_41_V_PER_MS = 0
    PCT_105 = 1
    PCT_111 = 2
    SLEW_3_39_V_PER_MS = 3


class Usb3Rate(IntEnum):
    """USB3 Rate."""

    NONE = 0
    GEN1 = 1
    GEN2 = 2


class TypeCOption(IntEnum):
    """TypeC Support Options: optional Type-C states."""

    NONE = 0
    TRY_SRC = 1
    TRY_SNK = 2


class TypeCStateMachine(IntEnum):
    """TypeC State machine: the default Type-C state machine."""

    SINK = 0
    SOURCE = 1
    DRP = 2
    DISABLED = 3


# 0x29 PORT_CONTROL

class ChargerDetect(IntEnum):
    """Charger Detect Enable: legacy chargers to detect."""

    NONE = 0
    BC12 = 1
    PROPRIETARY = 2
    BC12_AND_PROPRIETARY = 3


class ChargerAdvertise(IntEnum):
    """Charger Advertise Enable: legacy charger to emulate."""

    SDP = 0
    CDP = 1
    DCP = 2
    DCP_AUTO_1 = 5  # 2.7 V and DCP
    DCP_AUTO_2 = 6  # 1.2 V, 2.7 V and DCP


class TypeCCurrent(IntEnum):
    """TypeC Current: Type-C current advertisement as a source."""

    DEFAULT = 0
    A_1_5 = 1
    A_3_0 = 2


# 0x2D BOOT_FLAGS

class PatchConfigSource(IntEnum):
    """Patch Config Source: where the loaded configuration came from."""

    NONE = 0
    EEPROM = 5
    I2C = 6


# 0x37 AUTONEGOTIATE_SINK

class PpsRequestInterval(IntEnum):
    """PPS Request Interval: how often a PPS request is repeated."""

    S_8 = 0
    S_4 = 1
    S_2 = 2
    S_1 = 3


class RdoPriority(IntEnum):
    """Auto Neg RDO Priority: tie-breaker between PDOs of equal power and type."""

    HIGHER_VOLTAGE = 0
    LOWER_VOLTAGE = 1


# 0x3F POWER_STATUS

class ChargerAdvertiseStatus(IntEnum):
    """Charger Advertise Status."""

    NOT_RUN = 0
    IN_PROGRESS = 1
    COMPLETE = 2


class ChargerDetectStatus(IntEnum):
    """Charger Detect Status."""

    NOT_RUN = 0
    IN_PROGRESS = 1
    NONE = 2
    SDP = 3
    CDP = 4
    DCP = 5
    DIVIDER1_DCP = 6
    DIVIDER2_DCP = 7
    DIVIDER3_DCP = 8
    DCP_1_2V = 9


class ConnectionCurrent(IntEnum):
    """TypeC Current (POWER_STATUS): the current of the connection."""

    DEFAULT = 0
    A_1_5 = 1
    A_3_0 = 2
    PD_CONTRACT = 3


# 0x40 PD_STATUS

class HardResetReason(IntEnum):
    """Hard Reset Details."""

    NONE = 0x00
    PORT_PARTNER = 0x01
    HOST = 0x02
    DR_SWAP_IN_ACTIVE_MODE = 0x03
    SOURCE_SETTLE_HIGH_TO_LOW = 0x04
    NO_RESPONSE_TO_HARD_RESET = 0x05
    NO_ACCEPT_FOR_SOFT_RESET = 0x06
    NO_ACCEPT_FOR_REQUEST = 0x07
    NO_PS_RDY = 0x08
    NO_SOURCE_CAPABILITIES = 0x09
    SOFT_RESET_RETRIES = 0x0A
    INVALID_CONTRACT_AFTER_WAIT_OR_REJECT = 0x0C
    NO_REQUEST = 0x0D
    NO_VCONN_PS_RDY = 0x0E
    SOURCE_SETTLE_LOW_TO_HIGH = 0x0F
    UNEXPECTED_MESSAGE = 0x11
    VCONN_RECOVERY = 0x12


class SoftResetReason(IntEnum):
    """Soft Reset Details."""

    NONE = 0x00
    PORT_PARTNER = 0x01
    INVALID_SOURCE_CAPABILITIES = 0x04
    RETRIES_EXHAUSTED = 0x05
    UNEXPECTED_ACCEPT = 0x06
    UNEXPECTED_CONTROL = 0x07
    UNEXPECTED_GET_SINK_CAP = 0x08
    UNEXPECTED_GET_SOURCE_CAP = 0x09
    UNEXPECTED_GOTO_MIN = 0x0A
    UNEXPECTED_PS_RDY = 0x0B
    UNEXPECTED_PING = 0x0C
    UNEXPECTED_REJECT = 0x0D
    UNEXPECTED_REQUEST = 0x0E
    UNEXPECTED_SINK_CAPABILITIES = 0x0F
    UNEXPECTED_SOURCE_CAPABILITIES = 0x10
    UNEXPECTED_SWAP = 0x11
    UNEXPECTED_WAIT = 0x12
    UNKNOWN_CONTROL = 0x13
    UNKNOWN_DATA = 0x14
    SOP_PRIME = 0x15
    SOP_DOUBLE_PRIME = 0x16
    UNEXPECTED_EXTENDED = 0x17
    UNKNOWN_EXTENDED = 0x18
    UNEXPECTED_DATA = 0x19
    UNEXPECTED_NOT_SUPPORTED = 0x1A
    UNEXPECTED_GET_STATUS = 0x1B


class PortType(IntEnum):
    """Port Type: the present Type-C power role."""

    SINK_SOURCE = 0
    SINK = 1
    SOURCE = 2
    SOURCE_SINK = 3


class CcPullup(IntEnum):
    """CC Pullup: the source's pull-up seen in CC pull-down mode."""

    NONE = 0
    DEFAULT = 1
    A_1_5 = 2  # SinkTxNG
    A_3_0 = 3  # SinkTxOK


# 0x48 RX_IDENTITY_SOP

class IdentityResponse(IntEnum):
    """Response Type of the SOP Discover Identity request."""

    PENDING = 0
    ACK = 1
    NAK = 2
    BUSY = 3


# 0x69 TYPE_C_STATE

class TypeCState(IntEnum):
    """TypeC Port State: the Type-C state machine."""

    DISABLED = 0x00
    ERROR_RECOVERY = 0x05
    UNATTACHED_ACCESSORY = 0x24
    ATTACH_WAIT_ACCESSORY = 0x2B
    TRY_SRC = 0x45
    TRY_WAIT_SNK = 0x4E
    TRY_SNK = 0x4F
    TRY_WAIT_SRC = 0x50
    ATTACHED_SRC = 0x60
    ATTACHED_SNK = 0x61
    AUDIO_ACCESSORY = 0x62
    DEBUG_ACCESSORY = 0x63
    ATTACH_WAIT_SRC = 0x64
    ATTACH_WAIT_SNK = 0x65
    UNATTACHED_SNK = 0x66
    UNATTACHED_SRC = 0x67


class CcPinState(IntEnum):
    """CC1/CC2 Pin State."""

    OPEN = 0
    RA = 1  # source only
    RD = 2  # source only
    RP_DEFAULT = 3  # sink only
    RP_1_5A = 4  # sink only
    RP_3_0A = 5  # sink only


class PdCcPin(IntEnum):
    """CC Pin for PD: the CC pin used for USB PD."""

    NONE = 0
    CC1 = 1
    CC2 = 2


# 0x70 SLEEP_CONTROL

class SleepTime(IntEnum):
    """Sleep Time: idle time before sleeping."""

    MS_100 = 1
    MS_1000 = 2


# 0x7A TX_PPS_SDB

class PpsTemperature(IntEnum):
    """PTF: present temperature flag of the PPS status."""

    NOT_SUPPORTED = 0
    NORMAL = 1
    WARNING = 2
    OVER_TEMPERATURE = 3


# 0x32 TX_SOURCE_CAPS

class PowerPath(IntEnum):
    """Power Path for PDO 1."""

    PP5V = 0
    PP_EXT = 2
