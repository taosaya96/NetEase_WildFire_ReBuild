"""Local recording configuration, separate from server communication."""
# SRC: helper/rephelper.py::_reset_to_stop. No replays are sent externally.
class ReplaySettings(object):
    def __init__(self):
        self.keys = set()
        self.filters = {}
        self.watch = None

    def updateRepKeyFilter(self, keys):
        self.keys = set(keys)

    def clearRecordRPCFilter(self):
        self.filters.clear()

    def watchServerMessageCallback(self, target=None):
        if target is not None and not callable(target):
            raise TypeError('Expected callable')
        self.watch = target

    def setClientMessageIntercept(self, enabled):
        if enabled:
            raise NotImplementedError('Live replay recording is unavailable')

    setServerMessageIntercept = setClientMessageIntercept

    # SRC: system/appsetting.py::apply_ShowCDNum. The disconnected
    # client has no playback, recording session or server data stream.
    def isPlayingRep(self):
        return False

    def isStoppedServerAnnal(self):
        return True


def install(module):
    replay = ReplaySettings()
    for k in ('updateRepKeyFilter','clearRecordRPCFilter','watchServerMessageCallback',
              'setClientMessageIntercept','setServerMessageIntercept',
              'isPlayingRep','isStoppedServerAnnal'):
        if not hasattr(module, k):
            setattr(module,k,getattr(replay,k))
    return replay

