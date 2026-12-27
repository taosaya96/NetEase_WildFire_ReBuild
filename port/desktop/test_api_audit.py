"""No game engine or external files required."""
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

if __package__:
    from .api_audit import Scan, compare
    from .scripts.x9_inventory import collect_inventory
else:
    from api_audit import Scan, compare
    from scripts.x9_inventory import collect_inventory


class ApiAuditTests(unittest.TestCase):
    def scan(self, source):
        result = Scan()
        result.file("client/example.py", source)
        self.assertFalse(result.errors)
        return result

    def test_py2_aliases_default_decorators_and_classes(self):
        result = self.scan("""import BigWorld as bw
from BigWorld import time as tick
class Actor(bw.Entity):
    state = bw.component
    @bw.register()
    def method(self, t=tick()):
        print bw.player()
def later(): bw.cancelCallback(1)
""")
        sites = result.sites
        self.assertTrue(sites["BigWorld", "Entity"][0]["top_level"])
        self.assertTrue(sites["BigWorld", "component"][0]["import_time"])
        self.assertFalse(sites["BigWorld", "component"][0]["top_level"])
        self.assertTrue(sites["BigWorld", "register"][0]["import_time"])
        self.assertEqual([x["kind"] for x in sites["BigWorld", "time"]], ["from_import", "call"])
        self.assertTrue(sites["BigWorld", "time"][1]["import_time"])
        self.assertFalse(sites["BigWorld", "player"][0]["import_time"])
        self.assertFalse(sites["BigWorld", "cancelCallback"][0]["import_time"])

    def test_direct_calls_and_dynamic_paths(self):
        result = self.scan("""import BigWorld, C_ui
BigWorld.player().unknown()
BigWorld.entities.values()
BigWorld.config = 1
getattr(C_ui, "name")()
getattr(BigWorld, variable)
BigWorld.__dict__[variable]()
__import__('Physics')
from Math import *
""")
        self.assertEqual(result.sites["BigWorld", "player"][0]["kind"], "call")
        self.assertNotIn(("BigWorld", "unknown"), result.sites)
        self.assertEqual(result.sites["BigWorld", "entities"][0]["kind"], "read")
        self.assertEqual(result.sites["BigWorld", "config"][0]["kind"], "write")
        self.assertEqual(len(result.dynamic), 5)
        self.assertEqual(result.dynamic[0]["literal"], "name")

    def test_client_component_branches(self):
        result = self.scan("""import BigWorld as bw
if bw.component == 'cell' or bw.component == 'base':
    bw.serverOnly()
elif bw.component == 'client':
    bw.clientOnly()
else:
    bw.other()
if bw.component in ('base', 'cell'):
    from Netease import uuid_generate_time
if bw.component == 'client' and bw.isPublishedVersion():
    bw.conditional()
""")
        for name in ("serverOnly", "other"):
            self.assertFalse(result.sites["BigWorld", name][0]["client_possible"])
        self.assertFalse(result.sites["Netease", "uuid_generate_time"][0]["client_possible"])
        for name in ("clientOnly", "conditional"):
            self.assertTrue(result.sites["BigWorld", name][0]["client_possible"])
        self.assertEqual(result.sites["BigWorld", "conditional"][0]["guard_line"], 10)

    def test_local_bindings_and_deferred_functions(self):
        result = self.scan("""import GUI, ResMgr
def func(GUI):
    GUI.fake()
    def inner(x=ResMgr.load()): pass
GUI.callback(lambda: GUI.after())
pending = (ResMgr.lookup(x) for x in GUI.names())
""")
        self.assertNotIn(("GUI", "fake"), result.sites)
        self.assertTrue(result.sites["GUI", "callback"][0]["import_time"])
        self.assertFalse(result.sites["GUI", "after"][0]["import_time"])
        self.assertFalse(result.sites["ResMgr", "load"][0]["import_time"])
        self.assertFalse(result.sites["ResMgr", "lookup"][0]["import_time"])
        self.assertTrue(result.sites["GUI", "names"][0]["import_time"])

    def test_unknown_and_dynamic_are_not_missing(self):
        scan = self.scan("""BigWorld.one()
BigWorld.two()
BigWorld.write = 0
Havok.foo()
Sound.play()
if BigWorld.component != 'client':
    BigWorld.server()
""")
        empty = compare(scan, {})
        self.assertEqual(empty["missing_calls"], [])
        report = compare(scan, {"modules": {
            "BigWorld": {"state": "loaded", "members": ["one", "component"]},
            "Havok": {"state": "not_loaded"},
            "Sound": {"state": "loaded", "members": [], "dynamic": True},
        }})
        self.assertEqual([x["api"] for x in report["missing_calls"]], ["BigWorld.two"])
        self.assertEqual([x["api"] for x in report["missing_at_import"]], ["BigWorld.two"])
        self.assertEqual(report["non_client_import_sites"][0]["api"], "BigWorld.server")
        self.assertEqual(report["modules"]["BigWorld"]["members"]["write"]["status"], "write_only")

    def test_snapshot_captures_names_only(self):
        module = ModuleType("BigWorld")
        module.value = object()
        with patch.dict(sys.modules, {"BigWorld": module, "Havok": None}):
            data = collect_inventory()["modules"]
        self.assertIn("value", data["BigWorld"]["members"])
        self.assertFalse(data["BigWorld"]["dynamic"])
        self.assertEqual(data["Havok"]["state"], "not_loaded")
        self.assertNotIn("value", data["BigWorld"])


if __name__ == "__main__":
    unittest.main()
