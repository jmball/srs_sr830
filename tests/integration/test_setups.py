"""Saved setups and reset, using setting buffer 9 on hardware and simulation.

Setting buffer 9 is overwritten by these tests. Reset runs on hardware only
with --allow-reset because factory defaults apply until the setup is recalled.
"""

import pytest

from sr830 import (
    AuxiliaryChannel,
    Channel,
    OutputParameter,
    ReferenceSource,
    Sensitivity,
    TimeConstant,
)
from tests.support import preserve_settings

SETUP_BUFFER = 9

# Lock-in settings stored in a setup (manual 5-10). Interface parameters are not
# recalled by RSET, so they are preserved separately.
SETUP_PROPERTIES = (
    "reference_phase_shift",
    "reference_source",
    "harmonic",
    "sine_amplitude",
    "reference_trigger",
    "input_configuration",
    "input_shield_grounding",
    "input_coupling",
    "line_notch_filter_status",
    "sensitivity",
    "reserve_mode",
    "time_constant",
    "lowpass_filter_slope",
    "sync_filter_status",
    "key_click_state",
    "alarm_status",
    "sample_rate",
    "end_of_buffer_mode",
    "trigger_start_mode",
)
INTERFACE_PROPERTIES = ("local_mode", "gpib_override_remote")


def _snapshot(instrument):
    state = {name: getattr(instrument, name) for name in SETUP_PROPERTIES}
    if state["reference_source"] == ReferenceSource.INTERNAL:
        # External mode reports the measured frequency rather than a setting.
        state["reference_frequency"] = instrument.reference_frequency
    state["displays"] = [instrument.get_display(channel) for channel in Channel]
    state["front_outputs"] = [instrument.get_front_output(c) for c in Channel]
    state["offsets"] = [
        instrument.get_output_offset_expand(parameter) for parameter in OutputParameter
    ]
    state["aux_outputs"] = [
        instrument.get_aux_out(channel) for channel in AuxiliaryChannel
    ]
    return state


# Restoration order: the reference must be set before frequency-dependent
# settings, and gain/reserve/slope before the time constant they can limit.
_RESTORE_FIRST = ("reference_source", "reference_frequency", "harmonic")
_RESTORE_LAST = ("lowpass_filter_slope", "time_constant")


def _restore(instrument, state):
    """Write a snapshot back through the public setters."""
    middle = [
        name for name in SETUP_PROPERTIES if name not in _RESTORE_FIRST + _RESTORE_LAST
    ]
    for name in (*_RESTORE_FIRST, *middle, *_RESTORE_LAST):
        if name in state:
            setattr(instrument, name, state[name])
    for channel, (display, ratio) in zip(Channel, state["displays"]):
        instrument.set_display(channel, display, ratio)
    for channel, source in zip(Channel, state["front_outputs"]):
        instrument.set_front_output(channel, source)
    for parameter, (offset, expand) in zip(OutputParameter, state["offsets"]):
        instrument.set_output_offset_expand(parameter, offset, expand)
    for channel, voltage in zip(AuxiliaryChannel, state["aux_outputs"]):
        instrument.set_aux_out(channel, voltage)


def _different_sensitivity(current):
    return Sensitivity.x1m if current != Sensitivity.x1m else Sensitivity.x10m


def test_recall_restores_saved_setup(instrument):
    with preserve_settings(instrument, "reference_phase_shift", "sensitivity"):
        saved = _snapshot(instrument)
        instrument.save_setup(SETUP_BUFFER)
        instrument.reference_phase_shift = saved["reference_phase_shift"] + 10.0
        instrument.sensitivity = _different_sensitivity(saved["sensitivity"])
        instrument.recall_setup(SETUP_BUFFER)
        assert _snapshot(instrument) == saved


def test_reset_applies_defaults_and_setup_recall_restores(
    instrument, instrument_options, pytestconfig
):
    hardware = instrument_options.resource_name is not None
    if hardware and not pytestconfig.getoption("allow_reset"):
        pytest.skip("Reset changes hardware outputs; pass --allow-reset to run it.")
    with preserve_settings(instrument, *INTERFACE_PROPERTIES):
        interface = instrument.output_interface
        saved = _snapshot(instrument)
        instrument.save_setup(SETUP_BUFFER)
        try:
            instrument.reset()
            # Standard settings (manual 4-4); communication settings are unchanged.
            assert instrument.reference_source == ReferenceSource.INTERNAL
            assert instrument.reference_frequency == pytest.approx(1000.0)
            assert instrument.harmonic == 1
            assert instrument.sensitivity == Sensitivity.x1
            assert instrument.time_constant == TimeConstant.ms_100
            assert instrument.output_interface == interface
        finally:
            instrument.recall_setup(SETUP_BUFFER)
            recalled = _snapshot(instrument)
            # Restore the recorded settings directly as well, so the instrument
            # is left as found even if recall does not reproduce every setting.
            _restore(instrument, saved)
        assert recalled == saved
        assert _snapshot(instrument) == saved
