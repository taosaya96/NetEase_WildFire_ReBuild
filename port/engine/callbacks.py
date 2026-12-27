"""BigWorld client script clock. Works with CPython 2.7.7 and Python 3.

Install on the existing module before importing the client. Drive the returned
clock once per frame with advance(game_seconds[, unpaused_seconds]). The host
owns time, so tests need neither sleeping nor access to a platform clock.
"""
import sys
from bisect import bisect_left, bisect_right, insort_right
from struct import pack, unpack

try:
    _integers = (int, long)
except NameError:
    _integers = (int,)


def _seconds(value):
    # PyArg_ParseTuple("d") accepts numbers, not numeric strings.
    if not hasattr(value, '__float__'):
        raise TypeError('expected a numeric duration')
    value = float(value)
    if not -float('inf') < value < float('inf'):
        raise ValueError('duration must be finite')
    return value


def _float32(value):
    return unpack('f', pack('f', value))[0]


class ClientClock(object):
    def __init__(self):
        self._now = [0.0, 0.0]
        self._delta = 0.0
        self._frame = 0
        self._last_handle = 0
        self._serial = 0
        self._queues = ([], [])
        self._timers = {}
        self._running = False
        self._wrapper = None
        self._debug_tick = None
        self.server_clock = None

    # SRC: bigworld/client/{app.cpp::getGameTimeFrameStart,script_bigworld.cpp}
    # Scheduling uses doubles. Only the public client clock is a C float.
    def time(self):
        return _float32(self._now[0])

    def serverTime(self):
        return -1.0 if self.server_clock is None else self.server_clock()

    # SRC: ENTITIES_PY/client/observer.py::update_frame and
    # client/debug/{perfstatmonitor.py,stucksniffer.py}, helper/framedetectmgr.py.
    def nonPauseTime(self):
        return _float32(self._now[1])

    def getFrameDeltaTime(self):
        return _float32(self._delta)

    def getCurFrameNum(self):
        return self._frame

    def getGameTimeInfo(self):
        return self._frame, self.time(), self.getFrameDeltaTime()

    # SRC: ENTITIES_PY/client/debug/scriptstatistics.py::ScriptStatistics.start
    def setDebugTickCallback(self, function):
        if function is not None and not callable(function):
            raise TypeError('expected a callable or None')
        self._debug_tick = function

    def setCallbackProfileWrapperFunc(self, function):
        if function is not None and not callable(function):
            raise TypeError('expected a callable or None')
        self._wrapper = function

    def _handle(self):
        # SRC: bigworld/lib/pyscript/py_callback.{cpp,hpp}::getHandle.
        # TimerHandle is uint32, but PyInt_FromLong on Win32 is signed.
        while True:
            self._last_handle = (self._last_handle + 1) & 0xffffffff
            handle = self._last_handle
            if handle >= 0x80000000:
                handle -= 0x100000000
            if handle and handle not in self._timers:
                return int(handle)

    def _enqueue(self, handle, delay, function, times, domain):
        self._serial += 1
        key = (self._now[domain] + delay, self._serial, handle, domain)
        self._timers[handle] = (key, delay, function, times)
        insort_right(self._queues[domain], key)

    def callback(self, delay, function, times=1, non_pause=0):
        # SRC: bigworld/lib/pyscript/py_callback.cpp::py_callback.
        # X9 extensions: client/helper/timermanager.py::_Ticker.enable (-1),
        # client/guis/battle/simplecountdowndlg.py::start_counting (count).
        # The fourth flag's clock is inferred from observer.py::update_frame
        # and guis/xnui.py. The public BW 14.4 client lacks both extensions.
        delay = max(0.0, _seconds(delay))
        if (not callable(function) or not isinstance(times, _integers) or
                not isinstance(non_pause, _integers)):
            raise TypeError('BigWorld.callback: Argument parsing error.')
        if times < -1 or non_pause not in (0, 1):
            raise ValueError('expected times >= -1 and non_pause in (0, 1)')
        if self._wrapper is not None:
            function = self._wrapper(function)
            if not callable(function):
                raise TypeError('callback wrapper must return a callable')
        handle = self._handle()
        if times:
            self._enqueue(handle, delay, function, times, non_pause)
        return handle

    def cancelCallback(self, handle):
        # SRC: bigworld/lib/pyscript/py_callback.cpp::py_cancelCallback.
        # A ready or running timer has left the queue but can still be stopped.
        if not isinstance(handle, _integers) or not -0x80000000 <= handle <= 0x7fffffff:
            raise TypeError('py_cancelCallback: Argument parsing error.')
        timer = self._timers.pop(handle, None)
        if timer is not None:
            key = timer[0]
            queue = self._queues[key[3]]
            i = bisect_left(queue, key)
            if i < len(queue) and queue[i] == key:
                del queue[i]

    def clear(self):
        # SRC: bigworld/client/finale_app.cpp::Script::clearTimers.
        self._queues = ([], [])
        self._timers.clear()
        self._wrapper = self._debug_tick = None

    @staticmethod
    def _call(function):
        # SRC: bigworld/lib/pyscript/script.cpp::ask prints and clears errors.
        try:
            function()
        except Exception:
            error = sys.exc_info()
            try:
                sys.excepthook(*error)
            except Exception:
                sys.__excepthook__(*error)
            finally:
                del error

    def advance(self, seconds, unpaused_seconds=None):
        """Advance one frame and return the number of callbacks dispatched.

        Repeats run at most once per frame. Missed intervals do not cause a
        burst of duplicate updates. This policy is inferred for X9.
        """
        if self._running:
            raise RuntimeError('cannot advance the clock from a callback')
        delta = _seconds(seconds)
        real = delta if unpaused_seconds is None else _seconds(unpaused_seconds)
        if delta < 0 or real < 0:
            raise ValueError('frame durations cannot be negative')
        new_game, new_real = self._now[0] + delta, self._now[1] + real
        if max(new_game, new_real) > 3.4028234663852886e38:
            raise OverflowError('frame clock exceeds float32 range')
        self._now = [new_game, new_real]
        self._delta = delta
        self._frame += 1
        # SRC: bigworld/client/script_app.cpp::tick and
        # bigworld/lib/pyscript/py_callback.cpp::{tick,addTimer}.
        # Freeze only keys, not functions. Cancellation must release a function
        # immediately and callbacks scheduled mid-tick must wait for next frame.
        ready = []
        for queue, now in zip(self._queues, self._now):
            if not queue or queue[0][0] > now:
                continue
            end = bisect_right(queue, (now, self._serial + 1))
            ready.extend(queue[:end])
            del queue[:end]
        ready.sort(key=lambda key: (key[0] - self._now[key[3]], key[1]))
        self._running = True
        count = 0
        try:
            for key in ready:
                handle, domain = key[2:]
                timer = self._timers.get(handle)
                if timer is None or timer[0] != key:
                    continue
                _, delay, function, times = timer
                self._call(function)
                count += 1
                if self._timers.get(handle) is not timer:
                    continue  # self-cancel or clear during callback
                if times == 1:
                    del self._timers[handle]
                else:
                    self._enqueue(handle, delay, function,
                                  times - 1 if times > 0 else -1, domain)
            if self._debug_tick is not None:
                self._call(self._debug_tick)
        finally:
            self._running = False
        return count


def install(module):
    """Attach to the caller's BigWorld instance. Reinstallation is idempotent."""
    existing = getattr(module, '_client_clock', None)
    if isinstance(existing, ClientClock):
        return existing
    clock = ClientClock()
    # SRC: bigworld/client/script_bigworld.cpp::BigWorldClientScript::init
    # calls Script::init(paths, "client") in lib/pyscript/script.cpp.
    module.component = 'client'
    clock.server_clock = getattr(module, 'serverTime', None)
    for name in ('callback', 'cancelCallback', 'time', 'serverTime', 'nonPauseTime',
                 'getFrameDeltaTime', 'getCurFrameNum', 'getGameTimeInfo',
                 'setDebugTickCallback', 'setCallbackProfileWrapperFunc'):
        setattr(module, name, getattr(clock, name))
    module._client_clock = clock
    return clock
