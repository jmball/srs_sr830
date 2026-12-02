"""Completion budgets, slope-based settling estimates, and VISA error handling."""

from types import SimpleNamespace

import pytest
import pyvisa
from pyvisa.constants import StatusCode

from sr830 import LowPassFilterSlope, SerialPollFlag, TimeConstant
from tests.support import ManualClock

pytestmark = pytest.mark.usefixtures("clock")


@pytest.fixture
def clock(monkeypatch):
    clock = ManualClock()
    monkeypatch.setattr(
        "sr830.sr830.time", SimpleNamespace(monotonic=clock, sleep=clock.advance)
    )
    return clock


def test_native_ready_poll_sends_no_query_and_restores_timeout(
    mock_instrument, resource
):
    resource.timeout = 2000
    resource.read_stb.side_effect = [0, int(SerialPollFlag.NO_COMMAND_IN_PROGRESS)]
    mock_instrument.wait_until_ready(timeout=0.1, poll_interval=0.001)
    resource.query.assert_not_called()
    assert resource.timeout == 2000


def test_ready_uses_queued_barrier_when_native_poll_is_unsupported(
    mock_instrument, resource
):
    resource.timeout = 2000
    resource.read_stb.side_effect = NotImplementedError
    resource.query.return_value = "2"
    mock_instrument.wait_until_ready(timeout=0.1)
    resource.query.assert_called_once_with("*STB?")
    assert resource.timeout == 2000


def test_ready_timeout_is_bounded_and_restores_timeout(mock_instrument, resource):
    resource.timeout = 2000
    resource.read_stb.return_value = 0
    with pytest.raises(TimeoutError):
        mock_instrument.wait_until_ready(timeout=0.003, poll_interval=0.001)
    assert resource.timeout == 2000


@pytest.mark.parametrize("slope,delay", [(0, 0.5), (1, 0.7), (2, 0.9), (3, 1.0)])
def test_settling_uses_manual_slope_recommendation(
    mock_instrument, resource, query_replies, clock, slope, delay
):
    resource.timeout = 2000
    query_replies.update({"OFSL?": str(slope), "OFLT?": "8"})  # 100 ms
    mock_instrument.wait_for_settling()
    assert clock.now == pytest.approx(delay)
    resource.read_stb.assert_not_called()
    assert resource.timeout == 2000


def test_settling_override_skips_slope_query(
    mock_instrument, resource, query_replies, clock
):
    query_replies["OFLT?"] = "11"  # 3 s
    mock_instrument.wait_for_settling(time_constants=2.5)
    assert clock.now == 7.5
    assert all(call.args[0] != "OFSL?" for call in resource.query.call_args_list)


def test_settling_has_no_overall_timeout(mock_instrument, query_replies, clock):
    query_replies.update({"OFSL?": "3", "OFLT?": "19"})  # 24 dB/oct, 30 ks
    mock_instrument.wait_for_settling()
    assert clock.now == 300000


@pytest.mark.parametrize("time_constants", [0, -1, float("nan"), float("inf")])
def test_settling_rejects_invalid_overrides_before_io(
    mock_instrument, resource, time_constants
):
    with pytest.raises(ValueError, match="finite and positive"):
        mock_instrument.wait_for_settling(time_constants=time_constants)
    resource.query.assert_not_called()


def test_settling_rejects_overflow_before_sleep(mock_instrument, query_replies, clock):
    query_replies["OFLT?"] = "19"
    with pytest.raises(ValueError, match="delay must be finite"):
        mock_instrument.wait_for_settling(time_constants=1e308)
    assert clock.now == 0


@pytest.mark.parametrize(
    "slope,multiplier",
    [
        (LowPassFilterSlope.dB_6, 5),
        (LowPassFilterSlope.dB_12, 7),
        (LowPassFilterSlope.dB_18, 9),
        (LowPassFilterSlope.dB_24, 10),
    ],
)
def test_settling_delay_uses_manual_slope_recommendation(simulation, slope, multiplier):
    simulation.lowpass_filter_slope = slope
    simulation.time_constant = TimeConstant.s_3
    assert simulation.settling_delay() == pytest.approx(multiplier * 3)


def test_settling_delay_override(simulation):
    simulation.time_constant = TimeConstant.ms_300
    assert simulation.settling_delay(time_constants=2.5) == pytest.approx(0.75)


@pytest.mark.parametrize("time_constants", [0, -1, float("nan"), float("inf")])
def test_settling_delay_rejects_invalid_overrides_before_io(
    mock_instrument, resource, time_constants
):
    with pytest.raises(ValueError, match="finite and positive"):
        mock_instrument.settling_delay(time_constants=time_constants)
    resource.query.assert_not_called()


def test_settling_delay_does_not_sleep(simulation, monkeypatch):
    def fail(seconds):
        raise AssertionError(f"settling_delay slept for {seconds} s")

    monkeypatch.setattr("sr830.sr830.time.sleep", fail)
    simulation.time_constant = TimeConstant.s_1
    assert simulation.settling_delay() > 0


@pytest.mark.parametrize("time_constants", [None, 2.5])
def test_wait_for_settling_sleeps_for_settling_delay(
    mock_instrument, monkeypatch, clock, time_constants
):
    calls = []

    def delay(**kwargs):
        calls.append(kwargs)
        return 1.25

    monkeypatch.setattr(mock_instrument, "settling_delay", delay)
    assert mock_instrument.wait_for_settling(time_constants=time_constants) is None
    assert calls == [{"time_constants": time_constants}]
    assert clock.now == 1.25


@pytest.mark.parametrize(
    "code",
    [
        StatusCode.error_nonsupported_operation,
        StatusCode.error_nonimplemented_operation,
    ],
)
def test_native_poll_reports_unsupported_visa_backends(mock_instrument, resource, code):
    resource.read_stb.side_effect = pyvisa.errors.VisaIOError(code)
    with pytest.raises(NotImplementedError, match="native status polling"):
        mock_instrument.serial_poll()


def test_ready_barrier_timeout_is_translated_and_restores_timeout(
    mock_instrument, resource
):
    resource.timeout = 2000
    resource.read_stb.side_effect = NotImplementedError
    resource.query.side_effect = pyvisa.errors.VisaIOError(StatusCode.error_timeout)
    with pytest.raises(TimeoutError, match="command completion"):
        mock_instrument.wait_until_ready(timeout=0.1)
    assert resource.timeout == 2000


def test_settling_preserves_visa_query_timeout(mock_instrument, resource, clock):
    resource.timeout = 2000
    failure = pyvisa.errors.VisaIOError(StatusCode.error_timeout)
    resource.query.side_effect = failure
    with pytest.raises(pyvisa.errors.VisaIOError) as caught:
        mock_instrument.wait_for_settling()
    assert caught.value is failure
    assert resource.timeout == 2000
    assert clock.now == 0


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf")])
def test_waits_reject_invalid_timeouts_without_io(mock_instrument, resource, timeout):
    with pytest.raises(ValueError):
        mock_instrument.wait_until_ready(timeout=timeout)
    resource.query.assert_not_called()
    resource.read_stb.assert_not_called()


@pytest.mark.parametrize(
    "operation", ["serial_poll", "wait_until_ready", "wait_for_settling"]
)
def test_non_timeout_visa_errors_are_preserved(mock_instrument, resource, operation):
    resource.timeout = 2000
    failure = pyvisa.errors.VisaIOError(StatusCode.error_system_error)
    if operation == "wait_for_settling":
        resource.read_stb.return_value = int(SerialPollFlag.NO_COMMAND_IN_PROGRESS)
        resource.query.side_effect = failure
    else:
        resource.read_stb.side_effect = failure
    with pytest.raises(pyvisa.errors.VisaIOError) as caught:
        getattr(mock_instrument, operation)()
    assert caught.value is failure
    assert resource.timeout == 2000


READY = int(SerialPollFlag.NO_COMMAND_IN_PROGRESS)
AUTO_FUNCTIONS = [
    pytest.param("auto_gain", (), "AGAN", 300, id="auto-gain"),
    pytest.param("auto_reserve", (), "ARSV", 60, id="auto-reserve"),
    pytest.param("auto_phase", (), "APHS", 60, id="auto-phase"),
    pytest.param("auto_offset", (3,), "AOFF 3", 60, id="auto-offset"),
]


@pytest.mark.parametrize("name,args,command,default", AUTO_FUNCTIONS)
def test_auto_function_checks_faults_only_after_completion(
    mock_instrument, resource, query_replies, name, args, command, default
):
    # The SR830 holds *ESR? until a running command finishes, so an immediate
    # fault check would be limited by the VISA timeout instead of the budget.
    query_replies["OFLT?"] = "8"  # 100 ms permits auto gain.
    resource.timeout = 2000
    resource.read_stb.side_effect = [0, 0, READY]
    getattr(mock_instrument, name)(*args)
    calls = [
        (call[0], call.args[0] if call.args else None) for call in resource.method_calls
    ]
    sent = calls.index(("write", command))
    assert calls[sent + 1 :] == [
        ("read_stb", None),
        ("read_stb", None),
        ("read_stb", None),
        ("query", "*ESR?"),
        ("query", "ERRS?"),
    ]
    assert resource.timeout == 2000


@pytest.mark.parametrize("name,args,command,default", AUTO_FUNCTIONS)
def test_auto_function_barrier_uses_default_budget_without_native_poll(
    mock_instrument, resource, query_replies, name, args, command, default
):
    query_replies["OFLT?"] = "8"
    resource.timeout = 2000
    resource.read_stb.side_effect = NotImplementedError
    budgets = []

    def reply(query):
        if query == "*STB?":
            budgets.append(resource.timeout)
            return str(READY)
        return query_replies[query]

    resource.query.side_effect = reply
    getattr(mock_instrument, name)(*args)
    assert budgets == [default * 1000]
    assert resource.timeout == 2000


@pytest.mark.parametrize("name,args,command,default", AUTO_FUNCTIONS)
@pytest.mark.parametrize("timeout", [0, -1.0, float("inf"), float("nan")])
def test_auto_function_rejects_invalid_timeout_before_io(
    mock_instrument, resource, name, args, command, default, timeout
):
    with pytest.raises(ValueError, match="finite and positive"):
        getattr(mock_instrument, name)(*args, timeout=timeout)
    resource.write.assert_not_called()
    resource.query.assert_not_called()


def test_auto_function_timeout_stops_waiting(mock_instrument, resource, clock):
    resource.read_stb.return_value = 0
    with pytest.raises(TimeoutError):
        mock_instrument.auto_reserve(timeout=0.05)
    resource.write.assert_called_once_with("ARSV")
    resource.query.assert_not_called()
