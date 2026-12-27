"""Isolated API and lifecycle tests. These tests do not render or run a client."""
import ast
import copy
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch
import weakref

if __package__:
    from .scripts import x9_actor_probe as actor
else:
    from scripts import x9_actor_probe as actor


BODY = 'x9actors/0003/body.model'
SWORD = 'x9actors/0003/sword.model'
SHEATH = 'x9actors/0003/sheath.model'
PORT = Path(__file__).resolve().parents[1]


class ModelFixture:
    attached = inWorld = False
    visible = True
    scale = (1., 1., 1.)
    height = 1.835
    hand_right = hand_left = None

    def __init__(self, path):
        self.sources = (path,)
        self.action = Mock(side_effect=ValueError('No OSE animation'))

    @property
    def bounds(self):
        return self

    def applyPoint(self, unit):
        x, y, z = self.position
        return (x + unit[0] - .5, y + unit[1] * self.height, z + unit[2] - .5)

    def __setattr__(self, key, value):
        if key in ('hand_right', 'hand_left'):
            old = getattr(self, key)
            if old is not None:
                old.attached = old.inWorld = False
            if value is not None:
                value.attached = True
                value.inWorld = self.inWorld
        if key == 'inWorld':
            for part in (self.hand_right, self.hand_left):
                if part is not None:
                    part.inWorld = value
        object.__setattr__(self, key, value)


class ActorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = PORT / 'build/recovered/ENTITIES_PY/common/cdata/spheres/sphere_9.py'
        cls.sphere = ast.literal_eval(ast.parse(path.read_text('utf8')).body[0].value)
        # Use an existing native report, never open a game or construct a fallback map.
        cls.sample = json.loads((PORT / 'build/desktop/logs/scene.json').read_text('utf8'))
        if cls.sample['phase'] != 'sampled' or cls.sample['ray_hits'] != 3:
            raise ValueError('Need a completed three-hit practice scene report')

    def setUp(self):
        self.scene = copy.deepcopy(self.sample)
        self.point = self.scene['rays']['camp1']['position']
        self.other = object()
        self.global_models = [self.other]
        self.events = []
        self.loaded = []
        self.deleted = 0
        self.camera = NS(spaceID=self.scene['space_id'], matrix=NS(applyPoint=self.to_view))
        self.bw = NS(player=lambda: None, camera=lambda: self.camera, Model=self.construct,
                     worldDrawEnabled=lambda: True, getScreenState=lambda: (1600, 900, 1, 0),
                     projection=lambda: NS(fov=1., nearPlane=.3, farPlane=1000.),
                     findChunkFromPoint=self.find_chunk, addModel=self.add_model,
                     delModel=self.del_model, models=lambda: list(self.global_models),
                     callback=Mock(return_value=7), cancelCallback=Mock())
        self.enterContext(patch.dict(sys.modules, {
            'BigWorld': self.bw, 'Math': NS(Matrix=lambda p: p),
            'x9_scene_probe': NS(status=lambda: self.scene),
            'cdata.spheres.sphere_9': NS(data=self.sphere)}))
        self.enterContext(patch.object(actor, '_active', None))
        self.enterContext(patch.object(actor, '_last', None))
        self.addCleanup(actor.stop)

    def to_view(self, point):
        # Reconstruct the measured no-roll camera basis from the scene report.
        report = self.scene['camera']
        dx, dy, dz = report['direction']
        length = (dx * dx + dz * dz) ** .5
        x, y, z = (a - b for a, b in zip(point, report['position']))
        return ((dz * x - dx * z) / length,
                (length * length * y - dy * (dx * x + dz * z)) / length,
                x * dx + y * dy + z * dz)

    def construct(self, name):
        model = ModelFixture(name)
        self.loaded.append(weakref.ref(model))
        return model

    def find_chunk(self, point, sid):
        self.assertEqual(sid, self.scene['space_id'])
        return next(self.scene['chunks'][key] for key, ray in self.scene['rays'].items()
                    if tuple(ray['position']) == tuple(point))

    def add_model(self, model, sid):
        self.assertEqual(sid, self.scene['space_id'])
        self.global_models.append(model)
        model.attached = model.inWorld = True

    def del_model(self, model):
        self.global_models.remove(model)
        model.attached = model.inWorld = False
        self.deleted += 1

    def tick(self):
        delay, callback = self.bw.callback.call_args.args
        self.assertEqual(delay, 0.)
        callback()

    def test_actor_on_measured_hit_in_view_and_release(self):
        self.assertIsNone(actor.status())
        state = actor.start(BODY, self.events.append, sword_path=SWORD, sheath_path=SHEATH)
        self.assertEqual(state['phase'], 'bound')
        self.assertEqual(state['position'], self.point)
        self.assertEqual(state['scale'], [1., 1., 1.])
        self.assertEqual(state['yaw'], self.sphere['RelivePoints'][1, 1]['direction'][2])
        self.assertEqual(state['parts']['hand_right']['sources'], [SWORD])
        self.assertEqual(state['parts']['hand_left']['sources'], [SHEATH])
        self.assertEqual(state['registrations'], 1)
        self.tick()
        state = actor.status()
        self.assertEqual(state['phase'], 'verified')
        self.assertTrue(state['framing']['center_in_view'])
        self.assertEqual(state['framing']['corners_in_view'], 8)
        self.assertAlmostEqual(state['bounds_height'], 1.835)
        self.assertAlmostEqual(state['ground_offset'], 0.)
        self.assertTrue(all(part['in_world'] for part in state['parts'].values()))
        state = actor.stop()
        self.assertEqual(state['after_remove'], dict(attached=False, in_world=False, registrations=0))
        self.assertTrue(all(not any(part['after_remove'].values()) for part in state['parts'].values()))
        self.assertTrue(state['probe_references_released'])
        self.assertEqual(self.global_models, [self.other])
        self.assertTrue(all(ref() is None for ref in self.loaded))
        actor.stop()
        self.assertEqual(self.deleted, 1)
        json.dumps(self.events, allow_nan=False)

    def test_second_spawn_uses_its_own_yaw(self):
        report = actor.start(BODY, self.events.append, point='camp2')
        self.assertEqual(report['position'], self.scene['rays']['camp2']['position'])
        self.assertEqual(report['yaw'], self.sphere['RelivePoints'][2, 1]['direction'][2])

    def test_cancel_before_next_frame_and_repeated_start(self):
        actor.start(BODY, self.events.append)
        with self.assertRaisesRegex(RuntimeError, 'Stop'):
            actor.start(BODY, self.events.append)
        actor.stop()
        self.bw.cancelCallback.assert_called_once_with(7)
        self.tick()
        self.assertEqual(actor.status()['phase'], 'stopped')
        self.assertEqual(self.deleted, 1)

    def test_missing_hit_inactive_scene_and_player_do_not_allocate(self):
        self.scene['rays']['camp1'] = dict(hit=False)
        with self.assertRaisesRegex(ValueError, 'collision'):
            actor.start(BODY, self.events.append)
        self.scene['phase'] = 'timeout'
        with self.assertRaisesRegex(RuntimeError, 'sampling'):
            actor.start(BODY, self.events.append)
        self.scene['phase'] = 'sampled'
        self.bw.player = object
        with self.assertRaisesRegex(RuntimeError, 'player session'):
            actor.start(BODY, self.events.append)
        self.assertFalse(self.loaded)

    def test_no_path_traversal_or_fallback_asset(self):
        for name in ('../hero.model', r'C:\other.model', 'else.visual'):
            with self.assertRaises(ValueError):
                actor.start(name, self.events.append)
        self.bw.Model = lambda path: ModelFixture('unexpected.model')
        with self.assertRaisesRegex(ValueError, 'did not load'):
            actor.start(BODY, self.events.append)
        self.assertEqual(self.global_models, [self.other])

    def test_native_registration_failure_becomes_error(self):
        self.bw.addModel = lambda model, sid: None
        with self.assertRaisesRegex(RuntimeError, 'registration'):
            actor.start(BODY, self.events.append)
        self.assertEqual(actor.status()['phase'], 'error')
        self.assertEqual(self.global_models, [self.other])

    def test_offscreen_after_first_frame_unbinds_only_the_probe(self):
        actor.start(BODY, self.events.append)
        self.camera.matrix.applyPoint = lambda _: (0, 0, -1)
        with self.assertRaisesRegex(RuntimeError, 'outside'):
            self.tick()
        self.assertFalse(actor.status()['framing']['center_in_view'])
        self.assertEqual(self.global_models, [self.other])

    def test_unavailable_action_is_reported_without_faking_playback(self):
        report = actor.start(BODY, self.events.append, action='missing')
        self.assertEqual(report['action']['state'], 'unavailable')
        queue = Mock()
        self.loaded[0]().action = Mock(return_value=queue)
        self.assertTrue(actor.play('supported'))
        queue.assert_called_once_with()
        self.assertEqual(actor.status()['action']['state'], 'queued')

    def test_failed_removal_reports_error_and_keeps_handle_for_retry(self):
        actor.start(BODY, self.events.append)
        self.bw.delModel = lambda model: None
        with self.assertRaisesRegex(RuntimeError, 'still registered'):
            actor.stop()
        self.assertEqual(actor.status()['phase'], 'error')
        self.assertEqual(actor.status()['after_remove']['registrations'], 1)
        self.assertNotIn('probe_references_released', actor.status())
        self.bw.delModel = self.del_model
        self.assertEqual(actor.stop()['phase'], 'stopped')
        self.assertEqual(self.global_models, [self.other])


if __name__ == '__main__':
    unittest.main()
