"""USB PD power and request data objects (PDO, RDO), as laid out in the USB PD specification.

A PDO is a 32-bit word; bits 31:30 give its type. Voltages are in V, currents in A, power in W.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class PdoType(IntEnum):
    FIXED = 0
    BATTERY = 1
    VARIABLE = 2
    AUGMENTED = 3


def _get(raw: int, msb: int, lsb: int) -> int:
    return (raw >> lsb) & ((1 << (msb - lsb + 1)) - 1)


def _put(value: float, step: float, msb: int, lsb: int, what: str) -> int:
    raw = round(value / step)
    if not 0 <= raw < 1 << (msb - lsb + 1):
        raise ValueError(f"{what} {value:g} out of range")
    return raw << lsb


@dataclass(frozen=True)
class FixedPdo:
    """Fixed supply: one voltage, up to ``current`` (source: maximum, sink: operational).

    ``suspend_or_higher_capability`` is bit 28 (source: USB suspend supported, sink: higher
    capability); ``extra`` holds bits 24:20 (source: unchunked, EPR, peak current; sink: fast role
    swap current).
    """

    voltage: float
    current: float
    dual_role_power: bool = False
    suspend_or_higher_capability: bool = False
    unconstrained_power: bool = False
    usb_communication: bool = False
    dual_role_data: bool = False
    extra: int = 0

    @property
    def power(self) -> float:
        return round(self.voltage * self.current, 3)

    def encode(self) -> int:
        return (PdoType.FIXED << 30 | self.dual_role_power << 29 | self.suspend_or_higher_capability << 28
                | self.unconstrained_power << 27 | self.usb_communication << 26 | self.dual_role_data << 25
                | (self.extra & 0x1F) << 20 | _put(self.voltage, 0.05, 19, 10, "voltage")
                | _put(self.current, 0.01, 9, 0, "current"))

    def __str__(self) -> str:
        return f"Fixed {self.voltage:g} V {self.current:g} A"


@dataclass(frozen=True)
class VariablePdo:
    """Variable supply (non-battery): a voltage range, up to ``current``."""

    max_voltage: float
    min_voltage: float
    current: float

    def encode(self) -> int:
        return (PdoType.VARIABLE << 30 | _put(self.max_voltage, 0.05, 29, 20, "max_voltage")
                | _put(self.min_voltage, 0.05, 19, 10, "min_voltage") | _put(self.current, 0.01, 9, 0, "current"))

    def __str__(self) -> str:
        return f"Variable {self.min_voltage:g}-{self.max_voltage:g} V {self.current:g} A"


@dataclass(frozen=True)
class BatteryPdo:
    """Battery supply: a voltage range, up to ``power``."""

    max_voltage: float
    min_voltage: float
    power: float

    def encode(self) -> int:
        return (PdoType.BATTERY << 30 | _put(self.max_voltage, 0.05, 29, 20, "max_voltage")
                | _put(self.min_voltage, 0.05, 19, 10, "min_voltage") | _put(self.power, 0.25, 9, 0, "power"))

    def __str__(self) -> str:
        return f"Battery {self.min_voltage:g}-{self.max_voltage:g} V {self.power:g} W"


@dataclass(frozen=True)
class PpsPdo:
    """Programmable power supply (SPR PPS augmented PDO)."""

    max_voltage: float
    min_voltage: float
    current: float
    power_limited: bool = False

    def encode(self) -> int:
        return (PdoType.AUGMENTED << 30 | self.power_limited << 27
                | _put(self.max_voltage, 0.1, 24, 17, "max_voltage")
                | _put(self.min_voltage, 0.1, 15, 8, "min_voltage") | _put(self.current, 0.05, 6, 0, "current"))

    def __str__(self) -> str:
        return f"PPS {self.min_voltage:g}-{self.max_voltage:g} V {self.current:g} A"


@dataclass(frozen=True)
class UnknownPdo:
    """An augmented PDO other than SPR PPS (e.g. EPR AVS), kept raw."""

    raw: int

    def encode(self) -> int:
        return self.raw

    def __str__(self) -> str:
        return f"APDO 0x{self.raw:08X}"


Pdo = FixedPdo | VariablePdo | BatteryPdo | PpsPdo | UnknownPdo


def decode_pdo(raw: int) -> Pdo:
    kind = PdoType(raw >> 30 & 3)
    if kind == PdoType.FIXED:
        return FixedPdo(
            voltage=round(_get(raw, 19, 10) * 0.05, 3),
            current=round(_get(raw, 9, 0) * 0.01, 3),
            dual_role_power=bool(raw >> 29 & 1),
            suspend_or_higher_capability=bool(raw >> 28 & 1),
            unconstrained_power=bool(raw >> 27 & 1),
            usb_communication=bool(raw >> 26 & 1),
            dual_role_data=bool(raw >> 25 & 1),
            extra=_get(raw, 24, 20),
        )
    if kind == PdoType.VARIABLE:
        return VariablePdo(round(_get(raw, 29, 20) * 0.05, 3), round(_get(raw, 19, 10) * 0.05, 3),
                           round(_get(raw, 9, 0) * 0.01, 3))
    if kind == PdoType.BATTERY:
        return BatteryPdo(round(_get(raw, 29, 20) * 0.05, 3), round(_get(raw, 19, 10) * 0.05, 3),
                          round(_get(raw, 9, 0) * 0.25, 3))
    if _get(raw, 29, 28) == 0:
        return PpsPdo(round(_get(raw, 24, 17) * 0.1, 3), round(_get(raw, 15, 8) * 0.1, 3),
                      round(_get(raw, 6, 0) * 0.05, 3), bool(raw >> 27 & 1))
    return UnknownPdo(raw)


@dataclass(frozen=True)
class Rdo:
    """Request data object of a fixed or variable supply contract (currents in A)."""

    object_position: int
    operating_current: float
    max_current: float
    give_back: bool
    capability_mismatch: bool
    usb_communication: bool
    no_usb_suspend: bool
    unchunked: bool
    raw: int

    def __str__(self) -> str:
        return f"PDO {self.object_position}, {self.operating_current:g} A (max {self.max_current:g} A)"


def decode_rdo(raw: int) -> Rdo | None:
    """The RDO, or ``None`` for an all-zero word (no contract)."""
    if not raw:
        return None
    return Rdo(
        object_position=_get(raw, 31, 28),
        operating_current=round(_get(raw, 19, 10) * 0.01, 3),
        max_current=round(_get(raw, 9, 0) * 0.01, 3),
        give_back=bool(raw >> 27 & 1),
        capability_mismatch=bool(raw >> 26 & 1),
        usb_communication=bool(raw >> 25 & 1),
        no_usb_suspend=bool(raw >> 24 & 1),
        unchunked=bool(raw >> 23 & 1),
        raw=raw,
    )
