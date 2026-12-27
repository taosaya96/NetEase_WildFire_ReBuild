"""Python 2.7 compatible directory snapshot for BWAutoImport.diagnose().

Run after the import diagnostic. Only inspect modules the engine has loaded.
Never import a game module, call a game function or serialize attribute values.
"""
from __future__ import absolute_import

import json
import sys


TARGETS = (
    'BigWorld', 'ResMgr', 'Math', 'GUI', 'C_ui', 'Havok', 'Behavior',
    'Physics', 'Sound', 'Opera', 'Pixie', 'Logi', 'Hydra', 'XGameTool',
    'Netease', 'x9BehaviorTree', 'ProxyDataMgr', 'ProxyUtils',
    'ProxyDataTransmitter', 'CacheBDB', 'LogiPresets',
)


def collect_inventory():
    records = {}
    for name in TARGETS:
        module = sys.modules.get(name)
        if module is None:
            records[name] = {'state': 'not_loaded', 'builtin': name in sys.builtin_module_names}
            continue
        try:
            names = sorted(set(dir(module)))
            plain = type(module) is type(sys)
            namespace = vars(module) if plain else {}
            records[name] = {
                'state': 'loaded',
                'members': names,
                'builtin': name in sys.builtin_module_names,
                'source_module': '__file__' in namespace,
                'dynamic': not plain or '__getattr__' in namespace or '__dir__' in namespace,
            }
        except Exception as exc:
            records[name] = {'state': 'dir_failed', 'error': type(exc).__name__}
    return {
        'schema': 1, 'python': sys.version.split()[0],
        'bits': 32 if sys.maxsize == 2147483647 else 64,
        'modules': records,
    }


def write_inventory(path='../../../../logs/api-inventory.json'):
    # SRC: desktop/probe_client.py starts the client from game/bin/client/win32.
    report = collect_inventory()
    data = json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2)
    with open(path, 'wb') as sink:
        sink.write(data.encode('ascii'))
    return report
