"""Register read/write checks shared by hardware and simulation."""

from contextlib import contextmanager

import pytest

from sr830 import (
    ErrorFlag,
    LiaStatusBit,
    LiaStatusFlag,
    StandardEventFlag,
    StatusRegister,
    SwitchState,
    TimeConstant,
)
from tests.support import preserve_settings


@pytest.mark.parametrize("register", list(StatusRegister))
def test_enable_register_round_trip(instrument, register):
    previous = instrument.get_enable_register(register)
    try:
        instrument.set_enable_register(register, 0)
        assert instrument.get_enable_register(register) == 0
    finally:
        instrument.set_enable_register(register, previous)


@pytest.mark.parametrize("register", list(StatusRegister))
def test_enable_register_bit_round_trip(instrument, register):
    # Bit forms: "<cmd> i,j" sets bit i to j and "<cmd>? i" queries it (manual 5-20).
    previous = instrument.get_enable_register(register)
    try:
        instrument.set_enable_register(register, 0)
        instrument.set_enable_register(register, SwitchState.ON, decimal=False, bit=2)
        assert instrument.get_enable_register(register, bit=2) == 1
        assert instrument.get_enable_register(register, bit=3) == 0
        assert instrument.get_enable_register(register) == 1 << 2
    finally:
        instrument.set_enable_register(register, previous)


@pytest.mark.parametrize("register", list(StatusRegister))
def test_status_register_read(instrument, register):
    value = instrument.get_status_byte(register)
    assert type(value) is int
    assert 0 <= value <= 255


def test_enable_all_status_bytes(instrument):
    previous = {
        register: instrument.get_enable_register(register)
        for register in StatusRegister
    }
    try:
        instrument.enable_all_status_bytes()
        for register in StatusRegister:
            assert instrument.get_enable_register(register) == 255
    finally:
        for register, value in previous.items():
            instrument.set_enable_register(register, value)


@pytest.mark.parametrize(
    "name,flag_type",
    [
        ("standard_event_status", StandardEventFlag),
        ("error_status", ErrorFlag),
        ("lia_status", LiaStatusFlag),
    ],
)
def test_status_properties_return_register_flags(instrument, name, flag_type):
    assert isinstance(getattr(instrument, name), flag_type)


@contextmanager
def _time_constant_change_latched(instrument):
    # LIAS bit 5 latches only on indirect time-constant changes (manual 5-23).
    # Entering the upper frequency range limits the time constant to 30 s.
    with preserve_settings(instrument, "harmonic", "time_constant"):
        instrument.harmonic = 1
        instrument.reference_frequency = 100.0
        instrument.time_constant = TimeConstant.s_100
        instrument.lia_status  # Discard the range change just made.
        instrument.reference_frequency = 1000.0
        assert instrument.time_constant == TimeConstant.s_30
        yield instrument


def test_direct_time_constant_write_does_not_latch_change(internal_reference):
    instrument = internal_reference
    with preserve_settings(instrument, "time_constant"):
        instrument.lia_status
        current = instrument.time_constant
        instrument.time_constant = (
            TimeConstant.ms_30 if current != TimeConstant.ms_30 else TimeConstant.ms_100
        )
        assert not instrument.lia_status & LiaStatusFlag.TIME_CONSTANT_CHANGED


def test_upper_range_ignores_time_constant_above_30_s(internal_reference):
    instrument = internal_reference
    with preserve_settings(instrument, "harmonic", "time_constant"):
        instrument.harmonic = 1
        instrument.reference_frequency = 1000.0
        instrument.time_constant = TimeConstant.ms_100
        instrument.time_constant = TimeConstant.s_100
        assert instrument.time_constant == TimeConstant.ms_100


def test_lia_status_clears_on_read(internal_reference):
    with _time_constant_change_latched(internal_reference) as instrument:
        status = instrument.lia_status
        assert status & LiaStatusFlag.TIME_CONSTANT_CHANGED
        assert status & LiaStatusFlag.FREQUENCY_RANGE_CHANGED
        assert not instrument.lia_status & LiaStatusFlag.TIME_CONSTANT_CHANGED


def test_status_bit_query_reads_latched_bit(internal_reference):
    with _time_constant_change_latched(internal_reference) as instrument:
        bit = LiaStatusBit.TIME_CONSTANT_CHANGED
        assert instrument.get_status_byte(StatusRegister.LIA_STATUS, bit) == 1
        assert instrument.get_status_byte(StatusRegister.LIA_STATUS, bit) == 0


def test_clear_status_registers(internal_reference):
    with _time_constant_change_latched(internal_reference) as instrument:
        instrument.clear_status_registers()
        assert not instrument.lia_status & LiaStatusFlag.TIME_CONSTANT_CHANGED


def test_serial_poll(instrument):
    try:
        value = instrument.serial_poll()
    except NotImplementedError:
        pytest.skip("This VISA resource does not support native status polling.")
    assert type(value) is int
    assert 0 <= value <= 255
