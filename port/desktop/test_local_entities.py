"""Offline adapter unit tests. No engine, server, socket or game module import."""
from pathlib import Path
import sys
from textwrap import dedent
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

if __package__:
    from .scripts import x9_local_entities as local
else:
    from scripts import x9_local_entities as local


SOURCE = Path(__file__).resolve().parents[1] / 'build/recovered/ENTITIES_PY/client'


def definition(file, name, **scope):
    """Compile an individual recovered method with isolated local dependencies."""
    lines = (SOURCE / file).read_text('utf8').splitlines()
    start = next(n for n, line in enumerate(lines) if line.startswith('    def ' + name + '('))
    end = next((n for n in range(start + 1, len(lines))
                if lines[n].strip() and not lines[n].startswith('        ')), len(lines))
    code = dedent('\n'.join(lines[start:end]))
    scope['__builtins__'] = {}
    exec(compile(code, file, 'exec'), scope)
    return scope[name]


class Controller:
    def __init__(self, style):
        self.style = style
        self.teleport = Mock()
        self.teleportSpace = Mock()


class Hero:
    isClientOnly = inWorld = True
    isPlayer = False
    _physics = None

    def __init__(self, eid, sid):
        self.id, self.spaceID = eid, sid
        self.model = Mock()

    @property
    def physics(self):
        return self._physics

    @physics.setter
    def physics(self, style):
        self._physics = Controller(style)


class PlayerHero(Hero):
    init_physics = definition('hero.py', 'init_physics', keys=NS(BEHAVIOR_PHYSICS=6))


class LocalEntitiesTests(unittest.TestCase):
    def setUp(self):
        self.player = None
        self.sid = 0x40000000
        self.map = 'universes/eg/zd_gangtyztest'
        self.entities = {}
        self.created = []
        self.destroyed = []
        self.state = 'debug'
        self.fsm = NS(ST_OFFLINE='debug', state=lambda: self.state)
        self.create = self.create_entity
        self.destroy = self.destroy_entity
        self.bw = NS(createEntity=self.create, destroyEntity=self.destroy,
                     player=self.player_api, controlEntity=Mock(), STANDARD_PHYSICS=0,
                     entities=self.entities, entity=self.entities.get,
                     connect=Mock(side_effect=AssertionError('No connection permitted')),
                     createPlayerEntity=Mock(side_effect=AssertionError('Wrong space owner')))
        self.host = NS(bw=self.bw, local={self.sid: {0: self.map}})
        self.args = ('Hero', self.sid, 0, (0, 1, 0), (1, 0, 1), {'hero_type': 3})
        self.enterContext(patch.dict(sys.modules, {
            'BigWorld': self.bw, 'x9_spaces': NS(_host=self.host), 'logic': NS(FsmGame=self.fsm)}))
        self.enterContext(patch.object(local, '_adapter', None))
        self.addCleanup(local.uninstall)

    def tearDown(self):
        self.bw.connect.assert_not_called()
        self.bw.createPlayerEntity.assert_not_called()

    def create_entity(self, *args, **kw):
        self.created.append((args, kw))
        eid = 100 + len(self.created)
        self.entities[eid] = Hero(eid, args[1])
        return eid

    def destroy_entity(self, eid):
        self.destroyed.append(eid)
        if self.entities.pop(eid) is self.player:
            self.player = None

    def player_api(self, hero=None):
        if hero is None:
            return self.player
        hero.__class__ = PlayerHero
        self.player = hero

    def test_recovered_debug_teleport_with_native_interface_contract(self):
        for name in ('setDirMapping', 'purgeAllModel', 'purgeAllTex', 'purgeAllAnimation',
                     'updateTextures', 'cameraSpaceID'):
            setattr(self.bw, name, Mock())
        self.bw.createSpace = Mock(return_value=self.sid)
        self.bw.addSpaceGeometryMapping = Mock(return_value=0)
        fog = Mock()
        teleport = definition(
            'debug/debugmanager.py', 'teleport', BigWorld=self.bw, ResMgr=Mock(), ClientUtils=Mock(),
            FogOfWar=NS(inst=fog), EditorConf={}, C_ui=Mock(), Sound=Mock())
        manager = NS(cSpaceName='', cSpaceId=-1, spacePath='universes/eg/', guiMgr=Mock(),
                     clear_offline_entity=Mock())
        self.assertEqual(local.install()['phase'], 'armed')
        teleport(manager, 'zd_gangtyztest', (0, 1, 0))
        self.bw.addSpaceGeometryMapping.assert_called_once_with(self.sid, None, self.map)
        self.assertEqual(self.created, [(self.args, {})])
        self.assertIs(self.player, self.entities[101])
        self.assertEqual(self.player.spaceID, self.sid)
        self.assertIs(type(self.player), PlayerHero)
        self.assertTrue(local.status()['script_player'])
        self.assertFalse(local.status()['connection_player'])
        self.assertEqual(local.status()['phase'], 'selected')
        self.player.physics.teleportSpace.assert_called_once_with(self.sid)
        self.player.physics.teleport.assert_called_once_with((0, 1, 0), (1, 0, 0))
        self.bw.cameraSpaceID.assert_called_once_with(self.sid)
        self.assertEqual(self.player.camp, 1)
        self.assertEqual(self.player.hp, 60000)
        self.assertIs(self.bw.createEntity, self.create)

    def test_later_targets_are_native_and_target_cleanup_is_local(self):
        local.install()
        eid = self.bw.createEntity(*self.args)
        target = self.bw.createEntity(*self.args[:-1], {'camp': 2, 'hp': 50000, 'hero_type': 3})
        self.assertIs(self.player, self.entities[eid])
        self.assertIs(type(self.entities[target]), Hero)
        self.bw.destroyEntity(target, True)
        self.assertEqual(self.destroyed, [target])
        with self.assertRaises(TypeError):
            self.bw.destroyEntity(eid, True)
        self.assertIs(self.player, self.entities[eid])

    def test_no_selection_for_tutorial_online_or_other_shapes(self):
        local.install()
        for state in ('login', 'tutorial', 'city'):
            self.state = state
            self.bw.createEntity(*self.args)
        self.state = 'debug'
        self.bw.createEntity('Monster', *self.args[1:])
        self.bw.createEntity('Hero', 99, *self.args[2:])
        self.bw.createEntity('Hero', self.sid, 9, *self.args[3:])
        self.bw.createEntity(*self.args[:-1], {'hero_type': 3, 'camp': 2})
        self.assertIsNone(self.player)
        self.assertEqual(len(self.created), 7)
        self.assertEqual(local.status()['phase'], 'armed')
        self.bw.controlEntity.assert_not_called()

    def test_preexisting_player_is_not_changed(self):
        existing = self.player = Hero(11, 7)
        local.install()
        self.bw.createEntity(*self.args)
        self.assertIs(self.player, existing)
        self.bw.controlEntity.assert_not_called()

    def test_only_local_player_uses_ose_physics_after_original_initialization(self):
        previous = PlayerHero.init_physics
        local.install()
        self.bw.createEntity(*self.args)
        self.player.init_physics()
        self.assertEqual(self.player._speed, 10)
        self.assertEqual(self.player.physics.style, 0)
        other = PlayerHero(15, self.sid)
        other.init_physics()
        self.assertEqual(other.physics.style, 6)
        self.state = 'city'
        self.player.init_physics()
        self.assertEqual(self.player.physics.style, 6)
        local.uninstall()
        self.assertIs(PlayerHero.init_physics, previous)
        self.assertIs(self.bw.destroyEntity, self.destroy)
        self.assertFalse(self.destroyed)

    def test_failure_selecting_script_player_releases_only_new_entity(self):
        self.bw.player = Mock(return_value=None)
        local.install()
        with self.assertRaisesRegex(RuntimeError, 'ScriptPlayer'):
            self.bw.createEntity(*self.args)
        self.assertTrue(local.status()['rolled_back'])
        self.assertEqual(local.status()['failed_phase'], 'selecting')
        self.assertEqual(self.destroyed, [101])
        self.assertIs(self.bw.createEntity, self.create)

    def test_native_error_and_uninstallation_do_not_overwrite_foreign_bindings(self):
        self.bw.createEntity = Mock(side_effect=ValueError('unknown Hero type'))
        local.install()
        with self.assertRaisesRegex(ValueError, 'unknown Hero type'):
            self.bw.createEntity(*self.args)
        self.assertEqual(local.status()['failed_phase'], 'creating')
        self.assertFalse(self.destroyed)
        replacement = self.bw.destroyEntity = Mock()
        local.uninstall()
        self.assertIs(self.bw.destroyEntity, replacement)

    def test_inactive_registration_never_changes_connection_api(self):
        installed = local.install()
        self.assertEqual(local.install(), installed)
        self.assertEqual(self.created, [])
        self.assertIsNone(self.player)
        local.uninstall()
        self.assertIs(self.bw.createEntity, self.create)
        self.assertIs(self.bw.destroyEntity, self.destroy)


if __name__ == '__main__':
    unittest.main()
