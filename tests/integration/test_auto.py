"""Auto functions, completion and settling waits, and synchronous-filter activity.

Auto functions choose settings from the applied signal, so these tests check
that each completes without faults and leaves a valid setting, then restore it.
"""

import time

import pytest

from sr830 import (
    LowPassFilterSlope,
    OutputParameter,
    ReserveMode,
    Sensitivity,
    SynchronousFilter,
    TimeConstant,
)
from tests.support import preserve_settings

# Restore input/gain before filters, which avoids clamping against a temporary gain.
GAIN_SETTINGS = (
    "time_constant",
    "lowpass_filter_slope",
    "reserve_mode",
    "sensitivity",
)


def test_auto_gain(instrument):
    with preserve_settings(instrument, *GAIN_SETTINGS):
        instrument.time_constant = TimeConstant.ms_100
        assert instrument.auto_gain_available
        instrument.auto_gain()
        assert instrument.sensitivity in list(Sensitivity)


def test_auto_gain_rejects_long_time_constant(instrument):
    with preserve_settings(instrument, *GAIN_SETTINGS):
        instrument.time_constant = TimeConstant.s_3
        assert not instrument.auto_gain_available
        with pytest.raises(RuntimeError, match="1 second or less"):
            instrument.auto_gain()


def test_auto_reserve(instrument):
    with preserve_settings(instrument, *GAIN_SETTINGS):
        instrument.auto_reserve()
        assert instrument.reserve_mode in list(ReserveMode)


def test_auto_phase(instrument):
    with preserve_settings(instrument, "reference_phase_shift"):
        instrument.auto_phase()
        instrument.wait_until_ready()
        assert -360.0 <= instrument.reference_phase_shift <= 729.99


@pytest.mark.parametrize("parameter", list(OutputParameter))
def test_auto_offset(instrument, parameter):
    previous = instrument.get_output_offset_expand(parameter)
    try:
        instrument.auto_offset(parameter)
        instrument.wait_until_ready()
        offset, expansion = instrument.get_output_offset_expand(parameter)
        assert -105.0 <= offset <= 105.0
        assert expansion == previous[1]
    finally:
        instrument.set_output_offset_expand(parameter, *previous)


def test_wait_until_ready(instrument):
    instrument.wait_until_ready(timeout=5.0)


def test_wait_for_settling_uses_slope_estimate(instrument):
    with preserve_settings(instrument, *GAIN_SETTINGS):
        instrument.lowpass_filter_slope = LowPassFilterSlope.dB_6
        instrument.time_constant = TimeConstant.ms_10
        started = time.monotonic()
        instrument.wait_for_settling()
        # 6 dB/oct settles to 99% in five time constants (manual 3-21).
        assert time.monotonic() - started >= 0.05


@pytest.mark.parametrize("frequency,active", [(100.0, True), (1000.0, False)])
def test_synchronous_filter_activity(internal_reference, frequency, active):
    instrument = internal_reference
    with preserve_settings(instrument, "harmonic", "sync_filter_status"):
        instrument.harmonic = 1
        instrument.reference_frequency = frequency
        instrument.sync_filter_status = SynchronousFilter.BELOW_200_HZ
        assert instrument.synchronous_filter_active is active
