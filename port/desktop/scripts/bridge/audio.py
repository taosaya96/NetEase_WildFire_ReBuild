"""In-memory preferences only. Playback requires the original sound backend."""
CAPABILITIES = 'preferences only, no audio backend'
_settings = {}


def _setting(name, convert):
    def assign(value):
        _settings[name] = convert(value)
    return assign


# SRC: client/helper/clientutils.py::refresh_sound_enable and
# client/system/appsetting.py::set*Volume.
for _name in ('enableFx', 'enableUi', 'enableStaticSound', 'setSoundMute'):
    globals()[_name] = _setting(_name, bool)
for _name in ('setAmbientVolume', 'setMusicVolume', 'setFxVolume', 'setUiVolume'):
    globals()[_name] = _setting(_name, float)


def preferences():
    return dict(_settings)


def shutdown():
    _settings.clear()


def _unavailable(*args, **kwargs):
    raise NotImplementedError('X9 sound event banks and playback are unavailable')


# SRC: client/tw2.py and client/helper/clientutils.py.
playFx = playFxWithParam = playSimple = playStateFx = _unavailable
playVoice = playVoiceWithParam = stopVoice = _unavailable
getEventNameList = setMusicContinue = _unavailable
