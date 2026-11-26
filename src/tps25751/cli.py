"""Command line interface: ``tps25751 --bus N COMMAND``."""

from __future__ import annotations

import argparse
import enum
import json
import re
import sys
from typing import Any

from . import __version__
from .device import ADDRESS, APP, REGISTERS, TPS25751
from .eeprom import read_eeprom, verify_eeprom, write_eeprom
from .fields import Field, Number
from .i2cc import I2CcDevice
from .patch import BURST_ADDRESS, load_patch
from .pdo import Rdo

UNIT_SCALE = {"m": 1e-3, "": 1.0}
_QUANTITY = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+))\s*(m?)(V|A|W|S)?\s*$", re.IGNORECASE)


def parse_int(text: str) -> int:
    return int(text, 0)


def parse_hex(text: str) -> bytes:
    """Hex bytes: ``01 02``, ``0x01,0x02`` or ``0102``."""
    parts = text.replace(",", " ").split()
    if len(parts) == 1 and not parts[0].lower().startswith("0x"):
        return bytes.fromhex(parts[0])
    return bytes(int(p, 16) for p in parts)


def parse_quantity(text: str, unit: str) -> float:
    """A number with an optional unit and ``m`` prefix: ``9``, ``9V``, ``500mA``, ``27W``, ``2s``."""
    m = _QUANTITY.match(text)
    if not m:
        raise ValueError(f"not a number: {text!r}")
    number, prefix, given = m.groups()
    if given:
        if given.upper() != unit.upper():
            raise ValueError(f"expected a value in {unit}, got {text!r}")
    elif prefix:
        raise ValueError(f"not a number: {text!r}")
    return float(number) * UNIT_SCALE[prefix.lower()]


def bus_arg(text: str) -> int | str:
    return int(text) if text.isdigit() else text


def to_plain(value: Any) -> Any:
    """A JSON-friendly form: enums by name, flags as lists of names, PDOs as text."""
    if isinstance(value, enum.IntFlag):
        return [m.name for m in type(value) if m in value and m.value]
    if isinstance(value, enum.Enum):
        return value.name
    if isinstance(value, bytes):
        return value.hex(" ")
    if isinstance(value, list):
        return [to_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: to_plain(v) for k, v in value.items()}
    if value is not None and not isinstance(value, (bool, int, float, str)):
        return str(value)
    return value


def to_text(value: Any, field: Field | None = None) -> str:
    if isinstance(value, enum.IntFlag):
        names = to_plain(value)
        return ", ".join(names) if names else "-"
    if isinstance(value, enum.Enum):
        return value.name
    if isinstance(value, float) and isinstance(field, Number):
        return f"{value:g} {field.unit}"
    if isinstance(value, list):
        return "; ".join(str(v) for v in value) if value else "-"
    if isinstance(value, bytes):
        return value.hex(" ")
    if value is None:
        return "-"
    return str(value)


def emit(args, data: dict[str, Any], fields: dict[str, Field] | None = None) -> None:
    if args.json:
        print(json.dumps({k: to_plain(v) for k, v in data.items()}, indent=2, ensure_ascii=False))
        return
    width = max((len(k) for k in data), default=0)
    for k, v in data.items():
        print(f"{k:<{width}}  {to_text(v, (fields or {}).get(k))}")


def progress_bar(args, what: str):
    if args.json or not sys.stderr.isatty():
        return None

    def show(done: int, total: int) -> None:
        print(f"\r{what}: {done}/{total} bytes", end="\n" if done >= total else "", file=sys.stderr, flush=True)

    return show


def require_yes(args, what: str) -> None:
    if not args.yes:
        raise SystemExit(f"tps25751: {what}; add --yes")


def cmd_info(args, tps: TPS25751) -> None:
    mode = tps.mode()
    data: dict[str, Any] = {"mode": mode}
    data.update(tps.read("boot_flags", "patch_config_source", "revision_id"))
    if mode == APP:
        data.update(tps.read("firmware_version", "customer_use"))
    data["events"] = tps.read_events()
    emit(args, data)


def cmd_status(args, tps: TPS25751) -> None:
    data: dict[str, Any] = {"mode": tps.mode()}
    data.update(tps.status().as_dict())
    data["events"] = tps.read_events()
    emit(args, data)


def cmd_contract(args, tps: TPS25751) -> None:
    c = tps.contract()
    data: dict[str, Any] = {
        "pdo": c.pdo,
        "rdo": c.rdo,
        "partner_rdo": c.partner_rdo,
        "source_capabilities": tps.source_capabilities(),
        "tx_sink_capabilities": tps.tx_sink_capabilities(),
    }
    if args.json:
        for key in ("rdo", "partner_rdo"):
            if isinstance(data[key], Rdo):
                data[key] = {k: v for k, v in vars(data[key]).items()}
    emit(args, data)


def cmd_adc(args, tps: TPS25751) -> None:
    emit(args, tps.measure().as_dict(), tps.fields())


def _field(name: str) -> Field:
    fields = TPS25751.fields()
    if name not in fields:
        raise SystemExit(f"tps25751: no property {name!r} (see 'tps25751 fields')")
    return fields[name]


def cmd_get(args, tps: TPS25751) -> None:
    fields = {n: _field(n) for n in args.names}
    emit(args, tps.read(*fields), fields)


def cmd_set(args, tps: TPS25751) -> None:
    field = _field(args.name)
    if field.readonly:
        raise SystemExit(f"tps25751: {args.name} is read-only")
    if field.disruptive:
        require_yes(args, f"writing {args.name} makes the port disconnect and reconnect")
    value: Any = parse_quantity(args.value, field.unit) if isinstance(field, Number) else args.value
    old = getattr(tps, args.name)
    setattr(tps, args.name, value)
    print(f"tps25751: {args.name} was {to_text(old, field)}", file=sys.stderr)
    emit(args, {args.name: getattr(tps, args.name)}, {args.name: field})


def cmd_dump(args, tps: TPS25751) -> None:
    if args.raw:
        regs = tps.read_registers()
        if args.json:
            print(json.dumps({f"0x{r:02X}": d.hex(" ") for r, d in regs.items()}, indent=2))
        else:
            for r, d in regs.items():
                print(f"{r:02X} {REGISTERS[r].name:<24} {d.hex(' ')}")
        return
    emit(args, tps.dump(), tps.fields())


def cmd_fields(args, tps: TPS25751 | None) -> None:
    infos = TPS25751.field_infos()
    if args.json:
        print(json.dumps([i.__dict__ for i in infos], indent=2, ensure_ascii=False))
        return
    for i in infos:
        rw = "rw" if i.writable else "r "
        note = " (reconnects)" if i.disruptive else ""
        print(f"{i.name:<32} {rw} 0x{i.reg:02X}[{i.bits}] {i.datasheet:<36} {i.range}{note}")


def cmd_events(args, tps: TPS25751) -> None:
    events = tps.read_events()
    if args.clear:
        tps.clear_events()
    emit(args, {"events": events})


def cmd_task(args, tps: TPS25751) -> None:
    data = b"".join(parse_hex(h) for h in args.data)
    out = tps.run_4cc(args.name, data, args.length)
    emit(args, {"data1": out})


def cmd_reset(args, tps: TPS25751) -> None:
    require_yes(args, "a reset restarts the PD controller and interrupts USB power")
    if args.cold:
        tps.cold_reset()
    else:
        tps.warm_reset()
    emit(args, {"mode": tps.mode()})


def cmd_i2c(args, tps: TPS25751) -> None:
    if args.op == "read":
        if len(args.values) != 1:
            raise SystemExit("tps25751: i2c read TARGET REG LENGTH")
        emit(args, {"data": I2CcDevice(tps, args.target).read(args.reg, parse_int(args.values[0]))})
    else:
        payload = b"".join(parse_hex(v) for v in args.values)
        tps.i2c_write(args.target, args.reg, payload)
        emit(args, {"queued": payload})


def cmd_patch(args, tps: TPS25751) -> None:
    with open(args.file, "rb") as f:
        bundle = f.read()
    require_yes(args, f"this loads {len(bundle)} bytes as patch bundle into the PD controller")
    result = load_patch(tps, bundle, burst_address=args.burst_address, progress=progress_bar(args, "patch"))
    emit(args, {"mode": tps.mode(), "result": result.describe()})


def cmd_eeprom(args, tps: TPS25751) -> None:
    if args.op == "read":
        data = read_eeprom(tps, args.start, args.length, progress=progress_bar(args, "read"))
        if args.output:
            with open(args.output, "wb") as f:
                f.write(data)
            emit(args, {"written": args.output, "bytes": len(data)})
        else:
            emit(args, {"data": data})
    elif args.op == "write":
        with open(args.file, "rb") as f:
            image = f.read()
        require_yes(args, f"this overwrites {len(image)} bytes of the configuration EEPROM")
        write_eeprom(tps, image, args.start, verify=not args.no_verify, progress=progress_bar(args, "write"))
        emit(args, {"written": len(image), "valid": verify_eeprom(tps, args.start)})
    else:
        emit(args, {"valid": verify_eeprom(tps, args.start)})


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tps25751", description="TI TPS25751 USB PD controller tool")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("-b", "--bus", type=bus_arg, help="I2C bus of the PD controller (number or /dev path)")
    p.add_argument("-a", "--address", type=parse_int, default=ADDRESS, help="target address (default 0x20)")
    p.add_argument("--json", action="store_true", help="JSON output")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("info", help="mode, boot flags, version").set_defaults(func=cmd_info)
    sub.add_parser("status", help="connection, roles, power path, PD state").set_defaults(func=cmd_status)
    sub.add_parser("contract", help="active contract and received source capabilities").set_defaults(func=cmd_contract)
    sub.add_parser("adc", help="ADC results").set_defaults(func=cmd_adc)
    s = sub.add_parser("get", help="read properties")
    s.add_argument("names", nargs="+", metavar="NAME")
    s.set_defaults(func=cmd_get)
    s = sub.add_parser("set", help="write a property (e.g. sink_max_voltage 15V)")
    s.add_argument("name")
    s.add_argument("value")
    s.add_argument("--yes", action="store_true", help="confirm a write that reconnects the port")
    s.set_defaults(func=cmd_set)
    s = sub.add_parser("dump", help="all registers, decoded")
    s.add_argument("--raw", action="store_true", help="raw register bytes")
    s.set_defaults(func=cmd_dump)
    sub.add_parser("fields", help="list the properties (no hardware access)").set_defaults(func=cmd_fields)
    s = sub.add_parser("events", help="latched events (INT_EVENT1)")
    s.add_argument("--clear", action="store_true", help="clear them after reading")
    s.set_defaults(func=cmd_events)
    s = sub.add_parser("task", help="run a 4CC task and show DATA1")
    s.add_argument("name", metavar="4CC")
    s.add_argument("data", nargs="*", metavar="HEX", help="DATA1 input bytes")
    s.add_argument("-n", "--length", type=parse_int, default=16, help="DATA1 bytes to show (default 16)")
    s.set_defaults(func=cmd_task)
    s = sub.add_parser("reset", help="restart the PD controller ('Gaid', or 'GAID' with --cold)")
    s.add_argument("--cold", action="store_true")
    s.add_argument("--yes", action="store_true")
    s.set_defaults(func=cmd_reset)
    s = sub.add_parser("i2c", help="transaction on the controller's I2Cc bus (I2Cr / I2Cw)")
    s.add_argument("op", choices=["read", "write"])
    s.add_argument("target", type=parse_int)
    s.add_argument("reg", type=parse_int)
    s.add_argument("values", nargs="+", metavar="LENGTH|HEX")
    s.set_defaults(func=cmd_i2c)
    s = sub.add_parser("patch", help="load a patch bundle over I2Ct (BOOT/PTCH mode only)")
    s.add_argument("file")
    s.add_argument("--burst-address", type=parse_int, default=BURST_ADDRESS,
                   help=f"free I2C address for the bundle data (default 0x{BURST_ADDRESS:02X})")
    s.add_argument("--yes", action="store_true")
    s.set_defaults(func=cmd_patch)
    s = sub.add_parser("eeprom", help="read, write or check the configuration EEPROM")
    esub = s.add_subparsers(dest="op", required=True)
    e = esub.add_parser("read")
    e.add_argument("start", type=parse_int, metavar="ADDRESS")
    e.add_argument("length", type=parse_int)
    e.add_argument("-o", "--output", help="write the bytes to this file")
    e = esub.add_parser("write")
    e.add_argument("file")
    e.add_argument("--start", type=parse_int, default=0, metavar="ADDRESS", help="EEPROM address (default 0)")
    e.add_argument("--no-verify", action="store_true", help="skip the read-back")
    e.add_argument("--yes", action="store_true")
    e = esub.add_parser("verify", help="check the header at ADDRESS ('FLvy')")
    e.add_argument("start", type=parse_int, nargs="?", default=0, metavar="ADDRESS")
    s.set_defaults(func=cmd_eeprom)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "fields":
            args.func(args, None)
            return 0
        if args.bus is None:
            raise SystemExit("tps25751: give --bus")
        with TPS25751(args.bus, args.address) as tps:
            args.func(args, tps)
    except (OSError, ValueError, TypeError, AttributeError) as e:
        print(f"tps25751: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
