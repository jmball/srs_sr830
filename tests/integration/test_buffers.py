"""Buffer acquisition/readout shared by hardware and the stateful simulator."""

import math
import time

import pytest

from sr830 import (
    Channel,
    DataTransferMode,
    EndOfBufferMode,
    LiaStatusFlag,
    OutputInterface,
    SampleRate,
    TriggerStartMode,
)
from tests.support import preserve_settings


@pytest.mark.parametrize(
    "reader_name",
    [
        "get_ascii_buffer_data",
        "get_binary_buffer_data",
        "get_non_norm_buffer_data",
    ],
)
@pytest.mark.parametrize("channel", list(Channel))
def test_buffer_read(recorded_instrument, reader_name, channel):
    values = getattr(recorded_instrument, reader_name)(channel, 0, 4)
    assert isinstance(values, tuple)
    assert len(values) == 4
    assert all(math.isfinite(value) for value in values)


ACQUISITION_SETTINGS = (
    "sample_rate",
    "end_of_buffer_mode",
    "trigger_start_mode",
    "data_transfer_mode",
)


def _prepare_scan(instrument, sample_rate):
    instrument.pause()
    instrument.reset_data_buffers()
    instrument.end_of_buffer_mode = EndOfBufferMode.ONE_SHOT
    instrument.trigger_start_mode = TriggerStartMode.OFF
    instrument.data_transfer_mode = DataTransferMode.OFF
    instrument.sample_rate = sample_rate


def test_buffer_capacity(instrument):
    assert instrument.buffer_capacity == 16383


def test_software_trigger_samples_buffer(instrument, pytestconfig):
    with preserve_settings(instrument, *ACQUISITION_SETTINGS):
        _prepare_scan(instrument, SampleRate.TRIGGER)
        try:
            instrument.start()
            for _ in range(3):
                instrument.trigger()
                # Triggers faster than 512 Hz are ignored (manual 5-12).
                time.sleep(0.05)
            deadline = time.monotonic() + pytestconfig.getoption("acquisition_timeout")
            while instrument.buffer_size < 3 and time.monotonic() < deadline:
                time.sleep(0.05)
            assert instrument.buffer_size == 3
            assert instrument.lia_status & LiaStatusFlag.TRIGGER
        finally:
            instrument.pause()


def test_fast_transfer_requires_gpib(instrument):
    if instrument.output_interface == OutputInterface.GPIB:
        pytest.skip("Rejection applies when responses use the RS232 interface.")
    with pytest.raises(ValueError, match="GPIB"):
        instrument.data_transfer_mode = DataTransferMode.DOS
    assert instrument.data_transfer_mode == DataTransferMode.OFF


@pytest.mark.parametrize("mode", [DataTransferMode.DOS, DataTransferMode.WINDOWS])
def test_fast_transfer_stream(instrument, mode):
    if instrument.output_interface != OutputInterface.GPIB:
        pytest.skip("FAST streaming is available only over GPIB (manual 5-17).")
    with preserve_settings(instrument, *ACQUISITION_SETTINGS):
        _prepare_scan(instrument, SampleRate.Hz_16)
        try:
            instrument.data_transfer_mode = mode
            instrument.start()
            pairs = instrument.read_fast_data(4, timeout=5.0)
        finally:
            instrument.pause()
            instrument.data_transfer_mode = DataTransferMode.OFF
        assert len(pairs) == 4
        assert all(-32768 <= value <= 32767 for pair in pairs for value in pair)
