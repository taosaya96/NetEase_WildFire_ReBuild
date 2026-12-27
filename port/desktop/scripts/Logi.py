"""Optional peripheral driver is not installed in this local profile."""
# SRC: client/logipresets.py::_enableLogiEffect disables the service when
# the optional logitech.xml peripheral configuration is absent.
def EnableLogiEffect(enabled):
    if enabled:
        raise NotImplementedError('Peripheral lighting requires a Logitech device and driver')
    return False

