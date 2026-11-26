# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), the versioning follows [Semantic Versioning](https://semver.org/).

## [0.1.0] - unreleased

### Added

- Driver for the TPS25751D and TPS25751S USB PD controllers: every field of the host interface registers as a typed property in SI units, `bool`, `IntEnum` or `IntFlag`; port status, contract, PDO lists, ADC results, events, and a `ModeError` outside 'APP ' mode.
- 4CC tasks: resets, SRDY/SRYR, DBfg, ANeg, capability requests, role swaps, GPPI/MBRd, GPIO control, and any other task through `run_4cc()`.
- I2C passthrough to the controller's I2Cc bus (`I2Cr`/`I2Cw`) as `I2CcDevice`, usable by the `bq2579x` charger driver. Moved here from `bq2579x`.
- Patch bundle loading over I2Ct (PBMs/PBMc/PBMe) and configuration EEPROM access (FLrd/FLad/FLwd/FLvy) with read-back.
- `tps25751` command line tool: `info`, `status`, `contract`, `adc`, `get`, `set`, `dump`, `fields`, `events`, `task`, `reset`, `i2c`, `patch`, `eeprom`, optional JSON output.

### Fixed

- `I2Cw` counts the register offset in its length byte. Before, the controller wrote only the register offset, so writes through `I2CcDevice` (for example from `bq2579x`) had no effect.
- `I2Cr` reads at most 10 bytes. The TRM allows 64, but the controller returns zeros after the tenth byte, so longer reads through `I2CcDevice` (status dumps, the ADC block) came back partly empty. `tps25751 i2c read` splits longer reads too.
