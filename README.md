# tps25751

[![Tests](https://github.com/trackIT-Systems/tps25751/actions/workflows/ci.yml/badge.svg)](https://github.com/trackIT-Systems/tps25751/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

A Python driver and command line tool for the Texas Instruments TPS25751 USB Type-C PD controller, on Linux over I2C. It reads the port and contract state, changes the runtime configuration, runs the 4CC tasks, loads a patch bundle when the controller has no configuration, programs its configuration EEPROM, and passes I2C transactions through to the devices on the controller's own bus (usually a BQ2579x charger).

## Supported chips

| Chip | Power path | |
|---|---|---|
| TPS25751D | internal 20 V / 5 A sink switch (PPHV) | |
| TPS25751S | external switch (PP_EXT gate driver) | |

Both share one host interface (TPS25751 Technical Reference Manual, SLVUCR8B), so `TPS25751` serves both. The I2C target address is 0x20-0x23, set by the ADCINx pins.

## Install

```bash
pip install git+https://github.com/trackIT-Systems/tps25751
```

Python 3.12+, Linux with `/dev/i2c-*` (the only dependency is [smbus2](https://pypi.org/project/smbus2/)).

## Library

```python
import tps25751

tps = tps25751.TPS25751(1)               # bus 1, address 0x20
print(tps.mode())                        # 'APP ', or 'BOOT'/'PTCH' without a configuration
print(tps.boot_flags)                    # BootFlag.EEPROM_PRESENT|REGION0_ATTEMPTED...

st = tps.status()
print(st.connection_state, st.power_role, st.typec_state)
print(tps.contract().pdo)                # Fixed 15 V 3 A
print(tps.source_capabilities())         # what the charger on the other end offers

tps.sink_max_voltage = 15.0              # V (AutoNegMaxVoltage)
tps.sink_auto_max_voltage = False
tps.renegotiate()                        # 'ANeg'
```

- **Properties** have descriptive names; the TRM field name is in each docstring and in `TPS25751.field_infos()` (or `tps25751 fields`). Values are SI units (V, A, W, s), `bool`, an `IntEnum` or an `IntFlag`; writes are range-checked and rounded to the register step.
- **Every access is live**: each register is an independent little-endian block (TI's block protocol with a byte count). Reading a property reads its register, writing does a read-modify-write and keeps the other bits. `read(*names)` reads several properties with one transfer per register.
- **Writes to `GLOBAL_SYSTEM_CONFIG` (0x27) and `PORT_CONFIG` (0x28)** make the port disconnect and reconnect; these fields are marked `disruptive`. Runtime changes last until the next reset, when the configuration's values return.
- **Limited modes**: in 'BOOT' and 'PTCH' only MODE, CMD1, DATA1, the interrupt registers and BOOT_FLAGS answer; other accesses raise `ModeError`.
- **Events** (`read_events()`, `clear_events()`) stay latched in INT_EVENT1 until cleared; `interrupt_mask` selects those that pull I2Ct_IRQ low.
- **PDOs and RDOs** are decoded into `FixedPdo`, `VariablePdo`, `BatteryPdo`, `PpsPdo` and `Rdo`. `set_tx_sink_capabilities()` / `set_tx_source_capabilities()` write the PDOs the controller offers.
- **4CC tasks** have methods: `warm_reset()` / `cold_reset()` ('Gaid'/'GAID'), `system_ready()` ('SRDY'), `clear_dead_battery()` ('DBfg'), `renegotiate()` ('ANeg'), `get_source_capabilities()` ('GSrC'), `swap_to_sink()` and friends, `partner_message()` ('GPPI' + 'MBRd'), `set_gpio()` ('GPsh'/'GPsl'). `run_4cc()` runs any other task and returns DATA1.

### I2C passthrough

```python
import bq2579x

charger = bq2579x.open(tps25751.I2CcDevice(tps, 0x6B))
```

The controller runs single transactions on its I2C controller port (I2Cc) with the 4CC tasks `I2Cr` (up to 10 bytes: the TRM allows 64, but the controller returns zeros after the tenth) and `I2Cw` (up to 11 bytes); `I2CcDevice` splits longer transfers. `I2Cw` only queues the write behind the controller's own transactions, so `I2CcDevice.queued_writes` is true and a driver should read written values back (the `bq2579x` charger driver does).

### Loading a configuration

Without a valid configuration in its EEPROM, the controller stops in 'PTCH' mode (and with a SafeMode ADCINx setting keeps the sink path off). Two ways out, both with the binaries that TI's application customization tool exports:

```python
tps25751.load_patch(tps, open("bundle.bin", "rb").read())   # into RAM, until the next power cycle
tps25751.write_eeprom(tps, open("eeprom.bin", "rb").read()) # into the EEPROM at 0x50, read back
tps25751.verify_eeprom(tps)                                  # 'FLvy' on the header at address 0
```

`load_patch` follows TRM section 5.2: wait for `READY_FOR_PATCH` and 'PTCH', 'PBMs' with the bundle size and a free burst address (default 0x35), the bundle as plain I2C writes to that address, 'PBMc', then wait for 'APP '. A failed load is aborted with 'PBMe'. `write_eeprom` uses 'FLad' and 'FLwd' in 32-byte pages and compares a read-back ('FLrd'); the image is written byte for byte, its layout is not interpreted.

## Command line

```
tps25751 --bus N [--address 0x20] [--json] COMMAND
```

| Command | |
|---|---|
| `info` | mode, boot flags, configuration source, version, events |
| `status` | connection, roles, power path, PD and Type-C state |
| `contract` | active PDO/RDO, received source capabilities, offered sink capabilities |
| `adc` | ADC results (VBUS, LDO_3V3, ADCINx, GPIOs) |
| `get NAME...` | read properties |
| `set NAME VALUE` | write a property: `15`, `15V`, `500mA`, `27W`, an enum name, `on`/`off`; `--yes` for fields that reconnect the port |
| `dump [--raw]` | every property, or the raw registers |
| `fields` | all properties with TRM name, register bits, range (no hardware access) |
| `events [--clear]` | latched events |
| `task 4CC [HEX...] [-n N]` | run any 4CC task, show DATA1 |
| `reset [--cold] --yes` | restart the controller |
| `i2c read TARGET REG N` / `i2c write TARGET REG HEX...` | transaction on the I2Cc bus |
| `patch FILE --yes` | load a patch bundle (BOOT/PTCH mode) |
| `eeprom read ADDRESS N [-o FILE]` / `eeprom write FILE --yes` / `eeprom verify [ADDRESS]` | configuration EEPROM |

```bash
tps25751 --bus 1 info
tps25751 --bus 1 --json contract
tps25751 --bus 1 i2c read 0x6B 0x48 1      # BQ25798 part information: 19
tps25751 --bus 1 eeprom read 0 4096 -o eeprom-backup.bin
```

## Development

```bash
pip install -e ".[dev]"
pytest --cov
```

The tests run against simulated hardware (`tests/fakes.py`): an smbus2 bus with the TPS25751 host interface, its 4CC tasks, the patch burst address, an EEPROM and a charger on I2Cc.

## Credits

The register map and tasks follow the Texas Instruments TPS25751 datasheet (SLVSH93) and Technical Reference Manual (SLVUCR8B); the PDO layouts follow the USB Power Delivery specification. This project is not affiliated with Texas Instruments.
