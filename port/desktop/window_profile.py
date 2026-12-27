"""Stage the native Win32 window once, without sharing a user or vendor profile."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import stat
from xml.etree import ElementTree as ET


if __package__:
    from .build_paths import ROOT as _ROOT, GAME as _GAME
else:
    from build_paths import ROOT as _ROOT, GAME as _GAME


def _available_client():
    """Use the same Win32 coordinate space and frame as the OSE client."""
    # SRC: client/bw_winmain.cpp:202-212, client/app.cpp:2628-2657.
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    work = wintypes.RECT()
    frame = wintypes.RECT()
    if not user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0):  # SPI_GETWORKAREA
        raise ctypes.WinError(ctypes.get_last_error())
    if not user32.AdjustWindowRectEx(ctypes.byref(frame), 0x00CF0000, False, 0):  # WS_OVERLAPPEDWINDOW
        raise ctypes.WinError(ctypes.get_last_error())
    return (work.right - work.left - (frame.right - frame.left),
            work.bottom - work.top - (frame.bottom - frame.top))


def _window_size(width, height):
    units = min(100, width // 16, height // 9)
    # SRC: client/device_app.cpp:191-193. Below this the engine stretches
    # one dimension to its minimum and the result no longer fits at 16:9.
    if units * 16 < 512 or units * 9 < 384:
        raise ValueError('Not enough desktop work area for a 16:9 OSE window')
    return units * 16, units * 9


def _local_file(path):
    """Check each component before opening files or allowing OSE to save them."""
    current = _ROOT
    for part in path.relative_to(_ROOT).parts:
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            if current == path:
                return False
            raise
        if stat.S_ISLNK(info.st_mode) or (
                getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError('Refusing redirected profile path: %s' % current)
        if current == path and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
            raise ValueError('Profile must be an unshared regular file: %s' % path)
    return True


def _preference_name(config):
    # SRC: client/bw_winmain.cpp:123-134, client/device_app.cpp:99-110,
    # client/pathed_filename.cpp:45-115,133. A CWD base can change on save.
    root = ET.parse(config).getroot()
    entries = root.findall('preferences')
    if not entries:
        return 'preferences.xml'
    entry = entries[0]
    name = (entry.text or '').strip() or 'preferences.xml'
    base = entry.findtext('pathBase', '').strip() or 'EXE_PATH'
    if len(entries) != 1 or len(entry.findall('pathBase')) > 1 or base != 'EXE_PATH':
        raise ValueError('Only an unambiguous EXE_PATH preference is isolated')
    if (not re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9_.-]*\.xml', name, re.I)
            or name.lower() in {'paths.xml', 'engine_config.xml'}
            or re.match(r'^(con|prn|aux|nul|com[0-9]|lpt[0-9])\.', name, re.I)):
        raise ValueError('Expected a local XML preference filename in the Win32 bin directory')
    return name


def _existing(path):
    # Preserve the original bytes, including full screen, script preferences
    # and additional graphics settings. Report absent fields as unknown.
    root = ET.parse(path).getroot()

    def number(field):
        value = root.findtext('devicePreferences/' + field)
        return int(value) if value is not None and value.strip().isdigit() else None

    flag = root.findtext('devicePreferences/windowed', '').strip().lower()
    return dict(action='preserved', preferences=str(path),
                width=number('windowedWidth'), height=number('windowedHeight'),
                windowed={'true': True, 'false': False, '1': True, '0': False}.get(flag))


def stage_window(bin_dir, res_dir):
    """Call after staging engine_config.xml, before starting the generated client.

    Leave existing settings intact. Reject an ambiguous or external location
    before OSE can read or write it. Errors must stop the launch.
    """
    binary = _GAME / 'bin/client/win32'
    resources = _GAME / 'res'
    if (Path(os.path.abspath(bin_dir)) != binary or
            Path(os.path.abspath(res_dir)) != resources):
        raise ValueError('Expected the generated desktop game/bin/client/win32 and game/res')
    config = resources / 'engine_config.xml'
    if not _local_file(config):
        raise FileNotFoundError(config)
    path = binary / _preference_name(config)
    if _local_file(path):
        return _existing(path)

    width, height = _window_size(*_available_client())
    # SRC: client/device_app.cpp:169-194,319-320,602-628. aspectRatio is
    # the full-screen override and should stay at the engine's own default.
    root = ET.Element('root')
    device = ET.SubElement(root, 'devicePreferences')
    ET.SubElement(device, 'windowed').text = 'true'
    ET.SubElement(device, 'windowedWidth').text = str(width)
    ET.SubElement(device, 'windowedHeight').text = str(height)
    data = ET.tostring(root, encoding='utf-8') + b'\n'
    try:
        with path.open('xb') as stream:
            stream.write(data)
    except FileExistsError:
        if _local_file(path):
            return _existing(path)
        raise
    return dict(action='created', preferences=str(path),
                width=width, height=height, windowed=True)
