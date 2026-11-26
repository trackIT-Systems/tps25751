"""Event and boot flags as :class:`~enum.IntFlag`; the flag value is the register bit position.

``Event`` covers INT_EVENT1 (0x14), INT_MASK1 (0x16) and INT_CLEAR1 (0x18), which share their
layout: an event latches in INT_EVENT1, pulls I2Ct_IRQ low if enabled in INT_MASK1, and is cleared
by writing it to INT_CLEAR1.
"""

from __future__ import annotations

from enum import IntFlag


class Event(IntFlag):
    """INT_EVENT1 / INT_MASK1 / INT_CLEAR1 (88 bits)."""

    PD_HARD_RESET = 1 << 1
    PLUG_INSERT_OR_REMOVAL = 1 << 3
    POWER_SWAP_COMPLETE = 1 << 4
    DATA_SWAP_COMPLETE = 1 << 5
    OVERCURRENT = 1 << 9
    NEW_CONTRACT_AS_CONSUMER = 1 << 12
    NEW_CONTRACT_AS_PROVIDER = 1 << 13
    SOURCE_CAP_RECEIVED = 1 << 14
    SINK_CAP_RECEIVED = 1 << 15
    POWER_ROLE_SWAP_REQUESTED = 1 << 17
    DATA_ROLE_SWAP_REQUESTED = 1 << 18
    USB_HOST_PRESENT = 1 << 20
    USB_HOST_GONE = 1 << 21
    POWER_PATH_CHANGED = 1 << 23
    POWER_STATUS_UPDATED = 1 << 24
    STATUS_UPDATED = 1 << 26
    PD_STATUS_UPDATED = 1 << 27
    MIDB_RECEIVED = 1 << 29
    CMD1_COMPLETE = 1 << 30
    DEVICE_INCOMPATIBLE = 1 << 32
    CANNOT_PROVIDE = 1 << 33
    CAN_PROVIDE_LATER = 1 << 34
    POWER_EVENT = 1 << 35  # OVP, ILIM or TSD on VBUS
    MISSING_GET_CAP_RESPONSE = 1 << 36
    PROTOCOL_ERROR = 1 << 38
    MESSAGE_DATA_ERROR = 1 << 39
    SINK_TRANSITION_COMPLETED = 1 << 42
    PLUG_EARLY_NOTIFICATION = 1 << 43
    UNABLE_TO_SOURCE = 1 << 46
    DISCOVER_MODE_COMPLETED = 1 << 51
    EXT_DCDC_SINK_SAFE = 1 << 56
    EXT_DCDC_SOURCE_SAFE = 1 << 57
    LIQUID_DETECTION = 1 << 60
    TX_BUFFER_EMPTY = 1 << 65
    MBRD_BUFFER_READY = 1 << 66
    PATCH_LOADED = 1 << 80
    READY_FOR_PATCH = 1 << 81
    I2C_CONTROLLER_NACKED = 1 << 82


class BootFlag(IntFlag):
    """BOOT_FLAGS (0x2D) bits 19:0: how the controller booted and loaded its configuration."""

    PATCH_HEADER_ERROR = 1 << 0
    DEAD_BATTERY = 1 << 2
    EEPROM_PRESENT = 1 << 3
    REGION0_ATTEMPTED = 1 << 4
    REGION1_ATTEMPTED = 1 << 5
    REGION0_INVALID = 1 << 6
    REGION1_INVALID = 1 << 7
    REGION0_EEPROM_ERROR = 1 << 8
    REGION1_EEPROM_ERROR = 1 << 9
    PATCH_DOWNLOAD_ERROR = 1 << 10
    REGION0_CRC_FAIL = 1 << 12
    REGION1_CRC_FAIL = 1 << 13
    SYSTEM_TSD = 1 << 19
