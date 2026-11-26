"""The virtual driver exposes the hardware driver's public interface."""

import inspect

import pytest

from sr830 import SR830
from virtual_sr830 import VirtualSR830

# Simulated signal and condition controls documented in the README.
VIRTUAL_ONLY = {
    "amplitude",
    "phase",
    "set_aux_input",
    "set_external_reference",
}
# Construction and connection intentionally differ: the simulator accepts signal
# conditions and needs no resource name. Context entry returns its own type.
SIGNATURE_EXCEPTIONS = {"__init__", "connect", "__enter__"}


def _public_names(cls):
    names = {
        name
        for klass in cls.__mro__
        if klass is not object
        for name in vars(klass)
        if not name.startswith("_")
    }
    return names | {"__enter__", "__exit__"}


HARDWARE_NAMES = sorted(_public_names(SR830))


def test_public_names_match_except_virtual_controls():
    assert _public_names(VirtualSR830) - _public_names(SR830) == VIRTUAL_ONLY
    assert not _public_names(SR830) - _public_names(VirtualSR830)


@pytest.mark.parametrize("name", HARDWARE_NAMES)
def test_member_kind_and_signature_match(name):
    hardware = inspect.getattr_static(SR830, name)
    virtual = inspect.getattr_static(VirtualSR830, name)
    assert type(virtual) is type(hardware)
    if isinstance(hardware, property):
        assert (virtual.fset is None) == (hardware.fset is None)
        pairs = [(hardware.fget, virtual.fget), (hardware.fset, virtual.fset)]
    else:
        pairs = [(hardware, virtual)]
    if name in SIGNATURE_EXCEPTIONS:
        return
    for hardware_function, virtual_function in pairs:
        if hardware_function is not None:
            assert inspect.signature(virtual_function) == inspect.signature(
                hardware_function
            )


def test_virtual_connect_accepts_hardware_arguments():
    hardware = inspect.signature(SR830.connect).parameters
    virtual = inspect.signature(VirtualSR830.connect).parameters
    assert list(virtual) == list(hardware)
    for name, parameter in hardware.items():
        assert virtual[name].kind == parameter.kind
        if name == "resource_name":
            assert virtual[name].default is None
        else:
            assert virtual[name].default == parameter.default
