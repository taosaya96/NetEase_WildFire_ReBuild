"""Enter the original debug manager, without accounts or network sessions."""
from __future__ import absolute_import
import json
import traceback
import sys


def _report(row):
    with file('x9-offline.json','wb') as f:
        json.dump(row, f, sort_keys=True)


def start():
    import BigWorld
    from logic import FsmGame
    from guis import guiManager
    from debug import EditorConf
    if FsmGame.state()!=FsmGame.ST_LOGON or BigWorld.player() is not None:
        raise RuntimeError('Expected a clean developer login state')
    # SRC: tw2.fini saves EditorConf only in the developer branch.
    # Keep it separate from all original game and editor files.
    EditorConf._inst.path = 'x9-offline-settings.py'
    state = dict(phase='request', original=FsmGame.state(), target=FsmGame.ST_OFFLINE)
    _report(state)

    def sample():
        player = BigWorld.player()
        state['player'] = None if player is None else type(player).__name__
        state['entities'] = len(BigWorld.entities)
        state['state'] = FsmGame.state()
        state['frame'] = BigWorld.getCurFrameNum()
        state['hero_types'] = sorted([int(ent.hero_type) for ent in BigWorld.entities.values()
                                      if hasattr(ent,'hero_type')])
        state['visible'] = sorted([str(key) for key,obj in guiManager.instance().elements.items()
                                   if obj is not None and getattr(obj,'visible',False)])
        if player is not None:
            state['in_world'] = bool(player.inWorld)
            state['space'] = player.spaceID
        _report(state)

    try:
        state['requested'] = bool(FsmGame.request(FsmGame.ST_OFFLINE))
    except Exception as ex:
        state.update(phase='error',error=type(ex).__name__+': '+str(ex),
                     stack=[list(row[:3]) for row in traceback.extract_tb(sys.exc_info()[2])])
        _report(state)
        raise
    state['phase']='entered' if state['requested'] else 'rejected'
    sample()
    BigWorld.callback(.5,sample,-1)

