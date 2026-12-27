"""Explicit X9 display options for an embedded OSE Python 2.7 client.

Native names always win. A return value of True requires a matching readback.
The request journal is in memory and contains only these named render options.
"""
from __future__ import absolute_import, print_function


# SRC: client/tw2.py:186-226,263 and client/system/appsetting.py:835-1391.
# Only explicitly identified optional settings are registered. Unknown
# proprietary behaviors are retained for inspection and return False.
_OPTIONAL = (
    'enableSkeletonUpdateOptimize', 'drawingControlEnableGPUWait',
    'setBehaviorFilterCollideFilterInfo', 'darkWorld', 'enableMultiThreadAnim',
    'enableSunShaft', 'newSort', 'enable_srgb_write', 'enableTextureStatisitic',
    'setTSEnableReduceTexMem', 'enableTexToksvig', 'reflectionBlurHeight',
    'reflectionDrawDebugBox', 'enableParticleInstancing', 'enableDissolve',
    'setViewDirModelBlend', 'viewDirModelBlendAlpha', 'enableBkgAnimLoad',
    'vsmShadowType', 'renderQuality', 'enableExtraQualityPlayerShadow',
    'enableTexFmtExistingCache',
    # SRC: effect/chareffectnew.py::ToonShadingManager.init_config.
    'charToonShading', 'setOutlineThickness', 'setOutlineThickness4char',
    'toonOutlineExclude', 'toonOutlineExcludePGVecAdd', 'toonOutlineZbias',
    'universeToonShading',
    'enableINTZ', 'hdrMode', 'limitForegroundFPS', 'resizeOcclusDepthBuffer',
    'enableTextureShimmer', 'enableGlobalSoftParticle', 'setMaxParticleDynamicLights',
    'enableExclusiveParticleDynamicLightMode', 'enablePyModelLod', 'setLodBiasScale',
)
_host = None
_installed = {}
_requests = {}
_errors = (AttributeError, LookupError, TypeError, ValueError, RuntimeError, IOError)


def _store(name, args, applied, reason):
    previous = _requests.get(name, {})
    _requests[name] = {'name': name, 'values': list(args), 'applied': applied,
                       'reason': reason, 'count': previous.get('count', 0) + 1}
    if not applied and previous.get('reason') != reason:
        print('X9 render unsupported', name, repr(args), reason)
    return applied


def _missing(name, args):
    return _store(name, args, False, 'No verified OSE implementation')


def _single(name):
    def request(value):
        return _missing(name, (value,))
    request.__name__ = name
    return request


def reflectionBkgColor(red, green, blue, alpha):
    return _missing('reflectionBkgColor', (red, green, blue, alpha))


def setParticleManualLodDist(min_dist, max_dist):
    return _missing('setParticleManualLodDist', (min_dist, max_dist))


def uiFullscreenBlur(blur, brightness, contrast, transition=None):
    # SRC: guis/depthoffield.py::active. The UI effect composites the
    # whole scene. The OSE scene camera DOF is a different effect.
    return _missing('uiFullscreenBlur', (blur, brightness, contrast, transition))


def _apply(name, args, operation):
    try:
        ok, detail = operation()
    except _errors as exc:
        ok, detail = False, type(exc).__name__ + ' ' + str(exc)
    return _store(name, args, bool(ok), detail)


def enableVSync(value):
    # SRC: OSE client/script_bigworld.cpp:591-621. setVideoVSync changes
    # display mode, so avoid issuing it when already at the desired value.
    def apply():
        if _host.isVideoVSync() != bool(value):
            _host.setVideoVSync(bool(value))
        return _host.isVideoVSync() == bool(value), 'isVideoVSync readback'
    return _apply('enableVSync', (value,), apply)


def _watch(name, value, path):
    # SRC: OSE lib/romp/hdr_support.cpp. Both paths are WT_READ_WRITE.
    def apply():
        wanted = bool(value)
        def read():
            token = str(_host.getWatcher(path)).strip().lower()
            if token not in ('true', 'false', '1', '0'):
                raise ValueError('Unavailable boolean watcher ' + path)
            return token in ('true', '1')
        if read() != wanted:
            _host.setWatcher(path, 'true' if wanted else 'false')
        return read() == wanted, path + ' readback'
    return _apply(name, (value,), apply)


def enableBloom(value):
    return _watch('enableBloom', value, 'Render/HDR/bloom/enabled')


def renderFeatures(feature, enabled):
    name = 'renderFeatures.' + feature
    if feature == 'hdr':
        return _watch(name, enabled, 'Render/HDR/enable')
    return _missing(name, (enabled,))


def floraOption(enabled, quality):
    # SRC: OSE lib/romp/flora.cpp:1401-1492 and py_graphics_setting.cpp:
    # 223-270. Never assume option indices or commit pending global changes.
    def apply():
        key = 'FLORA_QUALITY'
        for item in _host.graphicsSettings():
            if item[0] != key:
                continue
            active = _host.getGraphicsSetting(key)
            options = item[2]
            # Source startup explicitly disables flora. X9 numeric quality
            # codes have no established correspondence with OSE presets.
            if enabled:
                return False, 'X9 enabled flora quality has no verified mapping'
            for index, option in enumerate(options):
                if option[0].upper() != 'OFF' or not option[1]:
                    continue
                if item[1] != active:
                    return False, 'FLORA_QUALITY has pending changes'
                if active != index:
                    if item[5] or item[6]:
                        return False, 'FLORA_QUALITY requires delayed application'
                    _host.setGraphicsSetting(key, index)
                return _host.getGraphicsSetting(key) == index, 'FLORA_QUALITY OFF readback'
            return False, 'FLORA_QUALITY has no supported OFF preset'
        return False, 'No FLORA_QUALITY graphics setting'
    return _apply('floraOption', (enabled, quality), apply)


def status():
    """Last request per feature and cumulative call count, safe to serialize."""
    rows = [dict(_requests[name], values=list(_requests[name]['values']))
            for name in sorted(_requests)]
    return {'bindings': sorted(_installed), 'requested': rows,
            'applied': [r['name'] for r in rows if r['applied']],
            'unsupported': [r['name'] for r in rows if not r['applied']]}


def install():
    global _host
    import BigWorld
    if _host is not None and _host is not BigWorld:
        raise RuntimeError('A different BigWorld host is already registered')
    _host = BigWorld
    bindings = dict((name, _single(name)) for name in _OPTIONAL)
    for fn in (floraOption, renderFeatures, enableBloom, enableVSync,
               reflectionBkgColor, setParticleManualLodDist, uiFullscreenBlur):
        bindings[fn.__name__] = fn
    for name, fn in bindings.items():
        if not hasattr(BigWorld, name):
            setattr(BigWorld, name, fn)
            _installed[name] = fn
    return sorted(_installed)


def uninstall():
    global _host
    for name, fn in list(_installed.items()):
        if getattr(_host, name, None) is fn:
            delattr(_host, name)
    _installed.clear()
    _requests.clear()
    _host = None
