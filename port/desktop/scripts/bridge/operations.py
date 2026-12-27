"""Property operations driven by the existing OSE game clock."""
from __future__ import absolute_import

CAPABILITIES = 'linear and power property tweens, delays and function sequences'


# SRC: client/system/camera.py::transitionSurround uses scalar property
# tweens, delay and function sequences.
class _Operation(object):
    def run(self, target):
        return _Playback(self, target)


class Delay(_Operation):
    def __init__(self, duration):
        self.duration = float(duration)
        if not (0 <= self.duration < float('inf')):
            raise ValueError('duration')

    def step(self, target, elapsed, state):
        return elapsed >= self.duration


class TweenTo(Delay):
    relative = False

    def __init__(self, name, duration, value, easing=None):
        if easing is not None:
            raise NotImplementedError('X9 easing curves require original parameters')
        Delay.__init__(self, duration)
        self.name = name
        self.value = value
        self.curve = None

    def setEase(self, family, direction, power=2.0):
        # SRC: guis/city/training/trainingsidebar.py::change_banner.
        # X9 leaves its default power unspecified. Use quadratic easing.
        if family != 'POW' or direction not in ('IN','OUT','INOUT'):
            raise NotImplementedError('Unsupported easing %s %s' % (family,direction))
        power = float(power)
        if not 0.0 < power < float('inf'):
            raise ValueError('power')
        self.curve = (direction, power)
        return self

    def _ease(self, x):
        if self.curve is None:
            return x
        direction, n = self.curve
        if direction == 'IN':
            return x**n
        if direction == 'OUT':
            return 1.-(1.-x)**n
        return .5*(2.*x)**n if x<.5 else 1.-.5*(2.-2.*x)**n

    def step(self, target, elapsed, state):
        if 'initial' not in state:
            state['initial'] = getattr(target, self.name)
        initial = state['initial']
        done = elapsed >= self.duration
        amount = 1. if done else self._ease(max(0.,elapsed / self.duration))
        def component(start, end):
            if done:
                return start+end if self.relative else end
            return start + (end if self.relative else end-start)*amount
        if isinstance(initial, (tuple, list)):
            if len(initial) != len(self.value):
                raise ValueError('Incompatible property dimensions')
            result = type(initial)(component(a,b) for a,b in zip(initial,self.value))
        else:
            result = component(initial,self.value)
        setattr(target, self.name, result)
        return done


class TweenBy(TweenTo):
    relative = True


class Function(_Operation):
    duration = 0.

    def __init__(self, func, *args):
        if not callable(func):
            raise TypeError('expected callback')
        self.func, self.args = func, args

    def step(self, target, elapsed, state):
        self.func(*self.args)
        return True


class Sequence(_Operation):
    def __init__(self, *steps):
        self.steps = steps
        self.duration = sum(step.duration for step in steps)

    def step(self, target, elapsed, state):
        index, origin = state.get('current', (0, 0.))
        while index < len(self.steps):
            operation = self.steps[index]
            if not operation.step(target, elapsed - origin, state.setdefault('child', {})):
                return False
            index += 1
            origin += operation.duration
            state['current'] = index, origin
            del state['child']
        return True


active = set()


class _Playback(object):
    def __init__(self, operation, target):
        import BigWorld
        self.host = BigWorld
        self.operation, self.target = operation, target
        self.started = BigWorld.time()
        self.state = {}
        self.handle = None
        active.add(self)
        self.advance()

    def advance(self):
        self.handle = None
        try:
            complete = self.operation.step(self.target, self.host.time() - self.started, self.state)
            if complete:
                self.stop()
            elif self in active:
                # SRC: OSE lib/pyscript/py_callback.cpp::py_callback/tick.
                # Stock OSE accepts two arguments, and zero schedules next frame.
                self.handle = self.host.callback(0., self.advance)
        except:
            self.stop()
            raise

    def stop(self):
        if self.handle is not None:
            self.host.cancelCallback(self.handle)
            self.handle = None
        active.discard(self)


def removeAllOperFromTarget(target):
    for run in list(active):
        if run.target is target:
            run.stop()


def shutdown():
    for run in list(active):
        run.stop()


TweenToFloat = TweenTo
TweenByFloat = TweenBy
