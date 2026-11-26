"""Descriptors that turn bit fields of the TPS25751 registers into typed properties.

Every register is a little-endian block of its own (1-64 bytes), so a field is a bit range
``msb..lsb`` of the whole register as one integer. A field reads its register live on every access;
writes are read-modify-write and keep the other bits. Values are SI units (V, A, W, s),
:class:`bool`, an :class:`~enum.IntEnum`, :class:`str` or :class:`bytes`.
"""

from __future__ import annotations

import enum
import math
from dataclasses import dataclass
from typing import Any


class Field:
    """Bits ``msb..lsb`` of register ``reg``."""

    kind = "field"

    def __init__(
        self,
        reg: int,
        msb: int,
        lsb: int | None = None,
        *,
        datasheet: str,
        readonly: bool = False,
        disruptive: bool = False,
        doc: str = "",
    ):
        self.reg = reg
        self.msb = msb
        self.lsb = msb if lsb is None else lsb
        self.datasheet = datasheet
        self.readonly = readonly
        self.disruptive = disruptive  # a write makes the port disconnect and reconnect
        self.doc = doc
        self.name = ""
        self.__doc__ = f"{doc} ({datasheet}, 0x{reg:02X}[{self.bits}])"

    def __set_name__(self, owner: type, name: str) -> None:
        self.name = name

    @property
    def width(self) -> int:
        return self.msb - self.lsb + 1

    @property
    def mask(self) -> int:
        return ((1 << self.width) - 1) << self.lsb

    @property
    def bits(self) -> str:
        return str(self.msb) if self.msb == self.lsb else f"{self.msb}:{self.lsb}"

    def extract(self, data: bytes) -> int:
        """The raw field value from the register contents."""
        return (int.from_bytes(data, "little") & self.mask) >> self.lsb

    def merge(self, current: bytes, raw: int) -> bytes:
        """The register contents with the field set to ``raw`` and every other bit kept."""
        word = int.from_bytes(current, "little")
        word = (word & ~self.mask) | ((raw << self.lsb) & self.mask)
        return word.to_bytes(len(current), "little")

    def decode(self, raw: int) -> Any:
        return raw

    def encode(self, value: Any) -> int:
        if isinstance(value, str):
            value = int(value, 0)
        value = int(value)
        if not 0 <= value < 1 << self.width:
            raise ValueError(f"{self.name} takes {self.describe()}, not {value}")
        return value

    def describe(self) -> str:
        """The value range, for listings."""
        return f"0-{(1 << self.width) - 1}"

    def __get__(self, obj, owner=None):
        if obj is None:
            return self
        return self.decode(self.extract(obj.read_register(self.reg)))

    def __set__(self, obj, value) -> None:
        if self.readonly:
            raise AttributeError(f"{self.name} ({self.datasheet}) is read-only")
        obj._write_field(self, self.encode(value))


class Number(Field):
    """A number: ``value = raw * step``, in ``unit``, writable between ``min`` and ``max``."""

    kind = "number"

    def __init__(self, reg: int, msb: int, lsb: int, *, step: float, unit: str,
                 min: float | None = None, max: float | None = None, **kw):
        super().__init__(reg, msb, lsb, **kw)
        self.step = step
        self.unit = unit
        self.min = 0.0 if min is None else min
        self.max = ((1 << self.width) - 1) * step if max is None else max

    def decode(self, raw: int) -> float:
        return round(raw * self.step, 6)

    def encode(self, value: float) -> int:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or math.isnan(value):
            raise TypeError(f"{self.name} takes a number in {self.unit}, not {value!r}")
        eps = self.step / 1000
        if not self.min - eps <= value <= self.max + eps:
            raise ValueError(f"{self.name} must be {self.describe()}, not {value:g} {self.unit}")
        return round(value / self.step)

    def describe(self) -> str:
        return f"{self.min:g}-{self.max:g} {self.unit} in steps of {self.step:g}"


class Choice(Field):
    """One of the values of an :class:`~enum.IntEnum`."""

    kind = "choice"

    def __init__(self, reg: int, msb: int, lsb: int, enum_cls: type[enum.IntEnum], **kw):
        super().__init__(reg, msb, lsb, **kw)
        self.enum = enum_cls

    def decode(self, raw: int) -> enum.IntEnum | int:
        try:
            return self.enum(raw)
        except ValueError:
            return raw  # a reserved code

    def encode(self, value: Any) -> int:
        if isinstance(value, str):
            try:
                value = self.enum[value.strip().upper()]
            except KeyError:
                raise ValueError(f"{self.name} must be one of {self.describe()}, not {value!r}") from None
        elif isinstance(value, enum.IntEnum) and not isinstance(value, self.enum):
            raise TypeError(f"{self.name} takes a {self.enum.__name__}, not a {type(value).__name__}")
        try:
            return int(self.enum(value))
        except ValueError:
            raise ValueError(f"{self.name} must be one of {self.describe()}, not {value!r}") from None

    def describe(self) -> str:
        return ", ".join(m.name for m in self.enum)


class Bit(Field):
    """A single bit as :class:`bool`."""

    kind = "bit"

    def __init__(self, reg: int, bit: int, **kw):
        super().__init__(reg, bit, bit, **kw)

    def decode(self, raw: int) -> bool:
        return bool(raw)

    def encode(self, value: Any) -> int:
        if isinstance(value, str):
            v = value.strip().lower()
            if v in ("1", "true", "on", "yes", "enable", "enabled"):
                return 1
            if v in ("0", "false", "off", "no", "disable", "disabled"):
                return 0
            raise ValueError(f"{self.name} takes true or false, not {value!r}")
        return 1 if value else 0

    def describe(self) -> str:
        return "true, false"


class Flags(Field):
    """Bits ``msb..lsb`` as an :class:`~enum.IntFlag`; flag bit ``n`` is register bit ``lsb + n``."""

    kind = "flags"

    def __init__(self, reg: int, msb: int, lsb: int, flag_cls: type[enum.IntFlag], **kw):
        super().__init__(reg, msb, lsb, **kw)
        self.flag_cls = flag_cls

    @property
    def flag_mask(self) -> int:
        mask = 0
        for m in self.flag_cls:
            mask |= m.value
        return mask

    def decode(self, raw: int) -> enum.IntFlag:
        return self.flag_cls(raw & self.flag_mask)

    def encode(self, value: Any) -> int:
        if isinstance(value, str):
            flags = self.flag_cls(0)
            for name in filter(None, (n.strip().upper() for n in value.replace("|", ",").split(","))):
                try:
                    flags |= self.flag_cls[name]
                except KeyError:
                    raise ValueError(f"{self.name}: unknown flag {name!r}") from None
            value = flags
        return int(value) & self.flag_mask

    def describe(self) -> str:
        return " | ".join(m.name for m in self.flag_cls)


class Text(Field):
    """Bytes of the register as ASCII text (read-only)."""

    kind = "text"

    def __init__(self, reg: int, msb: int, lsb: int, **kw):
        super().__init__(reg, msb, lsb, readonly=True, **kw)

    def decode(self, raw: int) -> str:
        return raw.to_bytes(self.width // 8, "little").decode("ascii", errors="replace")

    def describe(self) -> str:
        return f"{self.width // 8} characters"


class Raw(Field):
    """Bytes of the register, little-endian, as :class:`bytes` (read-only)."""

    kind = "bytes"

    def __init__(self, reg: int, msb: int, lsb: int, **kw):
        super().__init__(reg, msb, lsb, readonly=True, **kw)

    def decode(self, raw: int) -> bytes:
        return raw.to_bytes(self.width // 8, "little")

    def describe(self) -> str:
        return f"{self.width // 8} bytes"


@dataclass(frozen=True)
class FieldInfo:
    """Metadata of one property, for listings and documentation."""

    name: str
    datasheet: str
    reg: int
    bits: str
    kind: str
    unit: str
    range: str
    writable: bool
    disruptive: bool
    doc: str


def field_info(field: Field) -> FieldInfo:
    return FieldInfo(
        name=field.name,
        datasheet=field.datasheet,
        reg=field.reg,
        bits=field.bits,
        kind=field.kind,
        unit=getattr(field, "unit", ""),
        range=field.describe(),
        writable=not field.readonly,
        disruptive=field.disruptive,
        doc=field.doc,
    )
