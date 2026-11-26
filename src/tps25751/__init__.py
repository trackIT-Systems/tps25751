"""Driver for the TI TPS25751 USB PD controller (TPS25751D, TPS25751S) on Linux I2C."""

from .bus import BusError, HostInterface, TaskError
from .device import (
    ADDRESS,
    REGISTERS,
    Contract,
    Measurements,
    ModeError,
    PortStatus,
    TPS25751,
    open,
)
from .eeprom import EepromError, read_eeprom, verify_eeprom, write_eeprom
from .enums import *  # noqa: F403
from .flags import BootFlag, Event
from .i2cc import I2CcDevice
from .patch import PatchError, PatchResult, load_patch
from .pdo import BatteryPdo, FixedPdo, PdoType, PpsPdo, Rdo, UnknownPdo, VariablePdo, decode_pdo, decode_rdo

__version__ = "0.1.0"

__all__ = [
    "ADDRESS",
    "REGISTERS",
    "BatteryPdo",
    "BootFlag",
    "BusError",
    "Contract",
    "EepromError",
    "Event",
    "FixedPdo",
    "HostInterface",
    "I2CcDevice",
    "Measurements",
    "ModeError",
    "PatchError",
    "PatchResult",
    "PdoType",
    "PortStatus",
    "PpsPdo",
    "Rdo",
    "TPS25751",
    "TaskError",
    "UnknownPdo",
    "VariablePdo",
    "decode_pdo",
    "decode_rdo",
    "load_patch",
    "open",
    "read_eeprom",
    "verify_eeprom",
    "write_eeprom",
]
