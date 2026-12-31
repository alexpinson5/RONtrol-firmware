'''Tests for holding the program when a VFD spindle quits.

The AVR decides that the spindle stopped and holds the machine.  Its decision
is plain C++ with no hardware behind it, so it is compiled for this computer
and called directly.  The controller must then keep the machine held.
'''

import ctypes
import os
import shutil
import subprocess

import pytest

from bbctrl.Mach import Mach


AVR_SRC = os.path.join(os.path.dirname(__file__), '..', 'src', 'avr', 'src')
MIN_RATIO = 0.5
TIMEOUT = 2000

WRAPPER = '''
#include "spindle_monitor.c"

static spindle_monitor_t monitor;

extern "C" void reset() {monitor = spindle_monitor_t();}

extern "C" bool stopped(float target, float actual, uint32_t now) {
  return spindle_monitor_stopped(monitor, target, actual, %f, %d, now);
}
''' % (MIN_RATIO, TIMEOUT)


@pytest.fixture(scope = 'module')
def library(tmp_path_factory):
    cxx = os.environ.get('CXX') or shutil.which('g++') or shutil.which('c++')
    if not cxx: pytest.skip('Needs a C++ compiler')

    path = tmp_path_factory.mktemp('spindle')
    source = path / 'wrapper.cpp'
    source.write_text(WRAPPER)
    lib = path / 'monitor.so'
    subprocess.run([cxx, '-shared', '-fPIC', '-I', AVR_SRC, '-o', str(lib),
                    str(source)], check = True)

    lib = ctypes.CDLL(str(lib))
    lib.stopped.argtypes = [ctypes.c_float, ctypes.c_float, ctypes.c_uint32]
    lib.stopped.restype = ctypes.c_bool
    return lib


@pytest.fixture
def first_fault(library):
    '''Returns a function which feeds in (target, actual) readings 100ms apart
    and returns the time of the first fault or None.'''
    def run(readings, start = 0):
        library.reset()

        for i, (target, actual) in enumerate(readings):
            now = (start + i * 100) % 2 ** 32
            if library.stopped(target, actual, now): return i * 100

        return None

    return run


def ramp(target, start, end, steps):
    return [(target, start + (end - start) * i / steps) for i in range(steps)]


def test_spindle_that_quits_faults_after_the_timeout(first_fault):
    running = [(0.75, 0.75)] * 50
    assert first_fault(running + [(0.75, 0)] * 50) == 5000 + TIMEOUT


def test_reverse_spindle_that_quits_faults(first_fault):
    running = [(-0.75, 0.75)] * 50
    assert first_fault(running + [(-0.75, 0)] * 50) == 5000 + TIMEOUT


def test_spindle_that_never_starts_faults(first_fault):
    assert first_fault([(0.75, 0)] * 50) == TIMEOUT


def test_running_spindle_does_not_fault(first_fault):
    assert first_fault([(0.75, 0.75)] * 1000) is None


def test_spindle_that_is_off_does_not_fault(first_fault):
    assert first_fault([(0, 0)] * 1000) is None


def test_slow_start_does_not_fault(first_fault):
    assert first_fault(ramp(1, 0, 1, 600) + [(1, 1)] * 100) is None


def test_slow_reversal_does_not_fault(first_fault):
    readings = ramp(-1, 1, 0, 300) + ramp(-1, 0, 1, 300) + [(-1, 1)] * 100
    assert first_fault(readings) is None


def test_short_dropout_does_not_fault(first_fault):
    up, down = [(1, 1)] * 10, [(1, 0)] * (TIMEOUT // 100)
    assert first_fault(up + down + up) is None


def test_unknown_speed_does_not_fault(first_fault):
    assert first_fault([(1, float('nan'))] * 1000) is None


def test_clock_rollover_does_not_fault_early(first_fault):
    assert first_fault([(1, 0)] * 50, start = 2 ** 32 - 1000) == TIMEOUT


class FakeState:
    def __init__(self, **vars): self.vars = dict(vars)
    def get(self, name, default = None): return self.vars.get(name, default)


class FakeCtrl:
    def __init__(self, state): self.state = state


class FakeLog:
    def __init__(self): self.errors = []
    def error(self, msg): self.errors.append(msg)


@pytest.fixture(params = ['Spindle stopped unexpectedly',
                          'Spindle connection lost'])
def held(request):
    '''A Mach held by a spindle fault, recording any resume or stop.'''
    mach = Mach.__new__(Mach) # No AVR, planner or I/O behind it
    mach.ctrl = FakeCtrl(FakeState(xx = 'HOLDING', pr = request.param))
    mach.mlog = FakeLog()
    mach.unpausing = mach.stopping = False
    mach.calls = []
    mach._unpause = lambda: mach.calls.append('unpause')
    mach.stop = lambda: mach.calls.append('stop')
    return mach


def test_spindle_fault_reports_an_error_and_stays_held(held):
    reason = held.ctrl.state.get('pr')
    held._update({'pr': reason})
    assert held.calls == []
    assert len(held.mlog.errors) == 1
    assert held.mlog.errors[0].startswith(reason)


def test_spindle_fault_cannot_be_resumed(held):
    held.unpause()
    assert held.calls == []
