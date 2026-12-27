"""Local inspection of the actual practice camera. Only attached by --scene."""
from __future__ import absolute_import
import math
import os
import json


class Controller(object):
    def __init__(self, position, direction):
        self.original = (tuple(position), tuple(direction))
        self.reset()

    def reset(self):
        position, direction = self.original
        self.position = tuple(position)
        self.yaw = math.atan2(direction[0], direction[2])
        self.pitch = math.asin(max(-1., min(1., direction[1])))

    def move(self, dt, forward=0, side=0, lift=0, pan=0, tilt=0, fast=False):
        dt = max(0., min(dt,.1))
        scale = dt*(12. if fast else 4.)/max(1.,math.sqrt(forward**2+side**2+lift**2))
        self.yaw += pan * 1.5 * dt
        self.pitch = min(1.5,max(-1.5,self.pitch + tilt*1.25*dt))
        sx, cz = math.sin(self.yaw), math.cos(self.yaw)
        x,y,z = self.position
        self.position = x+scale*(sx*forward+cz*side),y+scale*lift,z+scale*(cz*forward-sx*side)

    def direction(self):
        c = math.cos(self.pitch)
        return math.sin(self.yaw)*c, math.sin(self.pitch), math.cos(self.yaw)*c

    def apply(self, camera):
        import Math
        m = Math.Matrix()
        m.lookAt(self.position,self.direction(),(0.,1.,0.))
        camera.set(m)


def _near(a,b):
    return len(a)==3 and len(b)==3 and all(abs(x-y)<.001 for x,y in zip(a,b))


def start(report):
    # SRC: x9_scene_probe uses a fixed OSE FreeCamera until the map is
    # released. Do not move a normal session's camera or create an entity.
    if report.get('phase')!='sampled' or not os.getenv('WF_X9_SCENE'):
        raise RuntimeError('A sampled local space is required')
    import BigWorld as bw
    import keys
    import tw2
    import _x9draw
    import x9_scene_probe
    camera = bw.camera()
    controller = Controller(camera.position, camera.direction)
    visible = bool(os.getenv('WF_X9_VISIBLE'))
    status = {'manual':visible,'moved':False,'restored':False}
    actor = None
    if os.getenv('WF_X9_ACTOR'):
        import x9_actor_probe as actor
        def record(row):
            path = 'x9-release.json' if row['phase']=='stopped' else 'x9-actor.json'
            with file(path,'wb') as stream:
                json.dump(row,stream,sort_keys=True)
        actor.start(os.getenv('WF_X9_ACTOR'),on_report=record,action='IDLE_default',
                    sword_path=os.getenv('WF_X9_SWORD'),sheath_path=os.getenv('WF_X9_SHEATH'))
    original = tw2.handleKeyEvent, tw2.handleMouseEvent
    frames = [0]
    closing = [False]

    def dump():
        with file('x9-camera.json','wb') as stream:
            json.dump(status,stream,sort_keys=True)

    def on_key(down, key, vk, mods):
        if down and key == keys.KEY_ESCAPE:
            closing[0] = True
        elif down and key in (keys.KEY_R,keys.KEY_HOME):
            controller.reset()
            controller.apply(camera)
        return True

    def finish():
        tw2.handleKeyEvent,tw2.handleMouseEvent = original
        _x9draw.inspect_world(False)
        if actor is not None:
            actor.stop()
        final = x9_scene_probe.stop()
        status['released'] = final['phase']=='stopped' and not final['cleanup_errors']
        status['cleanup_errors'] = final['cleanup_errors']
        dump()

    def advance():
        if closing[0]:
            finish()
            return
        if bw.camera() is not camera:
            raise RuntimeError('The practice camera has been replaced')
        frames[0] += 1
        if visible:
            # Only the generated client's foreground input state is read.
            def axis(pos,neg):
                return int(bw.isKeyDown(pos))-int(bw.isKeyDown(neg))
            directions = (axis(keys.KEY_W,keys.KEY_S),axis(keys.KEY_D,keys.KEY_A),
                          axis(keys.KEY_E,keys.KEY_Q), axis(keys.KEY_RIGHTARROW,keys.KEY_LEFTARROW),
                          axis(keys.KEY_UPARROW,keys.KEY_DOWNARROW))
            if any(directions):
                controller.move(bw.getFrameDeltaTime(),*directions,
                                **{'fast':bw.isKeyDown(keys.KEY_LSHIFT)})
                controller.apply(camera)
                status['moved'] = True
        elif frames[0] == 85:
            # After the untouched scene capture exercise camera movement
            # on a real native FreeCamera, without injecting desktop input.
            controller.move(.1, forward=1,side=1,pan=1)
            controller.apply(camera)
        elif frames[0] == 86:
            status['moved'] = (_near(camera.position,controller.position) and
                not _near(camera.position,controller.original[0]) and
                _near(camera.direction,controller.direction()))
            controller.reset()
            controller.apply(camera)
        elif frames[0] == 87:
            status['restored'] = (_near(camera.position,controller.original[0]) and
                                  _near(camera.direction,controller.original[1]))
            dump()
        elif frames[0] == 150:
            finish()
            return
        bw.callback(0.,advance)

    if visible:
        tw2.handleKeyEvent = on_key
        tw2.handleMouseEvent = lambda *args: True
    dump()
    bw.callback(0.,advance)

