"""Exercise probe lifecycle against an isolated API fixture and recovered data."""
import ast
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

if __package__:
    from .scripts import x9_scene_probe as scene, x9_spaces
else:
    from scripts import x9_scene_probe as scene, x9_spaces


SOURCE = Path(__file__).resolve().parents[1] / 'build/recovered/ENTITIES_PY'


class Camera:
    fixed = False
    spaceID = 0

    def set(self, view):
        self.position, direction, up = view.lookAt.call_args.args
        if up != (0., 1., 0.):
            raise ValueError('Unexpected camera up vector')
        self.direction = tuple(v / math.dist(direction, (0., 0., 0.)) for v in direction)


class SceneProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Read data as literals. Never execute the recovered application or a launcher.
        sphere = (SOURCE / 'common/cdata/spheres/sphere_9.py').read_text('utf8')
        cls.sphere = ast.literal_eval(ast.parse(sphere).body[0].value)
        camera = (SOURCE / 'client/system/camera.py').read_text('utf8')
        cls.constants = NS()
        for line in camera.splitlines():
            key, _, value = line.partition(' = ')
            if key in ('BATTLE_CAMERA_POSITION', 'BATTLE_CAMERA_DISTANCE'):
                setattr(cls.constants, key, ast.literal_eval(value))

    def setUp(self):
        self.old = self.view = Camera()
        self.sid = 0x80000009
        self.draw = False
        self.reports = []
        self.create = Mock(return_value=self.sid)
        self.add = Mock(return_value=0)  # OSE mapping salt can be 0.
        self.unmap = Mock()
        self.release = Mock()
        self.bind = Mock(side_effect=lambda sid: sid)
        self.bw = NS(player=Mock(return_value=None), createLocalSpace=self.create,
                     delSpaceGeometryMapping=self.unmap, clearLocalSpace=self.release,
                     addSpaceGeometryMapping=self.add, cameraSpaceID=self.bind,
                     worldDrawEnabled=self.drawing, FreeCamera=Camera, camera=self.camera,
                     callback=Mock(return_value=5), cancelCallback=Mock(),
                     spaceLoadStatus=Mock(return_value=0.7), isLoadingChunks=Mock(return_value=False),
                     findChunkFromPoint=Mock(return_value='00000000o@practice'),
                     collide=Mock(return_value=None))
        self.settings = {'terrain/version': 200, 'bounds/minX': -2, 'bounds/minY': -2,
                         'bounds/maxX': 1, 'bounds/maxY': 1, 'totalChunk': 16}
        self.res = NS(isFile=Mock(return_value=True),
                      openSection=Mock(return_value=NS(readInt=self.settings.get,
                                                       readFloat=self.settings.get)))
        self.enterContext(patch.dict(sys.modules, {
            'BigWorld': self.bw, 'Math': NS(Matrix=Mock), 'ResMgr': self.res,
            'x9_spaces': x9_spaces, 'tw2': NS(), 'system.camera': self.constants,
            'cdata.spheres.sphere_9': NS(data=self.sphere)}))
        self.enterContext(patch.object(scene, '_active', None))
        self.enterContext(patch.object(scene, '_last', None))
        self.enterContext(patch.object(x9_spaces, '_host', None))
        self.enterContext(patch.object(x9_spaces, '_game_options', return_value={}))
        self.host = x9_spaces.install()
        self.host.camera_id = 7
        self.addCleanup(x9_spaces.uninstall)
        self.addCleanup(scene.stop)

    def camera(self, value=None):
        if value is None:
            return self.view
        self.view = value

    def drawing(self, value=None):
        if value is None:
            return self.draw
        self.draw = value

    def frame(self):
        delay, function = self.bw.callback.call_args.args
        self.assertEqual(delay, 0.)
        function()
        return scene.status()

    def test_real_sphere_pose_wait_for_chunks_report_and_restore(self):
        self.assertIsNone(scene.status())
        self.create.assert_not_called()
        self.bw.isLoadingChunks.return_value = True
        self.bw.findChunkFromPoint.side_effect = ValueError('not bound yet')
        started = scene.start(self.reports.append)
        self.assertEqual(started['phase'], 'loading')
        self.assertEqual(started['resources']['chunk_pairs'], 16)
        self.add.assert_called_once_with(self.sid, None, self.sphere['map'])
        self.bind.assert_called_once_with(self.sid)
        self.assertEqual(started['points']['start'], list(self.sphere['start_pos']))
        for camp in (1, 2):
            self.assertEqual(started['points']['camp%d' % camp],
                             list(self.sphere['RelivePoints'][camp, 1]['position']))
        self.assertTrue(self.draw)
        self.assertTrue(self.view.fixed)
        self.assertAlmostEqual(self.view.position[1],
                               started['points']['camp1'][1] + self.constants.BATTLE_CAMERA_POSITION[1])
        self.assertEqual(len(self.frame()['waiting']), 3)
        self.bw.collide.assert_not_called()
        self.bw.isLoadingChunks.return_value = False
        self.bw.findChunkFromPoint.side_effect = None
        point = (0., 0., 0.)
        self.bw.collide.side_effect = [None, None, (point, (point, (1., 0., 0.), (0., 0., 1.)), 8)]
        sample = self.frame()
        self.assertEqual(sample['phase'], 'sampled')
        self.assertEqual(sample['ray_hits'], 1)
        self.assertEqual(sample['rays']['start']['material'], 8)
        self.assertFalse(sample['rays']['camp1']['hit'])
        self.assertEqual(sample['frame'], 2)
        self.assertEqual(sample['camera']['position'], started['requested_eye'])
        self.assertEqual(sample['load_status'], 0.7)
        self.assertEqual(json.loads(json.dumps(self.reports)), self.reports)
        sample['rays'].clear()
        self.assertEqual(len(scene.status()['rays']), 3)
        self.assertEqual(scene.stop()['cleanup_errors'], [])
        self.assertIs(self.view, self.old)
        self.assertFalse(self.draw)
        self.bind.assert_called_with(7)
        self.unmap.assert_called_once_with(self.sid, 0)
        self.release.assert_called_once_with(self.sid)
        self.assertFalse(self.host.local)
        scene.stop()
        self.release.assert_called_once()

    def test_timeout_reports_unloaded_points_without_faking_misses(self):
        self.bw.findChunkFromPoint.side_effect = ValueError('unbound')
        scene.start(self.reports.append, max_frames=1)
        sample = self.frame()
        self.assertEqual(sample['phase'], 'timeout')
        self.assertEqual(sample['rays'], {})
        self.assertEqual(len(sample['waiting']), 3)
        self.bw.collide.assert_not_called()

    def test_no_hit_is_not_a_successful_collision(self):
        scene.start(self.reports.append)
        result = self.frame()
        self.assertEqual(result['ray_hits'], 0)
        self.assertTrue(all(not ray['hit'] for ray in result['rays'].values()))
        self.assertEqual(self.bw.collide.call_count, 3)

    def test_preflight_rejects_old_renderer_before_ose_can_dereference_null(self):
        del self.settings['terrain/version']
        with self.assertRaisesRegex(ValueError, 'settings'):
            scene.start(self.reports.append)
        self.assertEqual(scene.status()['failed_phase'], 'preflight')
        self.create.assert_not_called()
        self.bind.assert_not_called()

    def test_never_take_over_active_player_or_missing_personality(self):
        self.bw.player.return_value = object()
        with self.assertRaisesRegex(RuntimeError, 'active player'):
            scene.start(self.reports.append)
        del sys.modules['tw2']
        with self.assertRaisesRegex(RuntimeError, 'tw2'):
            scene.start(self.reports.append)
        self.create.assert_not_called()

    def test_mapping_failure_releases_only_owned_space(self):
        self.host.local[7] = {99: 'other_space'}
        self.addCleanup(self.host.local.pop, 7, None)
        self.add.side_effect = ValueError('no space.settings')
        with self.assertRaisesRegex(ValueError, 'space.settings'):
            scene.start(self.reports.append)
        self.assertEqual(scene.status()['phase'], 'error')
        self.assertEqual(scene.status()['failed_phase'], 'mapping')
        self.unmap.assert_not_called()
        self.release.assert_called_once_with(self.sid)
        self.assertEqual(self.host.local, {7: {99: 'other_space'}})

    def test_duplicate_run_and_cancel_outstanding_callback(self):
        scene.start(self.reports.append)
        with self.assertRaisesRegex(RuntimeError, 'existing'):
            scene.start(self.reports.append)
        scene.stop()
        self.bw.cancelCallback.assert_called_once_with(5)
        self.assertEqual(self.frame()['phase'], 'stopped')
        self.bw.findChunkFromPoint.assert_not_called()
        self.create.assert_called_once()

    def test_ray_failure_is_logged_and_raised_and_cleanup_errors_are_visible(self):
        self.unmap.side_effect = ValueError('mapping already gone')
        self.bw.collide.side_effect = ValueError('collision failure')
        scene.start(self.reports.append)
        with self.assertRaisesRegex(ValueError, 'collision failure'):
            self.frame()
        self.assertEqual(scene.status()['phase'], 'error')
        self.assertIn('mapping already gone', scene.status()['cleanup_errors'][0])
        self.release.assert_called_once_with(self.sid)
        self.assertIs(self.view, self.old)

    def test_replaced_camera_is_not_overridden(self):
        scene.start(self.reports.append)
        replacement = Camera()
        replacement.spaceID = 7
        self.camera(replacement)
        with self.assertRaisesRegex(RuntimeError, 'replaced'):
            self.frame()
        self.assertIs(self.view, replacement)
        self.assertTrue(self.draw)
        self.release.assert_called_once_with(self.sid)

    def test_nonfinite_engine_metric_does_not_break_the_json_error_report(self):
        self.bw.spaceLoadStatus.return_value = float('nan')
        scene.start(self.reports.append)
        with self.assertRaisesRegex(ValueError, 'non-finite'):
            self.frame()
        self.assertEqual(scene.status()['phase'], 'error')
        json.dumps(scene.status(), allow_nan=False)
        self.assertIs(self.view, self.old)


if __name__ == '__main__':
    unittest.main()
