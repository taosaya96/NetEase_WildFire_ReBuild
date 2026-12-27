"""Explicit, reversible OSE bindings for the original DebugManager offline mode.

Install immediately before requesting FsmGame.ST_OFFLINE. This module neither
enters the state nor creates a connection, player proxy or game entity itself.
"""
from __future__ import absolute_import


_adapter = None


class _OfflineEntities(object):
    def __init__(self, bw, fsm, spaces):
        self.bw, self.fsm, self.spaces = bw, fsm, spaces
        self.original_create = bw.createEntity
        self.original_destroy = bw.destroyEntity
        self.create_hook = self.create
        self.destroy_hook = self.destroy
        self.physics_class = self.physics_hook = self.original_physics = None
        self.report = dict(phase='armed')

    def offline(self):
        # SRC: logic/fsmgame.py:15-16,43-53,602-608. state_is_offline also
        # includes a different tutorial. Only the requested debug mode qualifies.
        return self.fsm.state() == self.fsm.ST_OFFLINE

    def own_player(self, entity):
        return (entity is not None and entity is self.bw.player() and
                entity.id == self.report.get('entity_id') and entity.isClientOnly and
                entity.spaceID in self.spaces.local)

    def restore_create(self):
        if self.bw.createEntity is self.create_hook:
            self.bw.createEntity = self.original_create

    def restore_physics(self):
        cls = self.physics_class
        if cls is not None and cls.__dict__.get('init_physics') is self.physics_hook:
            cls.init_physics = self.original_physics
        self.physics_class = self.physics_hook = self.original_physics = None

    def physics(self, entity, replace=False):
        # SRC: client/entity.cpp:444-450, client/py_entity.cpp:1288-1349.
        # A controlled, newly entered local entity has a NULL physics pointer.
        # OSE client/physics.cpp:262-307 only implements standard, hover,
        # chase and turret. X9's keys.BEHAVIOR_PHYSICS=6 would be immobile.
        if replace or entity.physics is None:
            entity.physics = self.bw.STANDARD_PHYSICS
            self.report['physics_style'] = 'STANDARD_PHYSICS'
        physics = entity.physics
        if not all(callable(getattr(physics, method, None))
                   for method in ('teleportSpace', 'teleport')):
            raise RuntimeError('OSE did not install native teleport physics')
        self.report['physics_type'] = type(physics).__name__

    def bind_physics(self, entity):
        # SRC: hero.py:2601-2603,2848-2857. Preserve the original key/speed
        # initialisation. Only replace the unsupported style on this player.
        cls = type(entity)
        original = cls.__dict__.get('init_physics')
        if original is None or hasattr(self.bw, 'BEHAVIOR_PHYSICS'):
            return

        def initialize(player, *args, **kw):
            result = original(player, *args, **kw)
            if self.offline() and self.own_player(player):
                self.physics(player, replace=True)
            return result

        self.physics_class, self.original_physics = cls, original
        self.physics_hook = initialize
        cls.init_physics = initialize

    def create(self, *args, **kw):
        # SRC: debug/debugmanager.py:180-198,245. The starter is unmounted
        # and passes only hero_type. Ordinary allies and targets have camp,
        # hp and other properties. Never promote a tutorial or server entity.
        if (self.report['phase'] != 'armed' or kw or len(args) != 6 or
                args[0] != 'Hero' or args[2] != 0 or not isinstance(args[5], dict) or
                set(args[5]) != {'hero_type'} or not self.offline() or
                self.bw.player() is not None or not self.spaces.local.get(args[1])):
            return self.original_create(*args, **kw)
        bw = self.bw
        self.report.update(phase='creating', space_id=args[1], hero_type=args[5]['hero_type'])
        self.restore_create()  # Nested creation and subsequent targets use OSE directly.
        owned_id = None
        try:
            # createPlayerEntity requires the main BWNullConnection and uses
            # its *own* space. createEntity uses the mapped local connection.
            # SRC: client/entity_manager.cpp:1256-1299,1362-1412.
            eid = self.original_create(*args)
            self.report.update(phase='resolving', entity_id=eid)
            hero = bw.entity(eid)
            if hero is None or hero.id != eid or not hero.isClientOnly or hero.spaceID != args[1]:
                raise RuntimeError('OSE did not create a client-only Hero in the requested space')
            owned_id = eid
            if not hero.inWorld or bw.entities[eid] is not hero:
                raise RuntimeError('New Hero is not in the active OSE entity collection')
            if bw.player() is not None:
                raise RuntimeError('The native player changed during offline creation')
            # SRC: client/script_player.cpp:66-129,215-243 and
            # client/py_entity.cpp:586-610. This native setter switches the
            # script class to PlayerHero and invokes its original onBecomePlayer.
            self.report['phase'] = 'selecting'
            bw.player(hero)
            self.report.update(script_player=bw.player() is hero,
                               connection_player=bool(hero.isPlayer),
                               script_class=type(hero).__name__)
            if not self.report['script_player'] or type(hero).__name__ != 'PlayerHero':
                raise RuntimeError('Native ScriptPlayer did not select PlayerHero')
            self.report['phase'] = 'physics'
            # SRC: client/py_entity.cpp:1471-1511. Native control is idempotent
            # on a controlled local entity. Do not replace BigWorld.controlEntity.
            bw.controlEntity(hero, True)
            self.physics(hero)
            self.bind_physics(hero)
            self.report['phase'] = 'selected'
            return eid
        except Exception as exc:
            self.report.update(failed_phase=self.report['phase'], phase='error',
                               error='%s: %s' % (type(exc).__name__, exc))
            self.restore_physics()
            if owned_id is not None:
                try:
                    self.original_destroy(owned_id)
                    self.report['rolled_back'] = bw.entity(owned_id) is None
                except Exception as cleanup:
                    self.report['cleanup_error'] = str(cleanup)
            raise

    def destroy(self, *args, **kw):
        # SRC: debug/debugmanager.py:261-266 and client/entity_manager.cpp:
        # 1433-1462. The OSE local deletion API accepts just the entity ID.
        if not kw and len(args) == 2 and args[1] is True and self.offline():
            player = self.bw.player()
            if self.own_player(player):
                target = self.bw.entity(args[0])
                if (target is not None and target is not player and target.isClientOnly
                        and target.spaceID == player.spaceID):
                    return self.original_destroy(args[0])
        return self.original_destroy(*args, **kw)


def install():
    """Arm one original offline Hero creation. Do not issue a state change."""
    global _adapter
    import BigWorld
    import x9_spaces
    from logic import FsmGame
    if _adapter is not None:
        if _adapter.bw is not BigWorld:
            raise RuntimeError('Local entity support is already bound to another host')
        return status()
    spaces = x9_spaces._host
    if spaces is None or spaces.bw is not BigWorld:
        raise RuntimeError('Install x9_spaces first')
    _adapter = _OfflineEntities(BigWorld, FsmGame, spaces)
    BigWorld.createEntity = _adapter.create_hook
    BigWorld.destroyEntity = _adapter.destroy_hook
    return status()


def status():
    return dict(_adapter.report) if _adapter is not None else dict(phase='uninstalled')


def uninstall():
    """Restore only our own functions. Entity lifetime stays with the client."""
    global _adapter
    if _adapter is not None:
        _adapter.restore_create()
        _adapter.restore_physics()
        if _adapter.bw.destroyEntity is _adapter.destroy_hook:
            _adapter.bw.destroyEntity = _adapter.original_destroy
        _adapter = None
